"""
Everything outside the scripts, for tests that run whole steps. rclone and libtorrent are real. The bucket is a local
folder. Docker, qBittorrent and the site are fakes.
"""

import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SCRIPTS, "lib"))
import workflow  # noqa: E402

try:
    import libtorrent as lt
except ImportError:
    lt = None

CAN_RUN_STEPS = lt is not None and shutil.which("rclone") is not None


def load_script(file):
    spec = importlib.util.spec_from_file_location(file.split(".")[0].replace("-", "_"), os.path.join(SCRIPTS, file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Server:
    """An HTTP server on localhost. Subclasses answer in respond."""

    def __init__(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def handle_request(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                status, content_type, answer = outer.respond(self.command, self.path, self.headers, body)
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            do_GET = do_POST = handle_request

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()


class RawServer:
    """Answers each connection on localhost with fixed bytes, then closes it. With None it never answers."""

    def __init__(self, answer):
        self._answer = answer
        self._connections = []
        self._socket = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self._socket.getsockname()[1]}"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                connection, _address = self._socket.accept()
            except OSError:
                return
            connection.recv(65536)
            if self._answer is None:
                self._connections.append(connection)
                continue
            connection.sendall(self._answer)
            connection.close()

    def close(self):
        self._socket.close()
        for connection in self._connections:
            connection.close()


BROKEN_ANSWERS = {
    "no answer": None,
    "connection closed": b"",
    "not HTTP": b"garbage\r\n\r\n",
    "answer cut off": b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nd",
}


class FakeSite(Server):
    """data.everef.net. Serves the bucket folder."""

    CONTENT_TYPES = {
        ".torrent": "application/x-bittorrent",
        ".txt": "text/plain;charset=utf-8",
        ".minisig": "text/plain;charset=utf-8",
        ".xml": "application/rss+xml",
    }

    def __init__(self, bucket):
        self.bucket = bucket
        self.answers = {}  # path -> answers to give first, each (status, content type, body)
        super().__init__()

    def respond(self, method, path, headers, body):
        if self.answers.get(path):
            return self.answers[path].pop(0)
        file = os.path.join(self.bucket, path.lstrip("/"))
        if not os.path.isfile(file):
            return 404, "text/plain", b"not found"
        with open(file, "rb") as f:
            return 200, self.CONTENT_TYPES[os.path.splitext(path)[1]], f.read()


class FakeQbittorrent(Server):
    """
    The Web API of qBittorrent. Adding a torrent checks the data on disk, as qBittorrent does. It knows only the calls
    that the scripts may make, and answers 404 to all others.
    """

    API_KEY = "qbt_key"

    def __init__(self):
        self.torrents = {}  # v1 info-hash -> info
        self.files = {}  # v1 info-hash -> file names
        self.calls = []  # paths
        self.broken = set()  # paths that answer with an error
        super().__init__()

    def respond(self, method, path, headers, body):
        path, _, query = path.partition("?")
        params = {name: values[0] for name, values in urllib.parse.parse_qs(query).items()}
        self.calls.append(path)
        if headers.get("Authorization") != f"Bearer {self.API_KEY}":
            return 401, "text/plain", b"Unauthorized"
        if path in self.broken:
            return 500, "text/plain", b"broken"
        call = (method, path.removeprefix("/api/v2/"))
        if call == ("GET", "app/version"):
            return 200, "text/plain", b"v5.2.0"
        if call == ("POST", "torrents/add"):
            self._add(headers["Content-Type"], body)
            return 200, "application/json", b'{"failure_count":0,"success_count":1}'
        answers = {
            ("GET", "app/buildInfo"): lambda: {"libtorrent": "2.0.15.0"},
            ("GET", "torrents/info"): lambda: [t for h, t in self.torrents.items() if h == params["hashes"]],
            ("GET", "torrents/files"): lambda: [{"name": name} for name in self.files[params["hash"]]],
            ("GET", "torrents/trackers"): lambda: [
                {"url": "** [DHT] **", "status": 2, "msg": ""},
                {"url": "udp://tracker.example.org:1337/announce", "status": 2, "msg": ""},
            ],
        }
        if call not in answers:
            return 404, "text/plain", b"Not Found"
        return 200, "application/json", json.dumps(answers[call]()).encode()

    def _add(self, content_type, body):
        boundary = b"\r\n--" + content_type.split("boundary=")[1].encode()
        fields = {}
        for part in (b"\r\n" + body).split(boundary)[1:-1]:
            head, _, value = part.partition(b"\r\n\r\n")
            fields[re.search(rb'name="([^"]*)"', head)[1].decode()] = value
        info = lt.bdecode(fields["torrents"])[b"info"]
        info_hash = hashlib.sha1(lt.bencode(info)).hexdigest()
        save_path = fields["savepath"].decode()
        root = "" if fields["contentLayout"] == b"NoSubfolder" else info[b"name"].decode() + "/"
        self.files[info_hash] = [root + "/".join(p.decode() for p in f[b"path"]) for f in info[b"files"]]
        progress = self._good_pieces(info, save_path, self.files[info_hash])
        self.torrents[info_hash] = {
            "state": "stalledUP" if progress == 1 else "downloading",
            "progress": progress,
            "downloaded": 0 if progress == 1 else 1,
            "save_path": save_path,
            "num_seeds": 0,
        }

    @staticmethod
    def _good_pieces(info, save_path, names):
        data = b""
        for file, name in zip(info[b"files"], names):
            path = os.path.join(save_path, name)
            content = b""
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    content = f.read()
            data += content[: file[b"length"]].ljust(file[b"length"], b"\0")
        size = info[b"piece length"]
        hashes = [hashlib.sha1(data[i : i + size]).digest() for i in range(0, len(data), size)]
        expected = [info[b"pieces"][i : i + 20] for i in range(0, len(info[b"pieces"]), 20)]
        return sum(a == b for a, b in zip(hashes, expected)) / len(expected)


class StepFailed(Exception):
    """A step stopped with an error. The message is its output."""


class StepsTestCase(unittest.TestCase):
    """Runs steps in a temporary work area. Its path has a space, as the path of a user can."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = os.path.join(temp.name, "deep archive")
        for name in ("bucket", "seed", "bin", "keys"):
            os.makedirs(os.path.join(self.root, name))
        self.bucket = os.path.join(self.root, "bucket")
        self.seed = os.path.join(self.root, "seed")
        self.scratch = os.path.join(self.root, "scratch")
        self.purge = os.path.join(self.root, "purge")
        self.write_docker()
        key = os.path.join(self.root, "keys", "minisign.key")
        with open(key, "w", encoding="utf-8") as f:
            f.write("private key")
        self.qbittorrent = FakeQbittorrent()
        self.addCleanup(self.qbittorrent.close)
        self.settings = {
            "SCRATCH_DIR": self.scratch,
            "PURGE_DIR": self.purge,
            "SEED_DIR": self.seed,
            "DATA_BUCKET": self.bucket,
            "RCLONE_CONFIG_EVEREF_ACCOUNT": "account",
            "RCLONE_CONFIG_EVEREF_KEY": "key",
            "QBITTORRENT_URL": self.qbittorrent.url,
            "QBITTORRENT_API_KEY": FakeQbittorrent.API_KEY,
            "MINISIGN_KEY_PATH": key,
        }
        self.write_settings()
        environment = {
            "PATH": os.pathsep.join([os.path.join(self.root, "bin"), os.environ["PATH"]]),
            "TORRENTS_ENV": os.path.join(self.root, "torrents.env"),
        }
        self.start(patch.dict(os.environ, environment, clear=True))
        self.start(patch.dict(workflow.RCLONE_FIXED, {"RCLONE_CONFIG_EVEREF_TYPE": "local"}))

    def start(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_docker(self):
        path = os.path.join(self.root, "bin", "docker")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(HERE, "fake_docker.py")}" "$@"\n')
        os.chmod(path, 0o755)

    def write_settings(self, **changes):
        self.settings.update(changes)
        with open(os.path.join(self.root, "torrents.env"), "w", encoding="utf-8") as f:
            f.writelines(f"{name}={value}\n" for name, value in self.settings.items())

    def run_step(self, module, *args):
        """Runs main() as in its own process. Returns the output."""
        out = io.StringIO()
        with (
            patch.object(sys, "argv", ["step", *args]),
            patch.dict(os.environ),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
        ):
            try:
                module.main()
            except SystemExit:
                raise StepFailed(out.getvalue())
            finally:
                self.end_process()
        return out.getvalue()

    def run_failing_step(self, module, *args):
        """Runs main(), which must stop with an error and not crash. Returns the output."""
        with self.assertRaises(StepFailed) as failed:
            self.run_step(module, *args)
        return str(failed.exception)

    @staticmethod
    def end_process():
        """Releases what the system releases at the end of a process."""
        if isinstance(sys.stdout, workflow._Tee):
            sys.stdout.log_file.close()
        for lock_file in workflow._LOCKS:
            lock_file.close()
        workflow._LOCKS.clear()

    def run_script(self, name):
        """Runs a signing step. Returns (exit code, output)."""
        result = subprocess.run(
            [os.path.join(SCRIPTS, name)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60
        )
        return result.returncode, result.stdout + result.stderr

    def put(self, path, modified, content=b"x" * 1000):
        """Uploads a file to the bucket. B2 has times in milliseconds."""
        full = os.path.join(self.bucket, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(content)
        timestamp = modified.timestamp() + 0.25
        os.utime(full, (timestamp, timestamp))

    def run_data_index(self):
        """Writes an index.json to every folder in the bucket, as DataIndex does."""
        for folder, _folders, names in os.walk(self.bucket):
            files = []
            for name in sorted(set(names) - {"index.json"}):
                stat = os.stat(os.path.join(folder, name))
                modified = datetime.datetime.fromtimestamp(stat.st_mtime, datetime.timezone.utc)
                last_modified = modified.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
                files.append({"name": name, "size": stat.st_size, "last_modified": last_modified})
            with open(os.path.join(folder, "index.json"), "w", encoding="utf-8") as f:
                json.dump({"files": files}, f)

    @contextlib.contextmanager
    def changed_file(self, path, content=None):
        """Replaces the content of a file, or removes the file. Puts it back afterwards."""
        os.rename(path, path + ".original")
        if content is not None:
            with open(path, "wb") as f:
                f.write(content)
        try:
            yield
        finally:
            os.replace(path + ".original", path)

    def files_in(self, folder):
        """{path: content} for every file in a folder."""
        found = {}
        for parent, _folders, names in os.walk(folder):
            for name in names:
                full = os.path.join(parent, name)
                with open(full, "rb") as f:
                    found[os.path.relpath(full, folder)] = f.read()
        return found

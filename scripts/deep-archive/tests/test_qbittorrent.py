"""
Tests for lib/qbittorrent.py.
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import qbittorrent  # noqa: E402
from fakes import BROKEN_ANSWERS, RawServer  # noqa: E402


class ClientAuthTest(unittest.TestCase):
    def requests(self, api_key, url="http://localhost:8080"):
        with patch.object(qbittorrent.urllib.request, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b"[]"
            client = qbittorrent.Client(url, api_key)
            client.version()
            client.info("abc")
        return [call.args[0] for call in urlopen.call_args_list]

    def test_api_key_sends_bearer_header_on_every_request(self):
        requests = self.requests("qbt_key")
        self.assertEqual(
            [r.full_url for r in requests],
            ["http://localhost:8080/api/v2/app/version", "http://localhost:8080/api/v2/torrents/info?hashes=abc"],
        )
        self.assertEqual([r.get_header("Authorization") for r in requests], ["Bearer qbt_key", "Bearer qbt_key"])

    def test_no_api_key_sends_no_auth(self):
        requests = self.requests("")
        self.assertEqual([r.get_header("Authorization") for r in requests], [None, None])

    def test_default_port_left_out_of_host(self):
        # qBittorrent rejects a Host header with the default port.
        for url, host in (
            ("http://example.lan:80", "example.lan"),
            ("https://example.lan:443", "example.lan"),
            ("http://example.lan:8080", "example.lan:8080"),
            ("https://example.lan:80", "example.lan:80"),
        ):
            with self.subTest(url=url):
                self.assertEqual([r.host for r in self.requests("qbt_key", url)], [host, host])


class AddTorrentTest(unittest.TestCase):
    def add(self, response, content_layout="Original"):
        """Adds a torrent, qBittorrent answering with response. Returns the request's body."""
        with tempfile.NamedTemporaryFile(suffix=".torrent") as torrent:
            with patch.object(qbittorrent.urllib.request, "urlopen") as urlopen:
                urlopen.return_value.__enter__.return_value.read.return_value = response
                qbittorrent.Client("http://localhost:8080", "qbt_key").add_torrent_file(
                    torrent.name, "/downloads", content_layout
                )
        return urlopen.call_args.args[0].data

    def test_original_keeps_the_torrents_root_folder(self):
        self.assertIn(b'name="contentLayout"\r\n\r\nOriginal\r\n', self.add(b"Ok.", "Original"))

    def test_no_subfolder_for_the_merged_tree(self):
        self.assertIn(b'name="contentLayout"\r\n\r\nNoSubfolder\r\n', self.add(b"Ok.", "NoSubfolder"))

    def test_ok_text(self):
        # Before qBittorrent 5.2.
        self.add(b"Ok.")

    def test_json_success(self):
        # qBittorrent 5.2 and later.
        self.add(b'{"added_torrent_ids":["64d67e474d13c31da81afecb310bac2082dd416e"],"failure_count":0,'
                 b'"pending_count":0,"success_count":1}')

    def test_json_failure(self):
        with self.assertRaises(qbittorrent.QbittorrentError):
            self.add(b'{"added_torrent_ids":[],"failure_count":1,"pending_count":0,"success_count":0}')

    def test_fails_text(self):
        with self.assertRaises(qbittorrent.QbittorrentError):
            self.add(b"Fails.")


class ErrorTest(unittest.TestCase):
    """Every failure must be a QbittorrentError, because the steps only expect that."""

    def assert_fails(self, url):
        with patch.object(qbittorrent, "TIMEOUT", 0.2), self.assertRaises(qbittorrent.QbittorrentError):
            qbittorrent.Client(url, "qbt_key").info("abc")

    def test_broken_answers(self):
        answers = {**BROKEN_ANSWERS, "not JSON": b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\n<html>"}
        for name, answer in answers.items():
            with self.subTest(name):
                server = RawServer(answer)
                self.addCleanup(server.close)
                self.assert_fails(server.url)

    def test_http_error(self):
        server = RawServer(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 9\r\n\r\nForbidden")
        self.addCleanup(server.close)
        with self.assertRaisesRegex(qbittorrent.QbittorrentError, "HTTP 403 Forbidden"):
            qbittorrent.Client(server.url, "qbt_key").version()

    def test_nothing_listens(self):
        server = RawServer(b"")
        server.close()
        self.assert_fails(server.url)

    def test_invalid_port(self):
        self.assert_fails("http://localhost:80a")


class CallsTest(unittest.TestCase):
    def test_cant_remove_or_stop_a_torrent(self):
        # SEED_DIR can have the only copy of the data. Add a call here only if it can't lose data.
        calls = {name for name in vars(qbittorrent.Client) if not name.startswith("_")}
        self.assertEqual(calls, {"version", "build_info", "add_torrent_file", "info", "trackers", "files"})

    def test_reads_files(self):
        with patch.object(qbittorrent.urllib.request, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = (
                b'[{"name":"a/b.csv","size":10,"progress":1.0}]'
            )
            files = qbittorrent.Client("http://localhost:8080", "qbt_key").files("abc")
        self.assertEqual(urlopen.call_args.args[0].full_url, "http://localhost:8080/api/v2/torrents/files?hash=abc")
        self.assertEqual(files, [{"name": "a/b.csv", "size": 10, "progress": 1.0}])


if __name__ == "__main__":
    unittest.main()

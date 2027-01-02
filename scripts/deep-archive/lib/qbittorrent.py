"""
A small client for the qBittorrent Web API (https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API).

It can't delete or stop a torrent. Never add that. After a purge, SEED_DIR has the only copy of the archived data.
"""

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 60  # seconds


class QbittorrentError(Exception):
    """Any failure to talk to qBittorrent. The client raises nothing else."""


def torrent_id(v1_hash, v2_hash):
    """
    The ID of a torrent in the Web API. This is the v2 info-hash cut to 20 bytes if there is one, or else the v1
    info-hash.
    """
    return v2_hash[:40] if v2_hash else v1_hash


def check_added(text):
    """
    Raises QbittorrentError unless the torrent was added. qBittorrent 5.2 and later answer with JSON. Older versions
    answer "Ok." or nothing.
    """
    text = text.strip()
    if text in ("Ok.", ""):
        return
    try:
        result = json.loads(text)
    except ValueError:
        raise QbittorrentError(f"Add torrent failed: {text!r}")
    if not isinstance(result, dict) or result.get("failure_count") != 0 or result.get("success_count") != 1:
        raise QbittorrentError(f"Add torrent failed: {text!r}")


def without_default_port(url):
    """
    Removes :80 or :443 from the URL. urllib puts the port in the Host header, and qBittorrent rejects "example.lan:80"
    with 401.
    """
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme, parts.port) in (("http", 80), ("https", 443)):
        parts = parts._replace(netloc=parts.netloc.rsplit(":", 1)[0])
    return urllib.parse.urlunsplit(parts)


class Client:
    def __init__(self, url, api_key):
        """An empty api_key sends no authentication, for a Web API that doesn't need it."""
        try:
            self.url = without_default_port(url)
        except ValueError as e:
            raise QbittorrentError(f"{url} isn't a valid URL: {e}")
        self._auth_headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def _request(self, method, path, data=None, params=None, headers=None):
        url = self.url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {**self._auth_headers, **(headers or {})}
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            raise QbittorrentError(f"{method} {path} failed: HTTP {e.code} {e.read().decode(errors='replace')}")
        except (OSError, http.client.HTTPException) as e:
            raise QbittorrentError(f"{method} {path} failed: {getattr(e, 'reason', e)}")

    def _get_json(self, path, **params):
        text = self._request("GET", path, params=params)
        try:
            return json.loads(text)
        except ValueError:
            raise QbittorrentError(f"GET {path} didn't return JSON: {text[:100]!r}")

    def version(self):
        return self._request("GET", "/api/v2/app/version")

    def build_info(self):
        return self._get_json("/api/v2/app/buildInfo")

    def add_torrent_file(self, torrent_path, save_path, content_layout, category=None):
        """
        Adds a .torrent that uses the files in save_path. With the content layout "NoSubfolder" the files are directly
        in save_path. With "Original" they are in a folder with the name of the torrent.
        """
        boundary = "----everef-deep-archive"
        with open(torrent_path, "rb") as f:
            torrent_bytes = f.read()
        fields = [
            ("savepath", save_path),
            ("autoTMM", "false"),
            ("skip_checking", "false"),
            ("contentLayout", content_layout),
        ]
        if category:
            fields.append(("category", category))
        parts = []
        for name, value in fields:
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n")
        filename = torrent_path.rsplit("/", 1)[-1]
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"torrents\"; filename=\"{filename}\"\r\n"
            "Content-Type: application/x-bittorrent\r\n\r\n"
        )
        body = "".join(parts).encode("utf-8") + torrent_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        check_added(self._request("POST", "/api/v2/torrents/add", data=body, headers=headers))

    def info(self, info_hash):
        """The torrent's info, or None if it isn't in qBittorrent."""
        torrents = self._get_json("/api/v2/torrents/info", hashes=info_hash)
        return torrents[0] if torrents else None

    def trackers(self, info_hash):
        return self._get_json("/api/v2/torrents/trackers", hash=info_hash)

    def files(self, info_hash):
        return self._get_json("/api/v2/torrents/files", hash=info_hash)

    def recheck(self, info_hash):
        self._request("POST", "/api/v2/torrents/recheck", data=urllib.parse.urlencode({"hashes": info_hash}).encode())

    def set_super_seeding(self, info_hash, enable):
        """This has no effect until the torrent is a seed."""
        self._request(
            "POST",
            "/api/v2/torrents/setSuperSeeding",
            data=urllib.parse.urlencode({"hashes": info_hash, "value": "true" if enable else "false"}).encode(),
        )

"""
The trackers for new torrents (lib/trackers.txt, NOTES.md "Trackers"), and a check that they answer.
"""

import http.client
import os
import secrets
import socket
import struct
import urllib.error
import urllib.parse
import urllib.request

GOOD_TRACKERS_PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)), "trackers.txt")


def load_good_trackers(path=GOOD_TRACKERS_PATH):
    trackers = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                trackers.append(line)
    return trackers


GOOD_TRACKERS = load_good_trackers()

# 00-preflight fails if fewer trackers answer.
MIN_WORKING_TRACKERS = 3

TRACKER_SCHEMES = ("udp://", "http://", "https://")

# A connect request in the UDP tracker protocol (BEP 15).
CONNECT_MAGIC = 0x41727101980
CONNECT_ACTION = 0
CONNECT_TIMEOUT = 5  # seconds

# HTTP trackers get an announce for a random info-hash (BEP 3). Any bencoded dictionary is a good answer, even an error.
HTTP_MAX_RESPONSE = 4096


def check_tracker(url, timeout=CONNECT_TIMEOUT):
    """
    Returns (True, None) if the tracker answers, or (False, reason). A URL that isn't UDP or HTTP(S) gives (None,
    reason).
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "udp":
        return check_udp_tracker(parts, timeout)
    if parts.scheme in ("http", "https"):
        return check_http_tracker(url, timeout)
    return None, "not UDP, HTTP or HTTPS: not checked"


def check_udp_tracker(parts, timeout):
    if not parts.hostname or not parts.port:
        return False, "no host or port in the URL"
    transaction_id = secrets.randbits(32)
    packet = struct.pack(">QII", CONNECT_MAGIC, CONNECT_ACTION, transaction_id)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(packet, (parts.hostname, parts.port))
            response, _ = sock.recvfrom(16)
    except OSError as e:
        return False, str(e) or type(e).__name__
    if len(response) < 16:
        return False, f"short response ({len(response)} bytes)"
    action, reply_transaction_id, _connection_id = struct.unpack(">IIQ", response[:16])
    if action != CONNECT_ACTION or reply_transaction_id != transaction_id:
        return False, "unexpected connect response"
    return True, None


def check_http_tracker(url, timeout):
    parts = urllib.parse.urlsplit(url)
    if not parts.hostname:
        return False, "no host in the URL"
    query = urllib.parse.urlencode(
        {
            "info_hash": secrets.token_bytes(20),
            "peer_id": b"-EV0001-" + secrets.token_bytes(12),
            "port": 6881,
            "uploaded": 0,
            "downloaded": 0,
            "left": 1,
            "compact": 1,
            "numwant": 0,
        }
    )
    separator = "&" if parts.query else "?"
    try:
        with urllib.request.urlopen(f"{url}{separator}{query}", timeout=timeout) as response:
            body = response.read(HTTP_MAX_RESPONSE)
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except (OSError, ValueError, http.client.HTTPException) as e:
        return False, str(e) or type(e).__name__
    if not body.startswith(b"d"):
        return False, "response isn't a bencoded dictionary"
    return True, None


def check_trackers(trackers, timeout=CONNECT_TIMEOUT):
    """Returns (url, ok, reason) for each tracker."""
    return [(url, *check_tracker(url, timeout)) for url in trackers]

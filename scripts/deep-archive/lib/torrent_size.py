"""
Estimates the size of a v1 .torrent and its number of bdecode tokens from file paths and sizes.

Files can be added one at a time, in any order. Each file adds an entry with its path, size and modification time. Each
piece of the total adds 20 bytes. Everything else is in FIXED_BYTES. The estimate must never be too low, because 01-find
uses it to stay below MAX_TORRENT_BYTES.
"""

import math

# A generous allowance for the trackers, the comment, the other top-level keys and the root files.
FIXED_BYTES = 4096
FIXED_TOKENS = 200


def _str(length):
    """The bencoded length of a string with this many bytes."""
    return len(str(length)) + 1 + length


def _int(n):
    """The bencoded length of an integer."""
    return len(str(n)) + 2


_LENGTH = _str(len("length"))
# A POSIX timestamp has 10 digits until the year 2286.
_MTIME = _str(len("mtime")) + _int(9_999_999_999)
_PATH = _str(len("path"))


class TorrentSize:
    def __init__(self, piece_size):
        self.piece_size = piece_size
        self.files = 0
        self._total_size = 0
        self._entry_bytes = 0
        self._entry_tokens = 0

    def add(self, path, size):
        """path is relative to the root folder of the torrent."""
        parts = [len(p.encode("utf-8")) for p in path.split("/")]
        self.files += 1
        self._total_size += size
        # d6:lengthi<size>e5:mtimei<mtime>e4:pathl<parts>ee
        self._entry_bytes += 2 + _LENGTH + _int(size) + _MTIME + _PATH + 2 + sum(_str(p) for p in parts)
        self._entry_tokens += 10 + len(parts)

    @property
    def pieces(self):
        """Files share pieces in v1, so this comes from the total size."""
        return math.ceil(self._total_size / self.piece_size)

    @property
    def bytes(self):
        return FIXED_BYTES + self._entry_bytes + 20 * self.pieces

    @property
    def tokens(self):
        # +2 for the "pieces" key and its value.
        return FIXED_TOKENS + self._entry_tokens + 2

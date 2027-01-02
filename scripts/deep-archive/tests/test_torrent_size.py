"""
Tests for lib/torrent_size.py. RealTorrentTest compares the estimate with the size of a real torrent, and needs
libtorrent. The estimate may be too high, but never too low.
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
from torrent_size import FIXED_BYTES, TorrentSize  # noqa: E402

try:
    import libtorrent as lt

    LIBTORRENT = True
except ImportError:
    LIBTORRENT = False

PIECE_SIZE = 16 * 1024  # small, so hashing a handful of KB of real files is instant
MTIME = 1_700_000_000  # any non-zero POSIX timestamp


class TorrentSizeTest(unittest.TestCase):
    def test_empty_is_just_the_fixed_allowance(self):
        torrent = TorrentSize(PIECE_SIZE)
        self.assertEqual(torrent.bytes, FIXED_BYTES)
        self.assertEqual(torrent.pieces, 0)
        self.assertEqual(torrent.files, 0)

    def test_adding_a_file_never_shrinks_the_estimate(self):
        torrent = TorrentSize(PIECE_SIZE)
        before = torrent.bytes
        torrent.add("a/b.csv", 12345)
        self.assertGreater(torrent.bytes, before)

    def test_a_bigger_file_needs_more_pieces(self):
        small = TorrentSize(PIECE_SIZE)
        small.add("a.bin", PIECE_SIZE)
        big = TorrentSize(PIECE_SIZE)
        big.add("a.bin", PIECE_SIZE * 10)
        self.assertGreater(big.pieces, small.pieces)
        self.assertGreater(big.bytes, small.bytes)

    def test_a_longer_path_costs_more_than_a_shorter_one(self):
        short = TorrentSize(PIECE_SIZE)
        short.add("a.bin", 100)
        long_path = TorrentSize(PIECE_SIZE)
        long_path.add("a/much/deeper/directory/structure/a.bin", 100)
        self.assertGreater(long_path.bytes, short.bytes)

    def test_pieces_come_from_the_running_total_not_per_file(self):
        # Small files can share one piece in v1.
        shared = TorrentSize(PIECE_SIZE)
        shared.add("a.bin", PIECE_SIZE // 4)
        shared.add("b.bin", PIECE_SIZE // 4)
        self.assertEqual(shared.pieces, 1)

    def test_files_can_be_added_in_any_order(self):
        forward = TorrentSize(PIECE_SIZE)
        for path, size in [("a.bin", 100), ("b/c.bin", 200), ("b/d.bin", 300)]:
            forward.add(path, size)
        backward = TorrentSize(PIECE_SIZE)
        for path, size in reversed([("a.bin", 100), ("b/c.bin", 200), ("b/d.bin", 300)]):
            backward.add(path, size)
        self.assertEqual(forward.bytes, backward.bytes)
        self.assertEqual(forward.pieces, backward.pieces)
        self.assertEqual(forward.files, backward.files)


@unittest.skipUnless(LIBTORRENT, "libtorrent Python bindings aren't installed")
class RealTorrentTest(unittest.TestCase):
    def _build(self, files, readme_bytes=b"EVE Ref Deep Archive test README\n"):
        """Returns (actual .torrent size, TorrentSize estimate of the data files). files is {path: size}."""
        name = "everef-eve-online-deep-archive-2024-01-01"
        with tempfile.TemporaryDirectory() as parent:
            content_dir = os.path.join(parent, name)
            os.makedirs(content_dir)
            for path, size in files.items():
                full = os.path.join(content_dir, path)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as f:
                    f.write((b"EVE Ref deep archive test data. " * (size // 32 + 1))[:size])
                os.utime(full, (MTIME, MTIME))
            readme_path = os.path.join(content_dir, f"{name}-README.md")
            with open(readme_path, "wb") as f:
                f.write(readme_bytes)
            os.utime(readme_path, (MTIME, MTIME))

            fs = lt.file_storage()
            for path in sorted(files) + [f"{name}-README.md"]:
                full = os.path.join(content_dir, path)
                fs.add_file(f"{name}/{path}", os.path.getsize(full), 0, MTIME)
            ct = lt.create_torrent(fs, PIECE_SIZE, lt.create_torrent.v1_only | lt.create_torrent.modification_time)
            for tier, tracker in enumerate(
                ["udp://tracker1.example.com:1337/announce", "udp://tracker2.example.com:1337/announce"]
            ):
                ct.add_tracker(tracker, tier)
            ct.set_comment(
                "EVE Ref Deep Archive: everef-eve-online-deep-archive-2024-01-01\n"
                "Data from 2020–2024. Datasets: a, b, c, e.\n"
                "What this is, how to use it and how to help seed: https://docs.everef.net/datasets/deep-archive.html\n"
                "File list: https://data.everef.net/deep-archive/everef-eve-online-deep-archive-2024-01-01.txt"
            )
            ct.set_creator("EVE Ref (libtorrent test)")
            lt.set_piece_hashes(ct, parent)
            actual_bytes = len(lt.bencode(ct.generate()))

        estimate = TorrentSize(PIECE_SIZE)
        for path, size in files.items():
            estimate.add(path, size)
        return actual_bytes, estimate

    def test_estimate_is_close_to_a_real_torrent(self):
        files = {
            "a/empty.bin": 0,
            "a/one-byte.bin": 1,
            "b/exactly-one-piece.bin": PIECE_SIZE,
            "b/one-byte-under-a-piece.bin": PIECE_SIZE - 1,
            "b/one-byte-over-a-piece.bin": PIECE_SIZE + 1,
            "c/d/several-pieces.bin": PIECE_SIZE * 5,  # multi-piece
            "e/unicode-éè.bin": 10,  # non-ASCII byte length in the path matters to the estimate
        }
        actual_bytes, estimate = self._build(files)

        self.assertGreaterEqual(
            estimate.bytes,
            actual_bytes,
            f"estimate {estimate.bytes} undershoots the real .torrent ({actual_bytes} bytes)",
        )
        # The fixed parts of this torrent are smaller than FIXED_BYTES, so the difference must be too.
        self.assertLess(
            estimate.bytes - actual_bytes,
            FIXED_BYTES,
            f"estimate {estimate.bytes} is more than FIXED_BYTES ({FIXED_BYTES}) over the real size ({actual_bytes})",
        )

    def test_estimate_scales_with_many_small_files(self):
        # Many small dated files, like a real selection.
        files = {f"market-orders/history/2022/{month:02d}/{day:02d}/orders.csv.bz2": 5000 for month in range(1, 4) for day in range(1, 29)}
        actual_bytes, estimate = self._build(files)
        self.assertGreaterEqual(estimate.bytes, actual_bytes)
        self.assertLess(estimate.bytes - actual_bytes, FIXED_BYTES)

    def test_estimate_scales_with_many_tiny_files(self):
        # With this many files, one byte too few per file is more than the spare room in FIXED_BYTES.
        files = {f"incursions/history/2022/{day:04d}/incursions.json": 20 for day in range(1, 5001)}
        actual_bytes, estimate = self._build(files)
        self.assertGreaterEqual(estimate.bytes, actual_bytes)
        self.assertLess(estimate.bytes - actual_bytes, FIXED_BYTES)
        # Files share pieces.
        self.assertLess(estimate.pieces, len(files))


if __name__ == "__main__":
    unittest.main()

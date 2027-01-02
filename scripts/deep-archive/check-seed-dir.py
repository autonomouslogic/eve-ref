#!/usr/bin/env python3
"""
Checks all of SEED_DIR against the signed torrents in SEED_DIR/.torrents/, and that qBittorrent seeds them. It isn't a
workflow step. It's read-only, and you can run it at any time.

Every file must belong to exactly one torrent, with the right size and modification time. With --full it also reads
every file and compares its checksum, which is slow.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
import seed_dir  # noqa: E402
from qbittorrent import Client, QbittorrentError  # noqa: E402
from workflow import (  # noqa: E402
    TORRENTS_DIR_NAME,
    error,
    fail,
    fmt_count,
    load_env,
    ok,
    qbittorrent_save_path,
    qbittorrent_settings,
    required_dir,
    section,
)

LOG_SAMPLE = 20


def main():
    args = parse_args()
    load_env()
    seed = required_dir("SEED_DIR")
    torrents_dir = os.path.join(seed, TORRENTS_DIR_NAME)

    section("Torrents")
    try:
        torrents, disk, problems = seed_dir.quick_check(seed, torrents_dir)
    except seed_dir.SeedDirError as e:
        fail(str(e))
    print(f"{fmt_count(len(torrents))} signed torrents in {torrents_dir}, {fmt_count(len(disk))} files on disk")

    section("Ownership")
    if problems:
        report(problems)
    else:
        print("Every file is owned by exactly one torrent, no collisions once merged")

    section("qBittorrent")
    url, api_key = qbittorrent_settings()
    try:
        client = Client(url, api_key)
        client.version()
    except QbittorrentError as e:
        fail(f"Can't reach qBittorrent at {url}: {e}")
    expected_save_path = qbittorrent_save_path(seed)
    qbittorrent_problems = seed_dir.check_qbittorrent(client, torrents, expected_save_path)
    problems += qbittorrent_problems
    if qbittorrent_problems:
        report(qbittorrent_problems)
    else:
        print(f"All {fmt_count(len(torrents))} torrents seeding cleanly, save path {expected_save_path}")

    if args.full:
        section("sha256sum -c")
        seed_dir.check_sha256(torrents, seed)
        print(f"sha256sum -c passed for all {fmt_count(len(torrents))} torrents, from {seed}")

    if problems:
        fail(f"{fmt_count(len(problems))} problems with {seed}")
    ok(f"SEED_DIR OK: {fmt_count(len(torrents))} torrents, {fmt_count(len(disk))} files")


def report(problems):
    for problem in problems[:LOG_SAMPLE]:
        error(f"  {problem}")
    if len(problems) > LOG_SAMPLE:
        error(f"  ... and {fmt_count(len(problems) - LOG_SAMPLE)} more")


def parse_args():
    parser = argparse.ArgumentParser(description="Check the merged SEED_DIR tree against its signed torrents.")
    parser.add_argument("--full", action="store_true", help="also run sha256sum -c for every torrent (slow)")
    return parser.parse_args()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Step 08 of the torrent workflow: checks that qBittorrent seeds the torrent, and that SEED_DIR matches its torrents.

It waits while qBittorrent checks the files. The torrent must then be at 100% with 0 bytes downloaded. A download means
that the files on disk don't match the torrent. At least one tracker must work. It's read-only.
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
import seed_dir  # noqa: E402
from qbittorrent import Client, QbittorrentError  # noqa: E402
from trackers import TRACKER_SCHEMES  # noqa: E402
from workflow import (  # noqa: E402
    TORRENTS_DIR_NAME,
    Workflow,
    error,
    fail,
    fmt_bytes,
    fmt_count,
    fmt_duration,
    ok,
    qbittorrent_settings,
    section,
)

STEP = "check-seed"
SEEDING_STATES = {"uploading", "stalledUP", "queuedUP", "forcedUP"}
CHECKING_STATES = {"checkingUP", "checkingDL", "checkingResumeData", "allocating", "queuedForChecking"}
CHECK_POLL_INTERVAL = 5  # seconds
CHECK_REPORT_INTERVAL = 60  # seconds between progress lines
TRACKER_WORKING = 2  # status in the Web API


def main():
    started = time.monotonic()
    workflow = Workflow()
    workflow.begin(STEP)
    torrent_id = workflow.torrent_id()
    seed_done = workflow.read_done("seed")
    info_hash = seed_done["summary"]["info_hash"]
    qbittorrent_id = seed_done["summary"]["qbittorrent_id"]

    section("qBittorrent")
    url, api_key = qbittorrent_settings()
    try:
        client = Client(url, api_key)
        info = client.info(qbittorrent_id)
    except QbittorrentError as e:
        fail(f"Can't reach qBittorrent at {url}: {e}")
    if info is None:
        fail(f"Torrent {qbittorrent_id} isn't in qBittorrent")

    problems = []
    if info["state"] in CHECKING_STATES:
        try:
            info = wait_while_checking(client, qbittorrent_id)
        except QbittorrentError as e:
            fail(f"Lost qBittorrent while it was checking: {e}")
        if info is None:
            fail(f"Torrent {qbittorrent_id} disappeared from qBittorrent while it was checking")
    progress_pct = info["progress"] * 100
    print(f"State: {info['state']}, progress {progress_pct:.2f}%, downloaded {fmt_bytes(info['downloaded'])}")
    if info["progress"] != 1.0:
        problems.append(f"progress is {progress_pct:.2f}%, not 100%")
    if info["downloaded"] != 0:
        problems.append(
            f"{fmt_bytes(info['downloaded'])} downloaded: the files on disk didn't match the torrent. "
            "Investigate before re-seeding -- don't just add it again"
        )
    if info["state"] not in SEEDING_STATES:
        problems.append(f"state is {info['state']!r}, not a seeding state ({sorted(SEEDING_STATES)})")
    try:
        files = client.files(qbittorrent_id)
    except QbittorrentError as e:
        fail(f"Can't read the torrent's files: {e}")
    with_root_folder = files_with_root_folder(files, torrent_id)
    if with_root_folder:
        problems.append(
            f"{len(with_root_folder)} file(s) still under a {torrent_id}/ root folder: not merged "
            "(content layout isn't NoSubfolder, or this was re-added with Original by mistake)"
        )
    else:
        print(f"{len(files)} files, none under a {torrent_id}/ root folder: merged, NoSubfolder confirmed")

    section("Trackers")
    try:
        trackers = client.trackers(qbittorrent_id)
    except QbittorrentError as e:
        fail(f"Can't read trackers: {e}")
    working = working_trackers(trackers)
    for t in trackers:
        if t["url"].startswith(TRACKER_SCHEMES):
            print(f"  {t['url']}: status {t['status']} ({t.get('msg') or 'ok'}), {t.get('num_seeds', 0)} seeds")
    if not working:
        problems.append("no tracker reports as working yet (give it a few minutes and rerun)")
    else:
        print(f"{len(working)} tracker(s) working")

    if problems:
        for problem in problems:
            error(f"  {problem}")
        fail(f"{len(problems)} problems with the seed")

    section("SEED_DIR inventory")
    torrents_dir = os.path.join(workflow.seed_dir, TORRENTS_DIR_NAME)
    try:
        torrents, disk, inventory_problems = seed_dir.quick_check(workflow.seed_dir, torrents_dir)
    except seed_dir.SeedDirError as e:
        fail(str(e))
    if inventory_problems:
        for problem in inventory_problems[:20]:
            error(f"  {problem}")
        fail(f"{fmt_count(len(inventory_problems))} problems in {workflow.seed_dir} (check-seed-dir.py for more)")
    print(f"{fmt_count(len(torrents))} torrents, {fmt_count(len(disk))} files, all owned, no collisions")

    workflow.complete(
        STEP,
        torrent_id,
        {
            "info_hash": info_hash,
            "progress": info["progress"],
            "state": info["state"],
            "working_trackers": len(working),
        },
    )
    print(f"Done in {fmt_duration(time.monotonic() - started)}")
    ok(f"Check seed OK for {torrent_id}")


def wait_while_checking(
    client,
    info_hash,
    interval=CHECK_POLL_INTERVAL,
    report_interval=CHECK_REPORT_INTERVAL,
    sleep=time.sleep,
    monotonic=time.monotonic,
):
    """Waits until qBittorrent has checked the files. Returns the torrent's info, or None if it's gone."""
    last_report = None
    while True:
        info = client.info(info_hash)
        if info is None or info["state"] not in CHECKING_STATES:
            return info
        now = monotonic()
        if last_report is None or now - last_report >= report_interval:
            print(f"Checking: {info['progress'] * 100:.2f}% ({info['state']})")
            last_report = now
        sleep(interval)


def files_with_root_folder(files, torrent_id):
    """The files that are still in a <ID>/ folder, which means that the layout isn't NoSubfolder."""
    prefix = torrent_id + "/"
    return [f["name"] for f in files if f["name"].replace("\\", "/").startswith(prefix)]


def working_trackers(trackers):
    """The trackers that work. qBittorrent also lists DHT, PeX and LSD as trackers, and they don't count."""
    return [t for t in trackers if t["url"].startswith(TRACKER_SCHEMES) and t.get("status") == TRACKER_WORKING]


if __name__ == "__main__":
    main()

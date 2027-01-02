#!/usr/bin/env python3
"""
Step 07 of the torrent workflow: moves the staged files into SEED_DIR and adds the torrent to qBittorrent.

It links each file to its site path in SEED_DIR, checks the links, then removes the staged copies (lib/merge.py). An
existing file is never replaced. If it fails or is interrupted, run it again. A torrent that is already in qBittorrent
isn't added again.

The torrent must have the content layout NoSubfolder. With Original, qBittorrent doesn't find the files and starts to
download (NOTES.md "Merged seed directory").
"""

import filecmp
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
import merge  # noqa: E402
from qbittorrent import Client, QbittorrentError  # noqa: E402
from qbittorrent import torrent_id as qbittorrent_torrent_id  # noqa: E402
from workflow import (  # noqa: E402
    Workflow,
    error,
    fail,
    fmt_count,
    fmt_duration,
    ok,
    qbittorrent_save_path,
    qbittorrent_settings,
    section,
    verify_signature,
    warning,
)

STEP = "seed"
WAIT_TIMEOUT = 60  # seconds for a new torrent to show up in qBittorrent
WAIT_INTERVAL = 2
LOG_SAMPLE = 20


def main():
    started = time.monotonic()
    workflow = Workflow()
    workflow.begin(STEP)
    torrent_id = workflow.torrent_id()
    make_torrent = workflow.read_done("make-torrent")
    v1_hash = make_torrent["summary"]["v1_info_hash"]
    qbittorrent_id = qbittorrent_torrent_id(v1_hash, make_torrent["summary"]["v2_info_hash"])
    torrent_path = os.path.join(workflow.scratch_dir, f"{torrent_id}.torrent")
    content_dir = workflow.content_dir(torrent_id)

    section("Torrent signature")
    verify_signature(torrent_path)

    section("Torrent copy")
    torrents_dir = workflow.torrents_dir()
    os.makedirs(torrents_dir, exist_ok=True)
    copy_torrent_files(torrents_dir, workflow.scratch_dir, torrent_id)
    print(f"Copied into {torrents_dir}: {torrent_id}.torrent, {torrent_id}.torrent.minisig")

    section("Torrent entries")
    check_torrent_identity(torrent_path, torrent_id, v1_hash)
    entries = read_torrent_entries(torrent_path)
    print(f"{fmt_count(len(entries))} files in the torrent (data and root files)")

    section("Merge plan")
    plan_path = os.path.join(workflow.scratch_dir, "merge-plan.json")
    plan = load_or_build_plan(plan_path, content_dir, workflow.seed_dir, entries)
    print(f"{fmt_count(len(plan))} files to merge into {workflow.seed_dir}")

    section("Merge")
    try:
        merge.link_all(plan)
    except merge.MergeError as e:
        fail(str(e))
    problems = merge.verify_all(plan)
    if problems:
        for problem in problems[:LOG_SAMPLE]:
            error(f"  {problem}")
        fail(f"{fmt_count(len(problems))} problems after linking into {workflow.seed_dir}: investigate before going on")
    try:
        removed = merge.unlink_staging(plan)
    except merge.MergeError as e:
        fail(str(e))
    merge.remove_empty_staging_dirs(content_dir)
    print(f"Linked {fmt_count(len(plan))} files into {workflow.seed_dir}, removed {fmt_count(len(removed))} staging copies")
    report_leftovers(content_dir)

    section("qBittorrent")
    url, api_key = qbittorrent_settings()
    try:
        client = Client(url, api_key)
        version = client.version()
    except QbittorrentError as e:
        fail(f"Can't reach qBittorrent at {url}: {e}")
    print(f"{url}: qBittorrent {version}")

    section("Add torrent")
    save_path = qbittorrent_save_path(workflow.seed_dir)
    info = add_torrent(client, qbittorrent_id, torrent_path, save_path)
    print(f"{qbittorrent_id}: state {info['state']}, {info['num_seeds']} seeds reported")

    section("Read back")
    if info["save_path"] != save_path:
        fail(f"qBittorrent has the torrent with the save path {info['save_path']}, expected {save_path}")
    check_no_subfolder(client, qbittorrent_id, entries)
    print(f"qBittorrent reports {fmt_count(len(entries))} files with no subfolder, matching the merged layout")

    print("qBittorrent checks the files itself when a torrent is added. Run 08-check-seed once it reaches 100%.")

    workflow.complete(
        STEP,
        torrent_id,
        {
            "info_hash": v1_hash,
            "qbittorrent_id": qbittorrent_id,
            "save_path": save_path,
            "content_layout": "NoSubfolder",
            "merged_files": len(plan),
        },
    )
    print(f"Done in {fmt_duration(time.monotonic() - started)}")
    ok(f"Seed OK for {torrent_id}")


def copy_torrent_files(torrents_dir, scratch_dir, torrent_id):
    """Copies the .torrent and its signature to SEED_DIR/.torrents/. Fails if a different copy is there."""
    for name in (f"{torrent_id}.torrent", f"{torrent_id}.torrent.minisig"):
        src = os.path.join(scratch_dir, name)
        dst = os.path.join(torrents_dir, name)
        if not os.path.isfile(src):
            fail(f"Not found: {src}")
        if os.path.exists(dst):
            if not filecmp.cmp(src, dst, shallow=False):
                fail(f"{dst} already exists and differs from {src}: resolve by hand")
            continue
        tmp = dst + ".tmp"
        shutil.copyfile(src, tmp)
        os.rename(tmp, dst)


def check_torrent_identity(torrent_path, torrent_id, expected_v1_hash):
    """Checks that this is the torrent that 05-make-torrent made."""
    import libtorrent as lt

    ti = lt.torrent_info(torrent_path)
    if ti.name() != torrent_id:
        fail(f"{torrent_path}: name {ti.name()!r}, expected {torrent_id!r}")
    v1_hash = str(ti.info_hashes().v1)
    if v1_hash != expected_v1_hash:
        fail(f"{torrent_path}: v1 info-hash {v1_hash}, expected {expected_v1_hash} (05-make-torrent's)")


def read_torrent_entries(torrent_path):
    """
    Returns (path, size, modification time) for every file in the torrent. It reads the bencoded data, because
    libtorrent doesn't return modification times.
    """
    import libtorrent as lt

    with open(torrent_path, "rb") as f:
        data = f.read()
    info = lt.bdecode(data)[b"info"]
    entries = []
    for file_e in info[b"files"]:
        path = "/".join(part.decode("utf-8") for part in file_e[b"path"])
        entries.append((path, file_e[b"length"], file_e[b"mtime"]))
    return entries


def load_or_build_plan(plan_path, content_dir, seed_dir, entries):
    """
    Returns the saved merge plan from an earlier run, or builds and saves a new one. The plan can't be built again after
    files have left the staging folder.
    """
    if os.path.isfile(plan_path):
        with open(plan_path, encoding="utf-8") as f:
            return json.load(f)
    try:
        plan = merge.build_plan(content_dir, seed_dir, entries)
    except merge.MergeError as e:
        fail(str(e))
    tmp = plan_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2, sort_keys=True)
    os.rename(tmp, plan_path)
    return plan


def report_leftovers(content_dir):
    """Warns about staged files that aren't in the torrent. The next 00-preflight stops if they're still there."""
    if not os.path.exists(content_dir):
        return
    warning(f"{content_dir} still has files that aren't in the torrent: remove them by hand, e.g.")
    leftovers = [os.path.join(folder, name) for folder, _folders, names in os.walk(content_dir) for name in names]
    for path in sorted(leftovers)[:LOG_SAMPLE]:
        warning(f"  {path}")


def add_torrent(client, qbittorrent_id, torrent_path, save_path):
    """Adds the torrent, unless an earlier run did. Returns its info from qBittorrent."""
    try:
        info = client.info(qbittorrent_id)
        if info is not None:
            print("Already in qBittorrent from an earlier run, not added again")
            return info
        print(f"Adding {torrent_path}, save path {save_path}, content layout NoSubfolder")
        client.add_torrent_file(torrent_path, save_path, "NoSubfolder")
        info = wait_for(client, qbittorrent_id)
    except QbittorrentError as e:
        fail(f"Can't add the torrent to qBittorrent: {e}")
    if info is None:
        fail(f"qBittorrent didn't report {qbittorrent_id} within {WAIT_TIMEOUT}s")
    return info


def check_no_subfolder(client, qbittorrent_id, entries):
    """Checks that qBittorrent uses the NoSubfolder layout."""
    try:
        reported = client.files(qbittorrent_id)
    except QbittorrentError as e:
        fail(f"Can't read the torrent's files back from qBittorrent: {e}")
    reported_names = sorted(f["name"].replace("\\", "/") for f in reported)
    expected_names = sorted(path for path, _size, _mtime in entries)
    if reported_names != expected_names:
        fail(
            "qBittorrent's file names don't match the merged, no-subfolder layout "
            f"({fmt_count(len(reported_names))} reported, {fmt_count(len(expected_names))} expected): if this is a "
            "re-add after lost resume data, remove it and re-add with content layout NoSubfolder, never Original"
        )


def wait_for(client, info_hash):
    deadline = time.monotonic() + WAIT_TIMEOUT
    while time.monotonic() < deadline:
        info = client.info(info_hash)
        if info is not None:
            return info
        time.sleep(WAIT_INTERVAL)
    return None


if __name__ == "__main__":
    main()

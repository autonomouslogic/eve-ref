#!/usr/bin/env python3
"""
Step d00 of the purge: checks the setup before anything else runs.

It checks the tools, SEED_DIR, qBittorrent and the published torrents. After the purge, SEED_DIR has the only copy of
the deleted files. It reports every problem, then aborts. It writes only to PURGE_DIR.
"""

import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
import seed_dir  # noqa: E402
from purge import (  # noqa: E402
    PurgeWorkflow,
    archived_data_files,
    check_published,
    check_qbittorrent,
    fail_on,
    purge_step_name,
)
from workflow import (  # noqa: E402
    data_remote,
    fail,
    fmt_count,
    is_inside,
    load_env,
    lock,
    ok,
    print_env_overrides,
    section,
    start_log,
)

STEP = "preflight"


def main():
    env_file = load_env()
    purge_dir = prepare_purge_dir()
    lock(purge_dir)
    start_log(purge_dir, STEP, label=purge_step_name(STEP))
    print(f"Settings from {env_file}" if env_file else "Settings from the environment only (no torrents.env)")
    print_env_overrides()
    workflow = PurgeWorkflow()
    remote = data_remote()
    problems = []

    section("Directories")
    entries = sorted(e for e in os.listdir(purge_dir) if e != "log")
    if entries:
        problems.append(f"PURGE_DIR isn't empty: {len(entries)} entries, e.g. {entries[0]}")
    print(f"PURGE_DIR: {purge_dir}")
    print(f"SEED_DIR: {workflow.seed_dir}")
    torrents_dir = workflow.torrents_dir()
    if not os.path.isdir(torrents_dir):
        fail(f"{torrents_dir} not found: is SEED_DIR the right directory?")

    section("Tools")
    check_tools()

    section("SEED_DIR")
    try:
        torrents, disk, seed_problems = seed_dir.quick_check(workflow.seed_dir, torrents_dir)
    except seed_dir.SeedDirError as e:
        fail(str(e))
    if not torrents:
        fail(f"No torrents in {torrents_dir}: nothing is archived")
    print(f"{len(torrents)} signed torrents, {fmt_count(len(disk))} files on disk")
    problems += seed_problems
    archived, archive_problems = archived_data_files(torrents)
    problems += archive_problems
    print(f"{fmt_count(len(archived))} data files in the torrents")

    section("qBittorrent")
    problems += check_qbittorrent(workflow.seed_dir, torrents)

    section("Site")
    published_problems = check_published(remote, torrents_dir, torrents, archived, purge_dir)
    problems += published_problems
    if not published_problems:
        print(f"All {len(torrents)} published .torrent and .txt files match")

    fail_on(problems, "Preflight found problems")
    workflow.complete(STEP, {"torrents": sorted(torrents), "files": len(archived)})
    ok("Purge preflight OK")


def prepare_purge_dir():
    """Returns PURGE_DIR, and creates it if it's missing."""
    value = os.environ.get("PURGE_DIR", "").strip()
    if not value:
        fail("PURGE_DIR is not set (environment or torrents.env)")
    path = os.path.realpath(value)
    seed = os.environ.get("SEED_DIR", "").strip()
    if seed and (is_inside(path, os.path.realpath(seed)) or is_inside(os.path.realpath(seed), path)):
        fail("PURGE_DIR and SEED_DIR must be separate, neither inside the other")
    os.makedirs(path, exist_ok=True)
    if not os.access(path, os.W_OK | os.X_OK):
        fail(f"PURGE_DIR is not writable: {path}")
    return path


def check_tools():
    for tool in ("rclone", "docker"):
        if shutil.which(tool) is None:
            fail(f"Missing required tool: {tool}")
    docker = subprocess.run(["docker", "version"], capture_output=True, text=True)
    if docker.returncode != 0:
        fail("Docker isn't running: minisign runs through it")
    try:
        import libtorrent
    except ImportError:
        fail("Missing required tool: libtorrent Python bindings")
    if int(libtorrent.__version__.split(".")[0]) < 2:
        fail(f"libtorrent must be 2.x, found {libtorrent.__version__}")
    print(f"rclone, Docker and libtorrent {libtorrent.__version__} found")


if __name__ == "__main__":
    main()

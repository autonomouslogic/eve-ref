"""
Checks SEED_DIR as a whole against the signed torrents in SEED_DIR/.torrents/ (NOTES.md "Merged seed directory").
"""

import glob
import os
from collections import defaultdict

from workflow import STAGING_DIR_NAME, TORRENTS_DIR_NAME, merge_conflicts, verify_sha256sums, verify_signature

SEEDING_STATES = {"uploading", "stalledUP", "queuedUP", "forcedUP"}


class SeedDirError(Exception):
    pass


def read_torrent_entries(torrent_path):
    """
    Returns (torrent ID, {path: (size, modification time)}). It reads the bencoded data, because libtorrent doesn't
    return modification times.
    """
    import libtorrent as lt

    with open(torrent_path, "rb") as f:
        data = f.read()
    info = lt.bdecode(data)[b"info"]
    torrent_id = info[b"name"].decode("utf-8")
    files = {}
    for file_e in info[b"files"]:
        path = "/".join(part.decode("utf-8") for part in file_e[b"path"])
        files[path] = (file_e[b"length"], file_e[b"mtime"])
    return torrent_id, files


def load_torrents(torrents_dir):
    """
    Returns {torrent ID: {"files": {path: (size, modification time)}, "v1_hash": str}} for every torrent in the folder.
    Verifies each signature first, and fails on a bad one.
    """
    torrents = {}
    for torrent_path in sorted(glob.glob(os.path.join(torrents_dir, "*.torrent"))):
        verify_signature(torrent_path)
        torrent_id, files = read_torrent_entries(torrent_path)
        expected_name = os.path.basename(torrent_path)[: -len(".torrent")]
        if torrent_id != expected_name:
            raise SeedDirError(f"{torrent_path}: torrent name {torrent_id!r} != file name {expected_name!r}")
        import libtorrent as lt

        ti = lt.torrent_info(torrent_path)
        torrents[torrent_id] = {"files": files, "v1_hash": str(ti.info_hashes().v1)}
    return torrents


def disk_paths(seed_dir):
    """
    Returns {path: (size, modification time)} for every file in SEED_DIR. Dot-folders are skipped. A symlink has its own
    size and time, so it never counts as a copy of an archived file.
    """
    skip_top = {STAGING_DIR_NAME, TORRENTS_DIR_NAME}
    paths = {}
    for dirpath, dirnames, filenames in os.walk(seed_dir, followlinks=False):
        rel_dir = os.path.relpath(dirpath, seed_dir)
        parts = [] if rel_dir == "." else rel_dir.split(os.sep)
        if parts and (parts[0] in skip_top or parts[0].startswith(".")):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = (f"{rel_dir}/{name}" if rel_dir != "." else name).replace(os.sep, "/")
            stat = os.lstat(full)
            paths[rel] = (stat.st_size, int(stat.st_mtime))
    return paths


def check_ownership(torrents, disk_stats):
    """
    Finds files that belong to no torrent or to more than one, and files that are missing or changed. disk_stats comes
    from disk_paths.
    """
    problems = []
    owners = defaultdict(list)
    for torrent_id, info in torrents.items():
        for path in info["files"]:
            owners[path].append(torrent_id)
    for path, ids in sorted(owners.items()):
        if len(ids) > 1:
            problems.append(f"{path}: owned by {len(ids)} torrents: {sorted(ids)}")
    for path in sorted(set(disk_stats) - set(owners)):
        problems.append(f"{path}: on disk but not owned by any torrent")
    for torrent_id, info in sorted(torrents.items()):
        for path, (size, mtime) in sorted(info["files"].items()):
            stat = disk_stats.get(path)
            if stat is None:
                problems.append(f"{path}: owned by {torrent_id} but missing from disk")
            elif stat != (size, mtime):
                problems.append(
                    f"{path}: owned by {torrent_id}, disk has {stat[0]} bytes modified {stat[1]}, "
                    f"the torrent expects {size} bytes modified {mtime}"
                )
    return problems


def check_merge_conflicts(torrents):
    """Finds paths of different torrents that can't be in one tree (workflow.merge_conflicts)."""
    all_paths = [path for info in torrents.values() for path in info["files"]]
    return merge_conflicts(all_paths)


def quick_check(seed_dir, torrents_dir):
    """Returns (torrents, disk files, problems). It doesn't read file contents."""
    torrents = load_torrents(torrents_dir)
    disk = disk_paths(seed_dir)
    problems = check_ownership(torrents, disk) + check_merge_conflicts(torrents)
    return torrents, disk, problems


def check_qbittorrent(client, torrents, expected_save_path):
    """Returns a problem for each torrent that qBittorrent doesn't seed cleanly from the right path."""
    from qbittorrent import QbittorrentError

    problems = []
    for torrent_id, info in sorted(torrents.items()):
        qbittorrent_id = info["v1_hash"]  # the ID of a v1 torrent
        try:
            qinfo = client.info(qbittorrent_id)
        except QbittorrentError as e:
            problems.append(f"{torrent_id}: can't read from qBittorrent: {e}")
            continue
        if qinfo is None:
            problems.append(f"{torrent_id}: not in qBittorrent")
            continue
        if qinfo["progress"] != 1.0 or qinfo["downloaded"] != 0:
            problems.append(
                f"{torrent_id}: progress {qinfo['progress'] * 100:.2f}%, {qinfo['downloaded']} bytes downloaded"
            )
        if qinfo["state"] not in SEEDING_STATES:
            problems.append(f"{torrent_id}: state {qinfo['state']!r}, not a seeding state")
        if qinfo["save_path"] != expected_save_path:
            problems.append(f"{torrent_id}: save path {qinfo['save_path']!r}, expected {expected_save_path!r}")
    return problems


def check_sha256(torrents, seed_dir):
    """Runs sha256sum on every file of every torrent. Fails on a mismatch."""
    for torrent_id in sorted(torrents):
        sha256_path = os.path.join(seed_dir, f"{torrent_id}.sha256")
        verify_sha256sums(sha256_path, seed_dir)

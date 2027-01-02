"""
Moves the staged files of a torrent into SEED_DIR with hard links (NOTES.md "Merged seed directory").

build_plan makes the plan, and the other functions carry it out. You can repeat each of them on a plan that is partly
done. Save the plan first, because it can't be built again after files have left the staging folder.
"""

import os


class MergeError(Exception):
    pass


def build_plan(staging_dir, seed_dir, entries):
    """
    entries has (path, size, modification time) for every file in the torrent. Returns one dict per file, with the
    device and inode of the staged file. Raises MergeError if a staged file is missing or different.
    """
    plan = []
    for rel_path, size, mtime in entries:
        staging_path = os.path.join(staging_dir, *rel_path.split("/"))
        try:
            stat = os.stat(staging_path)
        except FileNotFoundError:
            raise MergeError(f"Missing staging file: {staging_path}")
        if stat.st_size != size:
            raise MergeError(f"{staging_path}: {stat.st_size} bytes, the torrent expects {size}")
        if int(stat.st_mtime) != mtime:
            raise MergeError(f"{staging_path}: modified {int(stat.st_mtime)}, the torrent expects {mtime}")
        plan.append(
            {
                "path": rel_path,
                "size": size,
                "mtime": mtime,
                "staging": staging_path,
                "target": os.path.join(seed_dir, *rel_path.split("/")),
                "dev": stat.st_dev,
                "ino": stat.st_ino,
            }
        )
    return plan


def link_all(plan):
    """Links each staged file to its target. An existing target must be the same file, from an earlier run."""
    for entry in plan:
        target = entry["target"]
        os.makedirs(os.path.dirname(target), exist_ok=True)
        try:
            os.link(entry["staging"], target)
        except FileExistsError:
            stat = os.stat(target)
            if (stat.st_dev, stat.st_ino) != (entry["dev"], entry["ino"]):
                raise MergeError(f"{target} already exists and isn't the staged file {entry['staging']}: a collision")


def verify_all(plan):
    """Returns a problem for each target that isn't the staged file, or has the wrong size or time."""
    problems = []
    for entry in plan:
        target = entry["target"]
        try:
            stat = os.stat(target)
        except FileNotFoundError:
            problems.append(f"{target}: missing after linking")
            continue
        if (stat.st_dev, stat.st_ino) != (entry["dev"], entry["ino"]):
            problems.append(f"{target}: not the staged file (different inode)")
        elif stat.st_size != entry["size"]:
            problems.append(f"{target}: {stat.st_size} bytes, expected {entry['size']}")
        elif int(stat.st_mtime) != entry["mtime"]:
            problems.append(f"{target}: modified {int(stat.st_mtime)}, expected {entry['mtime']}")
    return problems


def unlink_staging(plan):
    """
    Removes the staged files. It first checks that the target is the same file with a second link, so the last copy is
    never removed. Returns the removed paths.
    """
    removed = []
    for entry in plan:
        staging = entry["staging"]
        if not os.path.exists(staging):
            continue
        stat = os.stat(staging)
        try:
            target_stat = os.stat(entry["target"])
        except FileNotFoundError:
            raise MergeError(f"{entry['target']}: missing, won't unlink {staging}")
        if (target_stat.st_dev, target_stat.st_ino) != (stat.st_dev, stat.st_ino):
            raise MergeError(f"{entry['target']}: not the same file as {staging}, won't unlink")
        if stat.st_nlink < 2:
            raise MergeError(f"{staging}: only {stat.st_nlink} link(s), won't unlink the only copy")
        os.unlink(staging)
        removed.append(staging)
    return removed


def remove_empty_staging_dirs(staging_dir):
    """Removes the empty folders, deepest first. A folder that still has files stays."""
    for dirpath, _dirnames, _filenames in os.walk(staging_dir, topdown=False):
        if not os.listdir(dirpath):
            os.rmdir(dirpath)

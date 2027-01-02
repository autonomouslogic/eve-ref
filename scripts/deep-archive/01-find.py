#!/usr/bin/env python3
"""
Step 01 of the torrent workflow: selects the files for the next torrent.

Lists the whole bucket and selects the oldest files that no torrent holds yet, up to the size limits in lib/workflow.py.
A file's date comes from its modification time and its name (lib/dating.py). It only reads the bucket.

Writes to SCRATCH_DIR/find/:
    files.jsonl        the selection, with size, modification time and date
    files.txt          the paths only
    indexes.jsonl      the index.json files for 03-load to snapshot
    listing.jsonl.gz   the full bucket listing
    report.txt         the report to review
    summary.json       the same as JSON
    find.log           samples of files that need a look

Aborts without writing if there isn't enough data, or if a selected path collides with an archived one (NOTES.md "No
path in two torrents").
"""
import argparse
import datetime
import glob
import gzip
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
import seed_dir  # noqa: E402
from dating import file_date, file_name  # noqa: E402
from torrent_size import TorrentSize  # noqa: E402
from workflow import (  # noqa: E402
    DATA_BASE_URL,
    DEEP_ARCHIVE_DIR,
    MAX_BYTES,
    MAX_TORRENT_BYTES,
    MIN_AGE_DAYS,
    MIN_BYTES,
    PIECE_SIZE,
    YEAR_DIR_RE,
    TORRENT_EXCLUDE,
    TORRENT_ID_PREFIX,
    TORRENT_ID_RE,
    TORRENT_INCLUDE,
    TORRENTS_DIR_NAME,
    Workflow,
    classify_path,
    data_remote,
    error,
    fail,
    file_list_problems,
    fmt_bytes,
    fmt_count,
    fmt_duration,
    fmt_size,
    iso,
    join,
    lsjson,
    merge_conflicts,
    ok,
    rclone,
    section,
    torrent_excluded,
)

STEP = "find"

INDEX_JSON = "index.json"
IGNORED_NAMES = {"index.html"}
LATEST_RE = re.compile(r"-latest\.")

# The default limits of libtorrent. Those of qBittorrent are higher.
LIMITS = [
    ("libtorrent .torrent size (max_buffer_size)", "bytes", 10_000_000),
    ("libtorrent decode tokens (max_decode_tokens)", "tokens", 3_000_000),
    ("libtorrent magnet metadata (max_metadata_size)", "bytes", 3 * 1024 * 10240),
]

LOG_SAMPLE = 20

LIMIT_NAMES = {
    "torrent": "over the .torrent size limit: left out",
    "bytes": "reached the data size limit: last date taken",
}

class Obj:
    """One file in the bucket. The selection uses date. dated_by tells where the date came from."""

    __slots__ = ("path", "size", "mtime", "date", "dated_by")

    def __init__(self, path, size, mtime):
        self.path = path
        self.size = size
        self.mtime = mtime
        self.date, self.dated_by = file_date(path, self.modified)

    @property
    def modified(self):
        return datetime.datetime.fromtimestamp(self.mtime, datetime.timezone.utc).date()


def main():
    args = parse_args()
    started = time.monotonic()
    workflow = Workflow()
    workflow.begin(STEP)
    excludes = TORRENT_EXCLUDE
    includes = TORRENT_INCLUDE
    remote = data_remote()
    today = datetime.datetime.now(datetime.timezone.utc).date()
    newest_allowed = today - datetime.timedelta(days=MIN_AGE_DAYS)

    section("Settings")
    print(f"Source: {remote}")
    print(f"Seed dir: {workflow.seed_dir}")
    print(f"Excluded: {', '.join(excludes) or '(none)'}")
    print(f"Except:   {', '.join(includes) or '(none)'}")
    print(
        f"Limits: .torrent {fmt_size(MAX_TORRENT_BYTES)}, data {fmt_bytes(MIN_BYTES)} to {fmt_bytes(MAX_BYTES)}, "
        f"nothing dated after {newest_allowed}"
    )

    section("Listing")
    listing = list_remote(remote, args.progress_seconds)
    if not any(o.path == INDEX_JSON for o in listing):
        fail(f"No {INDEX_JSON} at the root of {remote}")

    section("Published file lists")
    taken = load_published_lists(remote, listing)

    section("Local torrents")
    for path, torrent_id in load_local_torrents(os.path.join(workflow.seed_dir, TORRENTS_DIR_NAME)).items():
        taken.setdefault(path, torrent_id)

    section("Selection")
    scan = classify_all(listing, excludes, taken, includes)
    if scan.already_archived:
        print(
            f"Skipped {fmt_count(len(scan.already_archived))} paths an earlier torrent already holds, still on the "
            "site (archiving doesn't delete), e.g."
        )
        for path in scan.already_archived[:LOG_SAMPLE]:
            print(f"  {path}")
    cut = choose_cutoff(scan.candidates, newest_allowed)
    if cut.cutoff is None:
        fail(render_no_cutoff(cut, scan))
    selected = [o for o in scan.candidates if o.date <= cut.cutoff]
    selected_bytes = sum(o.size for o in selected)
    if not min_bytes_reached(selected_bytes, cut.reason):
        fail(
            f"Only {fmt_bytes(selected_bytes)} ({fmt_count(len(selected))} files, up to {cut.cutoff}) to archive, "
            f"less than MIN_BYTES ({fmt_bytes(MIN_BYTES)}): not enough data for a torrent yet"
        )

    section("Merge check")
    existing = existing_seed_paths(workflow.seed_dir)
    selected_paths = [o.path for o in selected]
    already_on_disk = sorted(set(selected_paths) & set(existing))
    if already_on_disk:
        error(f"{fmt_count(len(already_on_disk))} selected paths already exist under SEED_DIR, e.g.")
        for path in already_on_disk[:LOG_SAMPLE]:
            error(f"  {path}")
        fail(
            f"{fmt_count(len(already_on_disk))} selected paths already exist under SEED_DIR, outside any torrent's "
            "staging folder: resolve by hand before running find again"
        )
    conflicts = merge_conflicts(selected_paths, list(taken) + existing)
    if conflicts:
        error(f"{fmt_count(len(conflicts))} path conflicts with the merged SEED_DIR tree, e.g.")
        for problem in conflicts[:LOG_SAMPLE]:
            error(f"  {problem}")
        fail(
            f"{fmt_count(len(conflicts))} selected paths would collide with already-archived paths once merged into "
            "one folder tree (NOTES.md \"No path in two torrents\"): resolve by hand before running find again"
        )
    print(f"{fmt_count(len(selected))} selected paths: no collisions with {fmt_count(len(existing))} already in "
          f"SEED_DIR or {fmt_count(len(taken))} already published")

    preflight = workflow.read_done("preflight")["summary"]
    torrent_id = preflight.get("next_torrent_id")
    if not torrent_id:
        fail("00-preflight.done has no next_torrent_id: rerun preflight")
    print(f"Cutoff: {cut.cutoff}")
    print(f"Torrent ID: {torrent_id}")
    content_dir = workflow.content_dir(torrent_id)
    if os.path.exists(content_dir):
        fail(f"{content_dir} already exists: a torrent with this ID was started before")

    indexes = folder_indexes(selected, scan.indexes)
    summary = build_summary(
        listing, scan, cut, selected, indexes, torrent_id, remote, excludes, includes, taken, newest_allowed
    )
    print(f"Estimated .torrent: {fmt_size(summary['torrent_estimate']['bytes'])}, max {fmt_size(MAX_TORRENT_BYTES)}")
    report = render_report(summary)
    section("Report")
    print(report, end="")

    section("Writing results")
    find_dir = os.path.join(workflow.scratch_dir, "find")
    tmp_dir = find_dir + ".tmp"
    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir)
    os.makedirs(tmp_dir)
    write_file_list(os.path.join(tmp_dir, "files.jsonl"), selected, DATA_BASE_URL)
    write_plain_file_list(os.path.join(tmp_dir, "files.txt"), selected)
    write_file_list(os.path.join(tmp_dir, "indexes.jsonl"), indexes, DATA_BASE_URL)
    write_listing(os.path.join(tmp_dir, "listing.jsonl.gz"), listing)
    write_text(os.path.join(tmp_dir, "summary.json"), json.dumps(summary, indent=2, sort_keys=True) + "\n")
    write_text(os.path.join(tmp_dir, "report.txt"), report)
    write_text(os.path.join(tmp_dir, "find.log"), render_log(scan, selected))
    if os.path.exists(find_dir):
        print(f"Replacing incomplete output in {find_dir}")
        shutil.rmtree(find_dir)
    os.rename(tmp_dir, find_dir)
    print(f"{fmt_count(len(selected))} files in {os.path.join(find_dir, 'files.jsonl')}")
    print(f"Review the selected paths: {os.path.join(find_dir, 'files.txt')}")
    print(f"Listing, report, summary and details in {find_dir}")
    print(f"Staging folder, for load: {content_dir}")

    workflow.complete(
        STEP,
        torrent_id,
        {
            "cutoff": summary["cutoff"],
            "files": summary["selected"]["files"],
            "bytes": summary["selected"]["bytes"],
            "torrent_bytes": summary["torrent_estimate"]["bytes"],
            "flags": summary["flags"],
        },
    )
    print(f"Done in {fmt_duration(time.monotonic() - started)}")
    ok(f"Find OK for {torrent_id}")


def parse_args():
    parser = argparse.ArgumentParser(description="Select the files for the next EVE Ref Deep Archive torrent.")
    parser.add_argument(
        "--progress-seconds", type=float, default=10, help="log listing progress this often (0 to turn it off)"
    )
    return parser.parse_args()


def list_remote(data_remote, progress_seconds):
    print(f"Listing {data_remote}")
    started = time.monotonic()
    last_progress = started
    listing = []
    total = 0
    for path, size, mtime in lsjson(data_remote, recursive=True):
        listing.append(Obj(path, size, mtime))
        total += size
        now = time.monotonic()
        if progress_seconds and now - last_progress >= progress_seconds:
            last_progress = now
            print(f"{fmt_count(len(listing))} files ({fmt_bytes(total)}) so far, at {path}")
    print(
        f"Listed {fmt_count(len(listing))} files ({fmt_bytes(total)}) in {fmt_duration(time.monotonic() - started)}"
    )
    return listing


def existing_seed_paths(seed_dir):
    """The data paths already in SEED_DIR, without dot-folders and the root files of torrents."""
    from workflow import STAGING_DIR_NAME, TORRENTS_DIR_NAME

    skip_top = {STAGING_DIR_NAME, TORRENTS_DIR_NAME}
    paths = []
    for dirpath, dirnames, filenames in os.walk(seed_dir, followlinks=False):
        rel_dir = os.path.relpath(dirpath, seed_dir)
        parts = [] if rel_dir == "." else rel_dir.split(os.sep)
        if parts and (parts[0] in skip_top or parts[0].startswith(".")):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if name.startswith(TORRENT_ID_PREFIX):
                continue
            rel = f"{rel_dir}/{name}" if rel_dir != "." else name
            paths.append(rel.replace(os.sep, "/"))
    return paths


def load_local_torrents(torrents_dir):
    """
    Returns {path: torrent ID} for the torrents in SEED_DIR/.torrents/, which may not be published yet. 00-preflight has
    already checked their signatures.
    """
    local = {}
    torrents = sorted(glob.glob(os.path.join(torrents_dir, "*.torrent")))
    for torrent_path in torrents:
        torrent_id, files = seed_dir.read_torrent_entries(torrent_path)
        for path in files:
            local[path] = torrent_id
    print(f"Loaded {fmt_count(len(local))} paths from {len(torrents)} local torrents in {torrents_dir}")
    return local


def load_published_lists(data_remote, listing):
    """
    Returns {path: torrent ID} from the published <ID>.txt file lists. Fails if a list has the wrong format, because its
    paths would then be archived again.
    """
    published = {}
    lists = {}  # path -> torrent ID
    for o in listing:
        folder, _, name = o.path.rpartition("/")
        if folder != DEEP_ARCHIVE_DIR:
            continue
        if name.endswith(".txt"):
            torrent_id = name[: -len(".txt")]
            if is_torrent_id(torrent_id):
                lists[o.path] = torrent_id
            else:
                print(f"Not a file list (no torrent ID in the name), ignored: {o.path}")
    if not lists:
        print(f"No published file lists in {DEEP_ARCHIVE_DIR}/")
        return published
    print(f"Loading {len(lists)} published file lists from {DEEP_ARCHIVE_DIR}/")
    bad = 0
    for path, torrent_id in sorted(lists.items()):
        text = rclone("cat", join(data_remote, path))
        problems = file_list_problems(text)
        if problems:
            bad += 1
            error(f"{path}: {len(problems)} problems, e.g.")
            for problem in problems[:LOG_SAMPLE]:
                error(f"  {problem}")
            continue
        for line in text.splitlines():
            published[line] = torrent_id  # sorted by ID, so the newest torrent wins
    if bad:
        fail(f"{bad} published file lists aren't in the file list format: full site paths, sorted, one per line")
    print(f"Loaded {fmt_count(len(published))} paths from {len(lists)} published file lists")
    return published


class Scan:
    def __init__(self):
        self.candidates = []  # [Obj], sorted by date, mtime and path
        self.indexes = {}  # folder -> its index.json Obj
        self.already_archived = []  # "path (<ID>)"
        self.ignored = defaultdict(lambda: [0, 0])  # reason -> [files, bytes]
        self.root_files = []
        self.empty = []
        self.history = None  # HistoryFolders


def classify_all(listing, excludes, taken, includes):
    scan = Scan()
    for o in listing:
        reason = skip_reason(o.path, excludes, includes)
        if reason is not None:
            kind, label = reason
            if kind == "excluded":
                pass  # TORRENT_EXCLUDE: not reported
            elif kind == "root":
                scan.root_files.append(o.path)
            else:
                add(scan.ignored[label], o.size)
            continue
        if file_name(o.path) == INDEX_JSON:
            # Never selected. 03-load snapshots those of the selected folders (NOTES.md "Index snapshot").
            scan.indexes[folder_of(o.path)] = o
            continue
        archived_in = taken.get(o.path)
        if archived_in is not None:
            scan.already_archived.append(f"{o.path} ({archived_in})")
            continue
        if o.size == 0:
            scan.empty.append(o.path)
        scan.candidates.append(o)
    scan.candidates.sort(key=lambda o: (o.date, o.mtime, o.path))
    scan.history = history_folders(listing, excludes, includes)
    print(f"{fmt_count(len(scan.candidates))} candidates, {fmt_count(len(scan.indexes))} index.json files")
    return scan


class HistoryFolders:
    def __init__(self):
        # Daily files are archived, but there are rollups too. The dataset probably shouldn't be in TORRENT_INCLUDE.
        self.included_with_rollups = []
        # Nothing is archived until the first rollup. This is normal for a new dataset.
        self.excluded_without_rollups = []


def history_folders(listing, excludes, includes):
    """
    Compares the exclude rules with the files in each <dataset>/history folder, to find datasets that are in the wrong
    list (NOTES.md "Never archived").
    """
    rollups = defaultdict(int)  # history folder -> rollup files
    year_files = {}  # history folder -> whether any of its year folders' files is archived
    for o in listing:
        parts = o.path.split("/")
        if len(parts) < 3 or parts[1] != "history":
            continue
        folder = "/".join(parts[:2])
        name = parts[-1]
        if len(parts) == 3:
            if name != INDEX_JSON and name not in IGNORED_NAMES and not name.startswith("."):
                rollups[folder] += 1
        elif YEAR_DIR_RE.match(parts[2]):
            archived = torrent_excluded(o.path, excludes, includes) is None
            year_files[folder] = year_files.get(folder, False) or archived
    history = HistoryFolders()
    for folder, archived in sorted(year_files.items()):
        if archived and rollups[folder]:
            history.included_with_rollups.append(folder)
        elif not archived and not rollups[folder]:
            history.excluded_without_rollups.append(folder)
    return history


def is_torrent_id(name):
    return bool(TORRENT_ID_RE.match(name))


def folder_of(path):
    return path.rsplit("/", 1)[0] if "/" in path else ""


def folder_indexes(files, indexes):
    """The index.json of every folder that holds one of the files, where there is one."""
    folders = {folder_of(o.path) for o in files}
    return [indexes[f] for f in sorted(folders) if f in indexes]


def skip_reason(path, excludes, includes):
    """Returns (kind, label) if the path is never archived, or None."""
    parts = path.split("/")
    name = parts[-1]
    if name in IGNORED_NAMES:
        return ("ignored", "index.html files")
    if LATEST_RE.search(name):
        return ("ignored", "latest files")
    if any(p.startswith(".") for p in parts):
        return ("ignored", "hidden files")
    exclude = torrent_excluded(path, excludes, includes)
    if exclude is not None:
        return ("excluded", exclude)
    if len(parts) == 1:
        return ("root", None)
    return None


class Cutoff:
    def __init__(self):
        self.cutoff = None  # last date included
        self.reason = None  # "torrent", "bytes" or "age"
        # The date that reached a limit. It's left out for "torrent" and included for "bytes".
        self.over_date = None
        self.over_files = None  # total up to and including over_date
        self.over_bytes = None
        self.over_torrent_bytes = None
        self.over_day = None  # (files, bytes) on over_date alone
        self.too_new = [0, 0]  # candidates dated after newest_allowed


def choose_cutoff(candidates, newest_allowed):
    """
    Chooses the last date to include. It adds dates from the oldest and never splits one.
    - MAX_TORRENT_BYTES is a hard limit. The date that goes over it is left out.
    - MAX_BYTES is a soft limit. The date that reaches it is included.
    - If no limit is reached, the cutoff is newest_allowed. There is no cutoff if the oldest date alone is over the hard
      limit.
    """
    cut = Cutoff()
    days = defaultdict(list)  # date -> [Obj]
    for o in candidates:  # sorted by date, so dates come in order
        date = o.date
        if date > newest_allowed:
            add(cut.too_new, o.size)
            continue
        days[date].append(o)
    files = 0
    size = 0
    torrent = TorrentSize(PIECE_SIZE)
    if days:
        print("Dates considered (files and bytes that date, then the totals up to it and the .torrent estimate):")
    for date in sorted(days):
        day_files = len(days[date])
        day_bytes = sum(o.size for o in days[date])
        for o in days[date]:
            torrent.add(o.path, o.size)
        files += day_files
        size += day_bytes
        reason = "torrent" if torrent.bytes > MAX_TORRENT_BYTES else "bytes" if size >= MAX_BYTES else None
        print(
            f"  {date}  {fmt_count(day_files):>9} {fmt_bytes(day_bytes):>10}"
            f"  total {fmt_count(files):>9} {fmt_bytes(size):>10}  .torrent {fmt_bytes(torrent.bytes):>9}"
            f"{'  ' + LIMIT_NAMES[reason] if reason else ''}"
        )
        if reason:
            cut.reason = reason
            cut.over_date = date
            cut.over_files = files
            cut.over_bytes = size
            cut.over_torrent_bytes = torrent.bytes
            cut.over_day = (day_files, day_bytes)
            if reason == "bytes":
                cut.cutoff = date
            elif files != day_files:
                cut.cutoff = date - datetime.timedelta(days=1)
            return cut
    if days:
        cut.reason = "age"
        cut.cutoff = newest_allowed
    return cut


def min_bytes_reached(selected_bytes, cutoff_reason):
    """
    Whether the selection is large enough. A selection that stopped at the .torrent size limit always is, because many
    small files reach that limit first.
    """
    return cutoff_reason == "torrent" or selected_bytes >= MIN_BYTES


def add(counter, size):
    counter[0] += 1
    counter[1] += size


def dataset_of(path):
    year, dataset = classify_path(path)
    if year is None:
        return f"{dataset} (no year folder)"
    return dataset or "(root)"


def path_year(path):
    year, _ = classify_path(path)
    return str(year) if year is not None else "(none)"


def unindexed_folders(selected, scan):
    """Folders with selected files but no index.json in the bucket."""
    folders = {folder_of(o.path) for o in selected}
    return sorted(f for f in folders if f not in scan.indexes)


def build_summary(
    listing, scan, cut, selected, indexes, torrent_id, data_remote, excludes, includes, taken, newest_allowed
):
    now = datetime.datetime.now(datetime.timezone.utc)
    datasets = defaultdict(lambda: [0, 0])
    years = defaultdict(lambda: [0, 0])
    months = defaultdict(lambda: [0, 0])
    dated_by = defaultdict(lambda: [0, 0])
    for o in selected:
        add(datasets[dataset_of(o.path)], o.size)
        add(years[path_year(o.path)], o.size)
        add(months[o.date.strftime("%Y-%m")], o.size)
        add(dated_by[o.dated_by], o.size)
    total = sum(o.size for o in selected)
    estimate = estimate_torrent(selected)
    missing_index = unindexed_folders(selected, scan)
    scan.missing_index = missing_index

    flags = []
    if cut.reason == "age":
        flags.append(
            f"limits not reached: everything dated up to {newest_allowed} fits. The torrent is smaller than it "
            "could be; consider waiting"
        )
    if cut.reason == "torrent" and total < MIN_BYTES:
        flags.append(
            f"the .torrent size limit was reached with only {fmt_bytes(total)}, less than MIN_BYTES "
            f"({fmt_bytes(MIN_BYTES)}): a smaller torrent than usual, not a sign of a problem (min_bytes_reached)"
        )
    if scan.empty:
        flags.append(f"empty files: {len(scan.empty)}")
    if scan.history.included_with_rollups:
        flags.append(
            "history folders with their daily files archived, but yearly rollups next to them (in TORRENT_INCLUDE "
            f"by mistake?): {', '.join(scan.history.included_with_rollups)}"
        )
    if missing_index:
        flags.append(f"folders with selected files but no index.json: {len(missing_index)} (see find.log)")
    for limit_name, unit, limit in LIMITS:
        value = estimate[unit]
        if value > limit:
            flags.append(f"torrent estimate over {limit_name}: {fmt_count(value)} > {fmt_count(limit)} {unit}")

    return {
        "torrent_id": torrent_id,
        "cutoff": cut.cutoff.isoformat(),
        "cutoff_reason": cut.reason,
        "next_date": cut.over_date.isoformat() if cut.over_date else None,
        "next_date_files": cut.over_day[0] if cut.over_day else None,
        "next_date_bytes": cut.over_day[1] if cut.over_day else None,
        "next_date_torrent_bytes": cut.over_torrent_bytes,
        "limits": {
            "max_bytes": MAX_BYTES,
            "min_bytes": MIN_BYTES,
            "max_torrent_bytes": MAX_TORRENT_BYTES,
            "piece_size": PIECE_SIZE,
            "min_age_days": MIN_AGE_DAYS,
            "newest_allowed": newest_allowed.isoformat(),
        },
        "source": data_remote,
        "run_at": iso(now.timestamp()),
        "exclude": excludes,
        "include": includes,
        "published": sorted(set(taken.values())),
        "listed": {"files": len(listing), "bytes": sum(o.size for o in listing)},
        "candidates": {"files": len(scan.candidates), "bytes": sum(o.size for o in scan.candidates)},
        "too_new": {"files": cut.too_new[0], "bytes": cut.too_new[1]},
        "selected": {
            "files": len(selected),
            "bytes": total,
            "oldest_date": selected[0].date.isoformat() if selected else None,
            "newest_date": selected[-1].date.isoformat() if selected else None,
            "oldest_last_modified": iso(min(o.mtime for o in selected)) if selected else None,
            "newest_last_modified": iso(max(o.mtime for o in selected)) if selected else None,
        },
        "index_snapshot": {"files": len(indexes), "bytes": sum(o.size for o in indexes)},
        "dated_by": {k: {"files": v[0], "bytes": v[1]} for k, v in sorted(dated_by.items())},
        "torrent_estimate": estimate,
        "datasets": {k: {"files": v[0], "bytes": v[1]} for k, v in sorted(datasets.items())},
        "path_years": {k: {"files": v[0], "bytes": v[1]} for k, v in sorted(years.items())},
        "date_months": {k: {"files": v[0], "bytes": v[1]} for k, v in sorted(months.items())},
        "flags": flags,
        "history": {
            "included_with_rollups": scan.history.included_with_rollups,
            "excluded_without_rollups": scan.history.excluded_without_rollups,
        },
        "skipped": {
            "root_files": len(scan.root_files),
            "ignored": {k: {"files": v[0], "bytes": v[1]} for k, v in sorted(scan.ignored.items())},
        },
    }


def estimate_torrent(files):
    torrent = TorrentSize(PIECE_SIZE)
    for o in files:
        torrent.add(o.path, o.size)
    return {"piece_size": PIECE_SIZE, "pieces": torrent.pieces, "bytes": torrent.bytes, "tokens": torrent.tokens}


def write_file_list(path, selected, base_url):
    with open(path, "w", encoding="utf-8") as f:
        for o in sorted(selected, key=lambda o: o.path):
            record = {
                "path": o.path,
                "size": o.size,
                "last_modified": iso(o.mtime),
                "date": o.date.isoformat(),
                "dated_by": o.dated_by,
                "url": base_url + urllib.parse.quote(o.path),
            }
            f.write(json.dumps(record) + "\n")


def write_plain_file_list(path, selected):
    """Writes the paths in the format of the published <ID>.txt."""
    with open(path, "w", encoding="utf-8") as f:
        for path_ in sorted(o.path for o in selected):
            f.write(path_ + "\n")


def write_listing(path, listing):
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for o in listing:
            f.write(json.dumps({"path": o.path, "size": o.size, "last_modified": iso(o.mtime)}) + "\n")


def render_report(summary):
    selected = summary["selected"]
    est = summary["torrent_estimate"]
    limits = summary["limits"]
    lines = []
    lines.append(f"EVE Ref Deep Archive find, cutoff {summary['cutoff']}")
    lines.append(f"Torrent ID: {summary['torrent_id']}")
    lines.append(f"Source:     {summary['source']}")
    lines.append(f"Exclude:    {', '.join(summary['exclude']) or '(none)'}")
    lines.append(f"Except:     {', '.join(summary['include']) or '(none)'}")
    lines.append(
        f"Limits:     .torrent {fmt_size(limits['max_torrent_bytes'])}, data {fmt_bytes(limits['max_bytes'])}, "
        f"dated on or before {limits['newest_allowed']}"
    )
    listed = summary["listed"]
    candidates = summary["candidates"]
    too_new = summary["too_new"]
    lines.append(f"Listed:     {fmt_count(listed['files'])} files, {fmt_bytes(listed['bytes'])}")
    lines.append(
        f"Candidates: {fmt_count(candidates['files'])} files, {fmt_bytes(candidates['bytes'])} "
        f"({fmt_count(too_new['files'])} files, {fmt_bytes(too_new['bytes'])} too new)"
    )
    lines.append("")
    lines.append(f"Selected:   {fmt_count(selected['files'])} files, {fmt_bytes(selected['bytes'])}")
    index_snapshot = summary["index_snapshot"]
    lines.append(
        f"Index snapshot: {fmt_count(index_snapshot['files'])} index.json, {fmt_bytes(index_snapshot['bytes'])} "
        "(not in the torrent: <ID>-index.tar.xz, NOTES.md \"Index snapshot\")"
    )
    if selected["oldest_date"]:
        lines.append(f"Dated:      {selected['oldest_date']} to {selected['newest_date']}")
        lines.append(f"Modified:   {selected['oldest_last_modified']} to {selected['newest_last_modified']}")
    lines.append(f"Cutoff:     {summary['cutoff']}, {render_cutoff_reason(summary)}")
    lines.append(
        f"Estimate:   .torrent {fmt_size(est['bytes'])}, {fmt_count(est['tokens'])} tokens, "
        f"{fmt_count(est['pieces'])} pieces of {fmt_bytes(est['piece_size'])}"
    )
    lines.append("")
    lines.append("Dated by (the earliest of the three):")
    lines.extend(render_rows([(name, s["files"], s["bytes"]) for name, s in summary["dated_by"].items()]))
    lines.append("")
    lines.append("Date (month):")
    lines.extend(render_rows([(name, s["files"], s["bytes"]) for name, s in summary["date_months"].items()]))
    lines.append("")
    lines.append("Year folder in the path:")
    lines.extend(render_rows([(name, s["files"], s["bytes"]) for name, s in summary["path_years"].items()]))
    lines.append("")
    lines.append("Datasets:")
    lines.extend(render_rows([(name, s["files"], s["bytes"]) for name, s in summary["datasets"].items()]))
    lines.append("")
    if summary["flags"]:
        lines.extend(f"FLAG: {flag}" for flag in summary["flags"])
        lines.append("")
    not_rolled_up = summary["history"]["excluded_without_rollups"]
    if not_rolled_up:
        lines.append(
            "History folders with their daily files excluded and no rollups yet (nothing archived until rolled up):"
        )
        lines.extend(f"  {folder}" for folder in not_rolled_up)
        lines.append("")

    skipped = summary["skipped"]
    rows = []
    if skipped["root_files"]:
        rows.append(("root-level files", skipped["root_files"], None))
    rows += [(name, s["files"], s["bytes"]) for name, s in skipped["ignored"].items()]
    if rows:
        lines.append("Skipped:")
        lines.extend(render_rows(rows))
        lines.append("")
    return "\n".join(lines) + "\n"


def render_cutoff_reason(summary):
    if summary["cutoff_reason"] == "age":
        return "the newest allowed date (limits not reached)"
    day = (
        f"({fmt_count(summary['next_date_files'])} files, {fmt_bytes(summary['next_date_bytes'])} that day, "
        f".torrent {fmt_bytes(summary['next_date_torrent_bytes'])} with it)"
    )
    if summary["cutoff_reason"] == "bytes":
        return f"the date that reached the data size limit (soft: the torrent may go over it) {day}"
    return f"the day before {summary['next_date']}, which goes over the .torrent size limit (hard) {day}"


def render_no_cutoff(cut, scan):
    if cut.over_date is None:
        return (
            f"No candidates dated on or before the newest allowed date. "
            f"{fmt_count(len(scan.candidates))} candidates, all newer."
        )
    files, size = cut.over_day
    return (
        f"The oldest date, {cut.over_date}, alone has {fmt_count(files)} files ({fmt_bytes(size)}, .torrent "
        f"{fmt_size(cut.over_torrent_bytes)}), over the limit of a {fmt_size(MAX_TORRENT_BYTES)} .torrent. A single "
        "date can't be split: this needs resolving by hand."
    )


def render_rows(rows):
    width = max((len(label) for label, _, _ in rows), default=0) + 2
    return [
        f"  {label:<{width}}{fmt_count(files):>12}{'' if size is None else fmt_bytes(size):>12}".rstrip()
        for label, files, size in rows
    ]


def render_log(scan, selected):
    lines = []
    no_year = [o.path for o in selected if path_year(o.path) == "(none)"]
    by_name_date = [f"{o.path} ({o.date}, modified {o.modified})" for o in selected if o.dated_by == "name date"]
    by_name_year = [f"{o.path} ({o.date}, modified {o.modified})" for o in selected if o.dated_by == "name year"]
    sections = [
        ("selected files dated by a year in the name (check it isn't an ID)", by_name_year),
        ("selected files dated by a date in the name, earlier than modified", by_name_date),
        ("selected files with no year folder in the path", no_year),
        ("folders with selected files but no index.json to snapshot", scan.missing_index),
        ("empty files", scan.empty),
        ("root-level files, never selected", scan.root_files),
    ]
    for title, paths in sections:
        if paths:
            lines.append(f"{title}: {len(paths)}, e.g.")
            lines.extend(f"  {p}" for p in paths[:LOG_SAMPLE])
    return "\n".join(lines) + "\n"


def write_text(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


if __name__ == "__main__":
    main()

"""
The purge: the rules for what may be deleted from the site, and code that the purge steps share.

A file may be deleted only if all of these are true (blockers):
- It's a data file in exactly one signed torrent in SEED_DIR/.torrents/.
- The site has it with the size and modification time from the torrent. A newer upload stays.
- It isn't in NEVER_PURGE.
- Its date (lib/dating.py) is before the previous year.
- SEED_DIR has a copy with the same size and modification time.

Each step applies these rules to fresh data and doesn't trust the list from an earlier step.
"""

import contextlib
import datetime
import gzip
import json
import os
import stat
import subprocess
import tempfile
from collections import namedtuple

import seed_dir
from dating import file_date
from qbittorrent import Client, QbittorrentError
from workflow import (
    DEEP_ARCHIVE_DIR,
    TORRENTS_DIR_NAME,
    YEAR_DIR_RE,
    error,
    fail,
    fmt_bytes,
    fmt_count,
    iso,
    is_inside,
    join,
    load_env,
    lock,
    lsjson,
    match_paths,
    print_env_overrides,
    qbittorrent_save_path,
    qbittorrent_settings,
    rclone,
    rclone_run,
    required_dir,
    root_file_names,
    section,
    site_path_problem,
    start_log,
    warning,
)

LOG_SAMPLE = 20

PURGE_STEPS = ["preflight", "find", "review", "delete"]
PURGE_MANUAL_STEPS = {"review"}

# These always stay (patterns for workflow.match_paths). The syncs don't upload ccp/csm and ccp/mer again (NOTES.md
# "Never archived"). No torrent holds the others, so they're only here to be safe.
NEVER_PURGE = ["ccp/csm", "ccp/mer", DEEP_ARCHIVE_DIR, "market-history", "killmails"]

# The reasons that a file stays.
NOT_ARCHIVED = "not in a torrent"
BAD_PATH = "not a data file path"
PROTECTED = "never purged"
GONE = "not on the site"
CHANGED = "not the archived version"
RECENT = "this or the previous year"
NO_SEED_COPY = "no matching copy in SEED_DIR"

ArchivedFile = namedtuple("ArchivedFile", "torrent_id size mtime")


def purge_step_name(step):
    """For example d01-find. The script and its completion file have this name."""
    return f"d{PURGE_STEPS.index(step):02d}-{step}"


def previous_purge_step(step):
    """The last step before this one that has a script, or None."""
    earlier = [s for s in PURGE_STEPS[: PURGE_STEPS.index(step)] if s not in PURGE_MANUAL_STEPS]
    return earlier[-1] if earlier else None


class PurgeWorkflow:
    """The directories and completion files of a purge. Works like workflow.Workflow."""

    def __init__(self):
        self.env_file = load_env()
        self.purge_dir = required_dir("PURGE_DIR")
        self.seed_dir = required_dir("SEED_DIR")
        if is_inside(self.purge_dir, self.seed_dir) or is_inside(self.seed_dir, self.purge_dir):
            fail("PURGE_DIR and SEED_DIR must be separate, neither inside the other")

    def done_path(self, step):
        return os.path.join(self.purge_dir, f"{purge_step_name(step)}.done")

    def read_done(self, step):
        """The completion record of a step, or None."""
        path = self.done_path(step)
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def begin(self, step):
        """Locks PURGE_DIR, checks that the step may run, and starts the log."""
        if step not in PURGE_STEPS or step in PURGE_MANUAL_STEPS:
            raise ValueError(f"unknown scripted purge step: {step}")
        lock(self.purge_dir)
        done = self.read_done(step)
        if done is not None:
            fail(
                f"{purge_step_name(step)} already completed at {done.get('completed_at')}, refusing to rerun. "
                f"To redo it on purpose, delete {self.done_path(step)} and every later step's by hand"
            )
        previous = previous_purge_step(step)
        if previous is not None and self.read_done(previous) is None:
            fail(f"Earlier step {purge_step_name(previous)} has not completed yet ({self.done_path(previous)} missing)")
        start_log(self.purge_dir, step, label=purge_step_name(step))
        print_env_overrides()

    def complete(self, step, summary):
        """Writes the completion file. Call it last."""
        record = {
            "step": step,
            "completed_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "summary": summary,
        }
        path = self.done_path(step)
        write_text(path, json.dumps(record, indent=2, sort_keys=True) + "\n")
        return path

    def torrents_dir(self):
        return os.path.join(self.seed_dir, TORRENTS_DIR_NAME)


def write_text(path, text):
    """Writes to a temporary file first, so that the file is never incomplete."""
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.rename(path + ".tmp", path)


def read_path_list(path):
    """Reads one path per line. Fails on a blank line or a duplicate."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    seen = set()
    for number, line in enumerate(lines, 1):
        if not line.strip():
            fail(f"{path}:{number}: blank line")
        if line in seen:
            fail(f"{path}:{number}: duplicate path {line!r}")
        seen.add(line)
    return lines


def keep_from_year(today):
    """The first year that stays on the site."""
    return today.year - 1


def modified_date(mtime):
    return datetime.datetime.fromtimestamp(mtime, datetime.timezone.utc).date()


def archived_data_files(torrents):
    """
    Returns ({path: ArchivedFile}, problems) for the data files in the torrents. torrents comes from
    seed_dir.load_torrents. A path that isn't valid, or is in two torrents, is a problem.
    """
    archived = {}
    problems = []
    for torrent_id, info in sorted(torrents.items()):
        root_names = root_file_names(torrent_id)
        for path, (size, mtime) in sorted(info["files"].items()):
            if path in root_names:
                continue
            problem = site_path_problem(path)
            if problem:
                problems.append(f"{torrent_id}: {path!r}: {problem}")
            elif path in archived:
                problems.append(f"{path}: in {archived[path].torrent_id} and in {torrent_id}")
            else:
                archived[path] = ArchivedFile(torrent_id, size, mtime)
    return archived, problems


def seed_copy_stat(seed, path):
    """Returns (size, modification time) of a regular file in SEED_DIR, or None. A symlink doesn't count."""
    try:
        st = os.lstat(os.path.join(seed, *path.split("/")))
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return st.st_size, int(st.st_mtime)


def file_dating(path, archived_file):
    """Dates the file from the modification time in the torrent, as 01-find did."""
    return file_date(path, modified_date(archived_file.mtime))


def blockers(path, archived, site, seed_stat, first_kept_year):
    """
    Returns the reason that this path must stay, in a list. An empty list means that it may be deleted.
    - archived is {path: ArchivedFile}.
    - site is {path: (size, modification time)}.
    - seed_stat is a function that returns the same for a path in SEED_DIR.
    """
    archived_file = archived.get(path)
    if archived_file is None:
        return [NOT_ARCHIVED]
    if site_path_problem(path):
        return [BAD_PATH]
    if match_paths(path, NEVER_PURGE) is not None:
        return [PROTECTED]
    current = site.get(path)
    if current is None:
        return [GONE]
    if current[0] != archived_file.size or int(current[1]) != archived_file.mtime:
        return [CHANGED]
    if file_dating(path, archived_file)[0].year >= first_kept_year:
        return [RECENT]
    if seed_stat(path) != (archived_file.size, archived_file.mtime):
        return [NO_SEED_COPY]
    return []


def delete_record(path, archived_file):
    date, dated_by = file_dating(path, archived_file)
    return {
        "path": path,
        "size": archived_file.size,
        "last_modified": iso(archived_file.mtime),
        "date": date.isoformat(),
        "dated_by": dated_by,
        "torrent_id": archived_file.torrent_id,
    }


class Plan:
    """
    The result of plan_purge. delete has a record per file. stays has {reason: [paths]}. gone has the archived paths
    that aren't on the site anymore.
    """

    def __init__(self):
        self.delete = []
        self.stays = {}
        self.gone = []


def plan_purge(archived, site, seed, first_kept_year):
    plan = Plan()
    for path in sorted(archived):
        found = blockers(path, archived, site, lambda p: seed_copy_stat(seed, p), first_kept_year)
        if not found:
            plan.delete.append(delete_record(path, archived[path]))
        elif found[0] == GONE:
            plan.gone.append(path)
        else:
            plan.stays.setdefault(found[0], []).append(path)
    return plan


def verify_list(paths, archived, site, seed, first_kept_year):
    """
    Checks the reviewed list against fresh data. Returns (records to delete, paths that are already gone). Fails if any
    other path must stay, because then the list is old or wrong.
    """
    records = []
    gone = []
    blocked = []
    for path in paths:
        found = blockers(path, archived, site, lambda p: seed_copy_stat(seed, p), first_kept_year)
        if not found:
            records.append(delete_record(path, archived[path]))
        elif found[0] == GONE:
            gone.append(path)
        else:
            blocked.append(f"{path}: {found[0]}")
    if blocked:
        error(f"{fmt_count(len(blocked))} listed paths must not be deleted, e.g.")
        for line in blocked[:LOG_SAMPLE]:
            error(f"  {line}")
        fail("The list holds paths that must stay: nothing deleted. Run d01-find again for a fresh list")
    return records, gone


def check_list_year(list_first_kept_year, today):
    """Fails if the list was made in another year, because it was reviewed under another rule."""
    if list_first_kept_year != keep_from_year(today):
        fail(
            f"d01-find kept files from {list_first_kept_year} on, but today ({today}) the rule is "
            f"{keep_from_year(today)} on. Delete d01-find's completion file and run it again"
        )


def published_problems(torrent_id, local_torrent, published_torrent, published_list, data_paths):
    """
    Compares a published torrent with the one in SEED_DIR, and the published file list with the torrent's data files.
    The published values are None if they're missing.
    """
    problems = []
    if published_torrent is None:
        problems.append(f"{torrent_id}.torrent isn't published")
    elif published_torrent != local_torrent:
        problems.append(f"{torrent_id}.torrent on the site differs from the signed one in SEED_DIR")
    if published_list is None:
        problems.append(f"{torrent_id}.txt isn't published")
    elif sorted(published_list.splitlines()) != sorted(data_paths):
        listed = set(published_list.splitlines())
        extra = len(listed - set(data_paths))
        missing = len(set(data_paths) - listed)
        problems.append(
            f"{torrent_id}.txt on the site isn't the torrent's file list ({extra} extra, {missing} missing paths)"
        )
    return problems


def check_published(remote, torrents_dir, torrents, archived, scratch_dir):
    """Reads every published torrent and file list, and returns all problems (published_problems)."""
    problems = []
    by_torrent = {}
    for path, archived_file in archived.items():
        by_torrent.setdefault(archived_file.torrent_id, []).append(path)
    on_site = {path for path, _size, _mtime in lsjson(join(remote, DEEP_ARCHIVE_DIR))}
    for torrent_id in sorted(torrents):
        with open(os.path.join(torrents_dir, f"{torrent_id}.torrent"), "rb") as f:
            local = f.read()
        published_torrent = published_list = None
        if f"{torrent_id}.torrent" in on_site:
            tmp = os.path.join(scratch_dir, f"{torrent_id}.published.torrent")
            rclone("copyto", join(remote, f"{DEEP_ARCHIVE_DIR}/{torrent_id}.torrent"), tmp)
            try:
                with open(tmp, "rb") as f:
                    published_torrent = f.read()
            finally:
                os.remove(tmp)
        if f"{torrent_id}.txt" in on_site:
            published_list = rclone("cat", join(remote, f"{DEEP_ARCHIVE_DIR}/{torrent_id}.txt"))
        problems += published_problems(
            torrent_id, local, published_torrent, published_list, by_torrent.get(torrent_id, [])
        )
    return problems


def check_qbittorrent(seed, torrents):
    """Returns the problems with the torrents in qBittorrent."""
    url, api_key = qbittorrent_settings()
    try:
        client = Client(url, api_key)
        version = client.version()
    except (QbittorrentError, ValueError) as e:
        return [f"Can't use qBittorrent's Web API at {url}: {e}"]
    save_path = qbittorrent_save_path(seed)
    problems = seed_dir.check_qbittorrent(client, torrents, save_path)
    if not problems:
        print(f"{url}: qBittorrent {version}, all {len(torrents)} torrents seeding cleanly, save path {save_path}")
    return problems


State = namedtuple("State", "torrents archived")


def load_state(workflow, remote):
    """
    Reads the torrents, SEED_DIR and the published torrents again, and fails if they don't agree. The caller lists the
    site.
    """
    section("Torrents")
    torrents_dir = workflow.torrents_dir()
    try:
        torrents, disk, problems = seed_dir.quick_check(workflow.seed_dir, torrents_dir)
    except seed_dir.SeedDirError as e:
        fail(str(e))
    if not torrents:
        fail(f"No torrents in {torrents_dir}: nothing is archived")
    fail_on(problems, "SEED_DIR doesn't match its signed torrents")
    archived, problems = archived_data_files(torrents)
    fail_on(problems, "The torrents hold paths that can't be purged safely")
    print(f"{len(torrents)} signed torrents, {fmt_count(len(archived))} data files, {fmt_count(len(disk))} in SEED_DIR")

    section("Published torrents")
    fail_on(
        check_published(remote, torrents_dir, torrents, archived, workflow.purge_dir),
        "The published torrents aren't the ones in SEED_DIR",
    )
    print(f"All {len(torrents)} published .torrent and .txt files match")
    return State(torrents, archived)


def list_site(remote):
    """Returns {path: (size, modification time)} for the whole site. This takes minutes."""
    section("Site listing")
    site = {}
    for path, size, mtime in lsjson(remote, recursive=True):
        site[path] = (size, mtime)
    print(f"{fmt_count(len(site))} files on the site right now")
    return site


def year_scope(path):
    """
    Returns the (folder, recursive) to list for a path. This is its year folder with everything in it. Without a year
    folder, it's the parent folder only, because the subfolders can hold files that are never archived.
    """
    parts = path.split("/")[:-1]
    for i, part in enumerate(parts):
        if YEAR_DIR_RE.match(part):
            return "/".join(parts[: i + 1]), True
    return "/".join(parts), False


def listing_scopes(paths):
    """The scopes for all paths, each once. They never overlap."""
    return sorted({year_scope(p) for p in paths})


def in_scopes(path, scopes):
    """Whether a listing of these scopes includes the path."""
    parent = path.rsplit("/", 1)[0]
    return any(parent == folder or (recursive and path.startswith(folder + "/")) for folder, recursive in scopes)


def list_scopes(remote, scopes):
    """Returns {path: (size, modification time)} for the files in the scopes."""
    site = {}
    for folder, recursive in scopes:
        for path, size, mtime in lsjson(join(remote, folder), recursive=recursive):
            site[f"{folder}/{path}"] = (size, mtime)
    return site


def read_listing(path):
    """The paths in the site listing from d01-find."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line)["path"] for line in f]


def fail_on(problems, message):
    """Shows some of the problems and fails, if there are any."""
    if not problems:
        return
    for problem in problems[:LOG_SAMPLE]:
        error(f"  {problem}")
    if len(problems) > LOG_SAMPLE:
        error(f"  ... and {fmt_count(len(problems) - LOG_SAMPLE)} more")
    fail(f"{message} ({fmt_count(len(problems))} problems)")


def total_bytes(records):
    return sum(r["size"] for r in records)


def describe(records):
    return f"{fmt_count(len(records))} files, {fmt_bytes(total_bytes(records))}"


@contextlib.contextmanager
def files_from(paths):
    """A temporary list for rclone --files-from-raw."""
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as f:
        f.writelines(p + "\n" for p in paths)
    try:
        yield f.name
    finally:
        os.remove(f.name)


def delete_files(remote, paths):
    """
    Deletes exactly these paths. The dry run must match the list first. An rclone error is only a warning here, because
    the caller lists the site afterwards.
    """
    with files_from(paths) as list_file:
        section("rclone dry run")
        check_dry_run(remote, list_file, paths)
        section("Deleting")
        # --files-from would skip lines that start with # or ;
        code = rclone_run(
            "delete",
            remote,
            "--files-from-raw",
            list_file,
            "--max-delete",
            str(len(paths)),
            "--stats",
            "1m",
            "--stats-log-level",
            "NOTICE",
            check=False,
        )
    if code != 0:
        warning(f"rclone delete ended with errors (exit code {code}): checking what's left on the site")


def check_dry_run(remote, list_file, paths):
    """
    Fails unless an rclone dry run would delete exactly these paths. It doesn't use --max-delete, which counts a file
    twice if B2 lists its folder twice (NOTES.md "Purging").
    """
    args = ["rclone", "delete", remote, "--files-from-raw", list_file]
    try:
        result = subprocess.run([*args, "--dry-run", "--use-json-log"], capture_output=True, text=True)
    except FileNotFoundError:
        fail("rclone is not installed")
    would, messages = parse_dry_run_log(result.stderr)
    for message in messages:
        print(f"rclone: {message}", flush=True)
    if result.returncode != 0:
        fail(f"rclone delete --dry-run failed: {messages[-1] if messages else f'exit code {result.returncode}'}")
    expected = set(paths)
    missing = sorted(expected - would)
    extra = sorted(would - expected)
    for title, items in (
        ("listed, but not in rclone's dry run", missing),
        ("in rclone's dry run, but not listed", extra),
    ):
        if items:
            error(f"{title}: {fmt_count(len(items))}, e.g.")
            for item in items[:LOG_SAMPLE]:
                error(f"  {item}")
    if missing or extra:
        fail("rclone's dry run doesn't match the list exactly: nothing deleted")
    print(f"rclone's dry run would delete exactly the {fmt_count(len(paths))} files listed, nothing else")


def parse_dry_run_log(text):
    """
    Returns (paths, other messages) from the JSON log of an rclone dry run. An entry with "skipped": "delete" is a file
    that rclone would delete.
    """
    paths = set()
    messages = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            entry = None
        if not isinstance(entry, dict):
            messages.append(line)
        elif entry.get("skipped") == "delete" and isinstance(entry.get("object"), str):
            paths.add(entry["object"])
        else:
            message = str(entry.get("msg", line))
            messages.append(f"{entry['object']}: {message}" if entry.get("object") else message)
    return paths, messages


def index_only_folders(site_paths, deleted_paths):
    """
    The folders that held a deleted file and now have only index files in them. These index files still link to the
    deleted files (NOTES.md "Stale index files").
    """
    non_index = set()
    index_folders = set()
    for path in site_paths:
        parts = path.split("/")
        if parts[-1] in ("index.html", "index.json"):
            index_folders.add("/".join(parts[:-1]))
        else:
            non_index.update("/".join(parts[:i]) for i in range(len(parts)))
    touched = set()
    for path in deleted_paths:
        parts = path.split("/")[:-1]
        touched.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    return sorted(
        f
        for f in index_folders & touched
        if f and f.split("/")[0] != DEEP_ARCHIVE_DIR and f not in non_index
    )


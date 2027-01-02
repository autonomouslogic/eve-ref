"""
Settings, completion files and helpers that all Deep Archive scripts share.

Settings come from the environment first, then from torrents.env. Each step writes a completion file as its last action.
It refuses to start if its own file exists, or if the file of the step before it is missing. Everything that a step
prints also goes to a log file.
"""

import datetime
import fnmatch
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import threading

ENV_FILE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "torrents.env")

# The whole rclone configuration, except for the B2 key. Your own rclone.conf isn't used. Other RCLONE_* settings are
# removed, because a filter or a flag such as RCLONE_DRY_RUN would change what a listing or a delete does. Never set
# hard_delete to true. Soft deletes can be undone for about 2 days.
RCLONE_FIXED = {
    "RCLONE_CONFIG": "/dev/null",
    "RCLONE_CONFIG_EVEREF_TYPE": "b2",
    "RCLONE_CONFIG_EVEREF_HARD_DELETE": "false",
}
RCLONE_ALLOWED = {"RCLONE_CONFIG_EVEREF_ACCOUNT", "RCLONE_CONFIG_EVEREF_KEY"}

REMOTE_NAME = "everef"

# The site folder with the published torrents.
DEEP_ARCHIVE_DIR = "deep-archive"

# Folders in SEED_DIR that don't hold archived files: the torrent being built, and a signed copy of every torrent
# (NOTES.md "Merged seed directory").
STAGING_DIR_NAME = ".staging"
TORRENTS_DIR_NAME = ".torrents"

# What isn't archived (NOTES.md "Never archived"). These are patterns for match_paths, from the site root. 01-find also
# skips *-latest.* files.
TORRENT_EXCLUDE = [
    "market-history",
    "killmails",
    "*/*-current.*",
    "wars/history",  # todo rollup
    "*/history/[0-9][0-9][0-9][0-9]",
    DEEP_ARCHIVE_DIR,
]

# Exceptions to TORRENT_EXCLUDE. These datasets never get rollups, so their daily files are archived.
TORRENT_INCLUDE = [
    "market-orders/history",
    "public-contracts/history",
    "esi-scrape/history",
    "reference-data/history",
    "hoboleaks-sde/history",
]


def match_paths(path, patterns):
    """
    Returns the first pattern that matches the path or one of its parent folders, or None.

    Patterns are matched one folder name at a time, so *, ? and [...] never match a "/". A "**" matches any number of
    folders. "ccp" matches "ccp/sde/a.zip" but not "ccp-other/a.json".
    """
    parts = path.split("/")
    for pattern in patterns:
        if _match_prefix(pattern.split("/"), parts):
            return pattern
    return None


def _match_prefix(pattern, parts):
    """Whether the pattern matches the path or one of its parent folders."""
    if not pattern:
        return True
    if pattern[0] == "**":
        return any(_match_prefix(pattern[1:], parts[i:]) for i in range(len(parts) + 1))
    return bool(parts) and fnmatch.fnmatchcase(parts[0], pattern[0]) and _match_prefix(pattern[1:], parts[1:])


def torrent_excluded(path, excludes=None, includes=None):
    """Returns the TORRENT_EXCLUDE pattern that excludes the path, or None if it can be archived."""
    exclude = match_paths(path, TORRENT_EXCLUDE if excludes is None else excludes)
    if exclude is None or match_paths(path, TORRENT_INCLUDE if includes is None else includes) is not None:
        return None
    return exclude

YEAR_DIR_RE = re.compile(r"^(19|20)\d{2}$")

# Folder names that aren't part of a dataset's name.
DATASET_SUFFIXES = {"history", "backfills"}

# Newer files aren't archived, because their upload may not be complete.
MIN_AGE_DAYS = 2

DATA_BASE_URL = "https://data.everef.net/"

TORRENT_ID_PREFIX = "everef-eve-online-deep-archive-"
TORRENT_ID_RE = re.compile(r"^everef-eve-online-deep-archive-(\d{2})$")


def format_torrent_id(sequence):
    return f"{TORRENT_ID_PREFIX}{sequence:02d}"


def torrent_sequence(torrent_id):
    """The number in a torrent ID, or None if it isn't a torrent ID."""
    m = TORRENT_ID_RE.match(torrent_id)
    return int(m[1]) if m else None


def root_file_names(torrent_id):
    """The files that a torrent has in addition to its data files."""
    return {
        f"{torrent_id}-README.md",
        f"{torrent_id}.sha256",
        f"{torrent_id}.sha256.minisig",
        f"{torrent_id}-index.tar.xz",
    }


def index_tar_name(torrent_id):
    return f"{torrent_id}-index.tar.xz"


# Short, so that a new torrent shows up in the feed quickly. The same as DATA_INDEX_CACHE_CONTROL_MAX_AGE in
# Configs.java.
FEED_CACHE_MAX_AGE_SECONDS = 120

COMMENT_TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)), "comment-template.txt")


def load_comment_template():
    """The template for the torrent's comment, which must be one line."""
    with open(COMMENT_TEMPLATE_PATH, encoding="utf-8") as f:
        text = f.read().strip()
    if "\n" in text:
        fail(f"{COMMENT_TEMPLATE_PATH} must be a single line, found {text.count(chr(10)) + 1}")
    return text

# The position in this list is the number of the step. Manual steps have no script and no completion file.
STEPS = [
    "preflight",
    "find",
    "review",
    "load",
    "sign-sha256",
    "make-torrent",
    "sign-torrent",
    "seed",
    "check-seed",
    "publish",
    "update-docs",
    "index-deep-archive",
    "delete-scratch",
]
MANUAL_STEPS = {
    "review",
    "update-docs",
    "index-deep-archive",
    "delete-scratch",
}

KIB = 1024
MIB = 1024 * KIB
GIB = 1024 * MIB
TIB = 1024 * GIB


def fmt_count(n):
    return f"{n:,}"


def fmt_duration(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {seconds}s"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def fmt_bytes(n):
    for unit, factor in (("TiB", TIB), ("GiB", GIB), ("MiB", MIB), ("KiB", KIB)):
        if n >= factor:
            return f"{n / factor:.1f} {unit}"
    return f"{n} B"


def fmt_size(n):
    """Shows the exact number too, because the .torrent limits are in decimal bytes."""
    return f"{fmt_bytes(n)} ({fmt_count(n)} bytes)"


# The size limits for one torrent (NOTES.md "Data per torrent").
PIECE_SIZE = 8 * MIB

# A soft limit. 01-find includes the whole date that reaches it.
MAX_BYTES = 300 * GIB

# 01-find aborts if there is less data than this.
MIN_BYTES = MAX_BYTES

# A hard limit. This is the largest .torrent that libtorrent opens with its default settings (NOTES.md "Torrent size").
MAX_TORRENT_BYTES = 10_000_000


def qbittorrent_settings():
    """Returns (URL, API key)."""
    url = os.environ.get("QBITTORRENT_URL", "").strip().rstrip("/")
    if not url:
        fail("QBITTORRENT_URL is not set (environment or torrents.env)")
    return url, os.environ.get("QBITTORRENT_API_KEY", "").strip()


def qbittorrent_save_path(seed_dir):
    """
    SEED_DIR as qBittorrent sees it, without a slash at the end, as qBittorrent reports it. With Docker this path may not
    exist here, so it isn't checked.
    """
    return os.environ.get("QBITTORRENT_SAVE_PATH", "").strip().rstrip("/") or seed_dir


# 00-preflight warns if qBittorrent has an older libtorrent (NOTES.md "libtorrent").
MIN_LIBTORRENT_VERSION = (2, 0, 15)


def parse_version(value):
    """Returns the leading numbers of a version, for example (2, 0, 15) for "2.0.15-rc1"."""
    parts = []
    for part in value.split("."):
        if not part.isdigit():
            break
        parts.append(int(part))
    return tuple(parts)


def step_name(step):
    """For example 01-find. The script and its completion file have this name."""
    return f"{STEPS.index(step):02d}-{step}"


def previous_scripted_step(step):
    """The last step before this one that has a script, or None."""
    earlier = [s for s in STEPS[: STEPS.index(step)] if s not in MANUAL_STEPS]
    return earlier[-1] if earlier else None


class _Tee:
    """Writes to a stream and a log file."""

    def __init__(self, stream, log_file):
        self.stream = stream
        self.log_file = log_file

    def write(self, text):
        self.stream.write(text)
        self.log_file.write(text)
        return len(text)

    def flush(self):
        self.stream.flush()
        self.log_file.flush()

    def isatty(self):
        return self.stream.isatty()


def start_log(scratch_dir, step, subject=None, label=None):
    """Copies all output to a log file and prints the header. The purge steps give their own label."""
    log_dir = os.path.join(scratch_dir, "log")
    os.makedirs(log_dir, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    label = label or step_name(step)
    path = os.path.join(log_dir, f"{label}-{stamp}.log")
    log_file = open(path, "a", encoding="utf-8", buffering=1)
    sys.stdout = _Tee(sys.stdout, log_file)
    sys.stderr = _Tee(sys.stderr, log_file)
    print(f"🚀 {label}{': ' + subject if subject else ''}")
    return path


def section(title):
    sys.stdout.flush()
    print(f"🔵 {title}")


def error(message):
    """Reports a problem that stops the step. Call fail after the last one."""
    sys.stdout.flush()
    print(f"🔴 {message}", file=sys.stderr)
    sys.stderr.flush()


def warning(message):
    """Reports a problem that doesn't stop the step."""
    sys.stdout.flush()
    print(f"🟡 {message}", file=sys.stderr)
    sys.stderr.flush()


def fail(message):
    error(message)
    sys.exit(1)


def ok(message):
    print(f"✅ {message}")


# Settings where the environment overrides torrents.env. Each step shows them, so that an old export isn't missed.
ENV_OVERRIDES = []

# RCLONE_* settings that load_env removed. Each step shows them too.
RCLONE_IGNORED = []


def print_env_overrides():
    """Shows only the names, because some settings are secret."""
    if ENV_OVERRIDES:
        print(f"Note: set in the environment, overriding torrents.env: {', '.join(sorted(ENV_OVERRIDES))}")
    if RCLONE_IGNORED:
        print(f"Note: ignored, rclone only takes the B2 key from the settings: {', '.join(RCLONE_IGNORED)}")


def _dropped_rclone_setting(key):
    return key.startswith("RCLONE_") and key not in RCLONE_ALLOWED


def _apply_rclone_settings():
    """Removes every RCLONE_* setting except the B2 key, then sets RCLONE_FIXED."""
    RCLONE_IGNORED.clear()
    for key in sorted(os.environ):
        if _dropped_rclone_setting(key):
            if os.environ[key] != RCLONE_FIXED.get(key):
                RCLONE_IGNORED.append(key)
            del os.environ[key]
    os.environ.update(RCLONE_FIXED)


def load_env():
    """
    Reads torrents.env into os.environ. It doesn't replace settings that are already there. Returns the path of the
    file, or None if there isn't one.
    """
    path = os.path.realpath(os.environ.get("TORRENTS_ENV") or ENV_FILE)
    ENV_OVERRIDES.clear()
    if not os.path.isfile(path):
        _apply_rclone_settings()
        return None
    with open(path, encoding="utf-8") as f:
        for number, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export ") :].lstrip()
            key, sep, value = line.partition("=")
            key = key.strip()
            if not sep or not key:
                fail(f"{path}:{number}: not KEY=VALUE")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            if key in os.environ and os.environ[key] != value and not _dropped_rclone_setting(key):
                ENV_OVERRIDES.append(key)
            os.environ.setdefault(key, value)
    _apply_rclone_settings()
    return path


def required_dir(name):
    value = os.environ.get(name)
    if not value:
        fail(f"{name} is not set (environment or torrents.env)")
    path = os.path.realpath(value)
    if not os.path.isdir(path):
        fail(f"{name} does not exist: {path}")
    return path


def is_inside(path, parent):
    return path == parent or path.startswith(parent + os.sep)


def lock(scratch_dir):
    """Locks the work directory until the process ends, so that only one step runs at a time."""
    import fcntl

    log_dir = os.path.join(scratch_dir, "log")
    os.makedirs(log_dir, exist_ok=True)
    path = os.path.join(log_dir, ".lock")
    lock_file = open(path, "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fail(f"Another step is running in this SCRATCH_DIR ({path} is locked)")
    _LOCKS.append(lock_file)


# Keeps the lock files open. A lock ends when its file is closed.
_LOCKS = []


class Workflow:
    """The directories and completion files of the current workflow."""

    def __init__(self):
        self.env_file = load_env()
        self.scratch_dir = required_dir("SCRATCH_DIR")
        self.seed_dir = required_dir("SEED_DIR")
        if is_inside(self.scratch_dir, self.seed_dir) or is_inside(self.seed_dir, self.scratch_dir):
            fail("SCRATCH_DIR and SEED_DIR must be separate, neither inside the other")

    def done_path(self, step):
        return os.path.join(self.scratch_dir, f"{step_name(step)}.done")

    def read_done(self, step):
        """The completion record of a step, or None."""
        path = self.done_path(step)
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def begin(self, step, dry_run=False):
        """Locks SCRATCH_DIR, checks that the step may run, and starts the log."""
        if step not in STEPS or step in MANUAL_STEPS:
            raise ValueError(f"unknown scripted step: {step}")
        lock(self.scratch_dir)
        done = self.read_done(step)
        if done is not None:
            fail(
                f"{step_name(step)} already completed at {done.get('completed_at')}, refusing to rerun. "
                f"To redo it on purpose, delete {self.done_path(step)} and every later step's by hand"
            )
        previous = previous_scripted_step(step)
        if previous is not None:
            if self.read_done(previous) is None:
                fail(f"Earlier step {step_name(previous)} has not completed yet ({self.done_path(previous)} missing)")
        find = self.read_done("find")
        subject = find["torrent_id"] if find else None
        if dry_run:
            subject = f"{subject} (dry run)" if subject else "(dry run)"
        start_log(self.scratch_dir, step, subject)
        print_env_overrides()

    def complete(self, step, torrent_id, summary):
        """Writes the completion file. Call it last."""
        record = {
            "step": step,
            "torrent_id": torrent_id,
            "completed_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "summary": summary,
        }
        path = self.done_path(step)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
        os.rename(tmp, path)
        return path

    def torrent_id(self):
        done = self.read_done("find")
        if done is None:
            fail(f"{step_name('find')} hasn't completed: no torrent ID yet")
        return done["torrent_id"]

    def content_dir(self, torrent_id):
        """The staging folder of the torrent (NOTES.md "Merged seed directory")."""
        return os.path.join(self.seed_dir, STAGING_DIR_NAME, torrent_id)

    def torrents_dir(self):
        """The folder with the signed copy of every torrent."""
        return os.path.join(self.seed_dir, TORRENTS_DIR_NAME)


def local_copy_dir():
    """LOCAL_COPY_DIR, or None if it isn't set."""
    value = os.environ.get("LOCAL_COPY_DIR", "").strip()
    return os.path.realpath(value) if value else None


def data_remote():
    """The rclone path of the site's root. Call load_env first."""
    bucket = os.environ.get("DATA_BUCKET", "").strip().rstrip("/")
    if not bucket:
        fail("DATA_BUCKET is not set (environment or torrents.env)")
    return f"{REMOTE_NAME}:{bucket}"


def file_list_problems(text):
    """
    Returns the format errors in a <ID>.txt file list. A list has one site path per line, sorted, without duplicates. It
    doesn't list the root files of the torrent.
    """
    if not text:
        return ["empty file"]
    problems = []
    if "\r" in text:
        problems.append("contains \\r: line endings must be \\n")
    if text and not text.endswith("\n"):
        problems.append("doesn't end with \\n")
    lines = text.split("\n")
    if text.endswith("\n"):
        lines.pop()
    previous = None
    for number, line in enumerate(lines, 1):
        line = line.rstrip("\r")  # already reported
        problem = site_path_problem(line)
        if problem is None and previous is not None and line <= previous:
            problem = "duplicate" if line == previous else f"not sorted (after {previous!r})"
        if problem is not None:
            problems.append(f"line {number}: {problem}: {line!r}")
        previous = line
    return problems


INDEX_NAMES = {"index.json", "index.html"}


def site_path_problem(path):
    """Returns the reason that this can't be the site path of a data file, or None."""
    if not path:
        return "empty line"
    if path != path.strip():
        return "leading or trailing whitespace"
    if path.startswith("/"):
        return "starts with /"
    if "\\" in path:
        return "contains a backslash"
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "empty, . or .. path segment"
    if len(parts) == 1:
        return "at the site root: data files never are, and the torrent's root files aren't listed"
    if parts[-1] in INDEX_NAMES:
        return f"an index file ({parts[-1]}): never a data file"
    if parts[0].startswith(TORRENT_ID_PREFIX):
        return "starts with a torrent ID: the torrent's root folder isn't part of the path"
    if parts[0] == DEEP_ARCHIVE_DIR:
        return f"under {DEEP_ARCHIVE_DIR}/"
    return None


def _merge_key(path):
    import unicodedata

    return unicodedata.normalize("NFC", path).casefold()


def merge_conflicts(new_paths, existing_paths=()):
    """
    Finds new paths that can't be in one folder tree with the others (NOTES.md "No path in two torrents"):
    - Two different paths that are equal after Unicode normalisation and case folding.
    - A file whose path is also a folder of another file. It doesn't report a path that is in both lists. The caller
      must check that.
    """
    problems = []
    new_paths = list(new_paths)
    existing_paths = list(existing_paths)

    folded = {}
    for path in new_paths:
        key = _merge_key(path)
        if key in folded and folded[key] != path:
            problems.append(f"{path!r} and {folded[key]!r} collide (case/Unicode normalisation)")
        folded.setdefault(key, path)
    existing_folded = {}
    for path in existing_paths:
        existing_folded.setdefault(_merge_key(path), path)
    for path in new_paths:
        key = _merge_key(path)
        other = existing_folded.get(key)
        if other is not None and other != path:
            problems.append(f"{path!r} collides with already-archived {other!r} (case/Unicode normalisation)")

    new_set = set(new_paths)
    all_paths = new_set | set(existing_paths)
    prefix_of = {}  # folder -> a path in it
    for path in all_paths:
        parts = path.split("/")
        for i in range(1, len(parts)):
            prefix_of.setdefault("/".join(parts[:i]), path)
    reported = set()
    for path in sorted(all_paths):
        child = prefix_of.get(path)
        if child is None or (path not in new_set and child not in new_set):
            continue  # neither path is new
        pair = tuple(sorted((path, child)))
        if pair not in reported:
            reported.add(pair)
            problems.append(f"{pair[0]!r} is a file, but {pair[1]!r} needs it as a folder: can't be both")
    return problems


def join(base, path):
    return f"{base}/{path}" if path else base


def rclone(*args):
    """Runs rclone and returns its output. Fails with its last error line."""
    try:
        result = subprocess.run(["rclone", *args], capture_output=True, text=True)
    except FileNotFoundError:
        fail("rclone is not installed")
    if result.returncode != 0:
        lines = [line for line in result.stderr.splitlines() if line.strip()]
        fail(f"rclone {args[0]} failed: {lines[-1] if lines else f'exit code {result.returncode}'}")
    return result.stdout


def rclone_run(*args, check=True):
    """
    Runs rclone for a long transfer and prints its output as it comes. Fails on an error, or returns the exit code with
    check=False.
    """
    try:
        process = subprocess.Popen(["rclone", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except FileNotFoundError:
        fail("rclone is not installed")
    last = None
    for line in process.stdout:
        line = line.rstrip("\n")
        if line.strip():
            print(f"rclone: {line}", flush=True)
            last = line
    process.wait()
    if not check:
        return process.returncode
    if process.returncode != 0:
        fail(f"rclone {args[0]} failed: {last or f'exit code {process.returncode}'}")


def lsjson(path, recursive=False):
    """Yields (path, size, modification time) for every file under an rclone path."""
    args = ["rclone", "lsjson", "--files-only", "--no-mimetype"]
    if recursive:
        args += ["--recursive", "--fast-list"]
    try:
        process = subprocess.Popen([*args, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except FileNotFoundError:
        fail("rclone is not installed")
    # Read stderr at the same time as stdout. Otherwise rclone hangs when the pipe for its messages is full.
    errors = []
    drain = threading.Thread(target=_drain_stderr, args=(process.stderr, errors), daemon=True)
    drain.start()
    for line in process.stdout:
        line = line.strip().rstrip(",")
        if not line or line in ("[", "]"):
            continue
        entry = json.loads(line)
        yield entry["Path"], entry["Size"], parse_modtime(entry["ModTime"])
    process.wait()
    drain.join()
    if process.returncode != 0:
        fail(f"rclone lsjson {path} failed: {errors[-1] if errors else f'exit code {process.returncode}'}")


def _drain_stderr(stream, errors):
    """Prints the error output of rclone and keeps the last line in errors."""
    for line in stream:
        line = line.rstrip("\n")
        if line.strip():
            print(f"rclone: {line}", flush=True)
            errors[:] = [line]


MODTIME_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)$")


def parse_modtime(value):
    """Converts the ModTime from rclone to a POSIX timestamp."""
    match = MODTIME_RE.match(value)
    if not match:
        raise ValueError(f"unexpected ModTime from rclone: {value!r}")
    seconds, fraction, zone = match.groups()
    zone = "+00:00" if zone == "Z" else zone
    parsed = datetime.datetime.fromisoformat(seconds + zone)
    return parsed.timestamp() + (int(fraction[:9].ljust(9, "0")) / 1e9 if fraction else 0)


def iso(timestamp):
    """Formats a POSIX timestamp in UTC, to the second."""
    return datetime.datetime.fromtimestamp(timestamp, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value):
    """The reverse of iso."""
    parsed = datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    return int(parsed.replace(tzinfo=datetime.timezone.utc).timestamp())


def classify_path(path):
    """
    Returns (year, dataset) for a site path. The year comes from the first year folder, or is None. The dataset is the
    path before that folder, without "history" or "backfills" at the end. Without a year folder, it's the first three
    folders.
    """
    dirs = path.split("/")[:-1]
    year_index = next((i for i, d in enumerate(dirs) if YEAR_DIR_RE.match(d)), None)
    if year_index is None:
        year, dataset_parts = None, dirs[:3]
    else:
        year, dataset_parts = int(dirs[year_index]), dirs[:year_index]
    while len(dataset_parts) > 1 and dataset_parts[-1] in DATASET_SUFFIXES:
        dataset_parts = dataset_parts[:-1]
    return year, "/".join(dataset_parts)


# This is also published at https://everef.net/.well-known/minisign.pub.
MINISIGN_PUBLIC_KEY = os.path.join(
    os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "ui", "public", ".well-known", "minisign.pub"
)

# Pinned by digest, because a changed image could accept any signature. lib/sign.sh must use the same one.
MINISIGN_IMAGE = "jedisct1/minisign@sha256:ee60186c5d05e342e66cbc81133aa744d026752d909d8ea021a15c4d16b1193b"


def verify_signature(path):
    """Verifies path against path.minisig with the public key in this checkout. Fails if it isn't valid."""
    signature = path + ".minisig"
    name = os.path.basename(path)
    if not os.path.isfile(path):
        fail(f"Not found: {path}")
    if not os.path.isfile(signature):
        fail(f"Not found: {signature}: sign {name} first")
    if not os.path.isfile(MINISIGN_PUBLIC_KEY):
        fail(f"Public key not found: {MINISIGN_PUBLIC_KEY}")
    folder = os.path.dirname(os.path.realpath(path))
    key_dir, key_name = os.path.split(os.path.realpath(MINISIGN_PUBLIC_KEY))
    args = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "-v",
        f"{folder}:/data:ro",
        "-v",
        f"{key_dir}:/pub:ro",
        MINISIGN_IMAGE,
        "-V",
        "-p",
        f"/pub/{key_name}",
        "-m",
        f"/data/{name}",
        "-x",
        f"/data/{name}.minisig",
    ]
    try:
        result = subprocess.run(args, capture_output=True, text=True)
    except FileNotFoundError:
        fail("Docker is not installed")
    output = [line for line in (result.stdout + result.stderr).splitlines() if line.strip()]
    if result.returncode != 0:
        fail(f"{signature} doesn't verify: {output[-1] if output else f'exit code {result.returncode}'}")
    print(f"Signature verified: {signature}, against {os.path.realpath(MINISIGN_PUBLIC_KEY)}")
    for line in output:
        print(f"  {line}")


def verify_sha256sums(sha256_path, content_dir):
    """Checks every file in a checksum file. The paths in it are relative to content_dir."""
    _run_sha256sum_c(sha256_path, content_dir)


def sample_sha256sums(sha256_path, content_dir, sample_size):
    """Checks a random sample of a checksum file. Returns the number of files that it checked."""
    with open(sha256_path, encoding="utf-8") as f:
        lines = [line for line in f if line.strip()]
    sample = random.sample(lines, min(sample_size, len(lines)))
    fd, tmp_path = tempfile.mkstemp(prefix="sha256sum-sample-", suffix=".sha256")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(sample)
        _run_sha256sum_c(tmp_path, content_dir)
    finally:
        os.remove(tmp_path)
    return len(sample)


def _run_sha256sum_c(path, content_dir):
    # With --quiet it lists only the files that failed.
    result = subprocess.run(
        ["sha256sum", "-c", "--strict", "--quiet", path], cwd=content_dir, capture_output=True, text=True
    )
    if result.returncode != 0:
        for line in result.stdout.splitlines() + result.stderr.splitlines():
            if line.strip():
                error(f"  {line}")
        fail(f"sha256sum -c failed for {path}")


def render_comment(torrent_id):
    sequence = torrent_sequence(torrent_id)
    if sequence is None:
        fail(f"Not a torrent ID: {torrent_id}")
    return load_comment_template().format(sequence=f"{sequence:02d}")


def read_listing_gz(path):
    import gzip

    paths = set()
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                paths.add(json.loads(line)["path"])
    return paths

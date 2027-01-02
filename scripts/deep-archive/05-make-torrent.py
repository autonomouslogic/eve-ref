#!/usr/bin/env python3
"""
Step 05 of the torrent workflow: makes the v1 .torrent and its file list.

First it checks that the staged files still match the manifest. Then it adds the README, the checksum file and its
signature to the staging folder, builds the torrent, and checks the result. It reads every file, so it's slow.

Writes SCRATCH_DIR/<ID>.torrent and SCRATCH_DIR/<ID>.txt.
"""

import json
import os
import shutil
import signal
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
from trackers import GOOD_TRACKERS  # noqa: E402
from workflow import (  # noqa: E402
    MAX_TORRENT_BYTES,
    PIECE_SIZE,
    Workflow,
    error,
    fail,
    file_list_problems,
    fmt_bytes,
    fmt_count,
    fmt_duration,
    iso,
    ok,
    parse_iso,
    render_comment,
    root_file_names,
    sample_sha256sums,
    section,
    torrent_excluded,
    torrent_sequence,
    verify_signature,
)

STEP = "make-torrent"
README_TEMPLATE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib", "README-template.md")
CREATOR_PREFIX = "EVE Ref"
LOG_SAMPLE = 20
PROGRESS_INTERVAL = 30  # seconds
SHA256_SAMPLE_SIZE = 1000  # only a sample, because 03-load has checked every file


def main():
    # Python can't raise KeyboardInterrupt while libtorrent hashes, so let Ctrl+C stop the process.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    import libtorrent as lt

    started = time.monotonic()
    workflow = Workflow()
    workflow.begin(STEP)
    torrent_id = workflow.torrent_id()
    cutoff = workflow.read_done("find")["summary"]["cutoff"]
    content_dir = workflow.content_dir(torrent_id)
    torrent_path = os.path.join(workflow.scratch_dir, f"{torrent_id}.torrent")
    txt_path = os.path.join(workflow.scratch_dir, f"{torrent_id}.txt")

    section("Manifest")
    manifest_path = os.path.join(workflow.scratch_dir, "manifest.json")
    files, mtimes = read_manifest(manifest_path, torrent_id)
    print(f"{fmt_count(len(files))} files in {manifest_path}")

    section("Checking content")
    problems = content_problems(content_dir, files, mtimes)
    if problems:
        for problem in problems[:LOG_SAMPLE]:
            error(f"  {problem}")
        fail(f"{fmt_count(len(problems))} files in {content_dir} changed since 03-load hashed them: investigate")
    print(f"All {fmt_count(len(files))} files in {content_dir} have the manifest's size and modification time")

    section("Checksum sample")
    sha256_path = os.path.join(workflow.scratch_dir, f"{torrent_id}.sha256")
    sampled = sample_sha256sums(sha256_path, content_dir, SHA256_SAMPLE_SIZE)
    print(f"sha256sum -c against {sampled} of {fmt_count(len(files))} files, picked at random: OK")

    section("README")
    readme_name = f"{torrent_id}-README.md"
    write_readme(os.path.join(content_dir, readme_name), torrent_id, cutoff)
    print(f"Written: {os.path.join(content_dir, readme_name)}")

    section("Checksum file and signature")
    sha256_name, minisig_name = copy_checksum_files(workflow.scratch_dir, content_dir, torrent_id)
    print(f"Copied into {content_dir}: {sha256_name}, {minisig_name}")

    section("Trackers")
    trackers = list(GOOD_TRACKERS)
    for tracker in trackers:
        print(f"  {tracker}")
    print(f"{len(trackers)} trackers")

    section("Torrent")
    # A signature from an earlier run is for the old .torrent.
    minisig_path = torrent_path + ".minisig"
    if os.path.exists(minisig_path):
        os.remove(minisig_path)
        print(f"Removed the earlier run's signature, sign again with 06-sign-torrent: {minisig_path}")
    root_names = root_file_names(torrent_id)
    root_mtimes = {name: int(os.path.getmtime(os.path.join(content_dir, name))) for name in root_names}
    expected_mtimes = {**mtimes, **root_mtimes}
    comment = render_comment(torrent_id)
    print(comment)
    creator = f"{CREATOR_PREFIX} (libtorrent {lt.__version__})"

    # fs must stay alive until generate() returns (build_torrent).
    ct, fs, piece_size, num_pieces, total_bytes = build_torrent(
        lt, content_dir, torrent_id, files, root_names, expected_mtimes, trackers, comment, creator
    )
    print(f"Hashing {fmt_count(num_pieces)} pieces ({fmt_bytes(total_bytes)})")
    # The paths in the torrent start with "<ID>/", so the base path is the parent of content_dir.
    staging_root = os.path.dirname(content_dir)
    lt.set_piece_hashes(ct, staging_root, hashing_progress(num_pieces, piece_size))
    data = lt.bencode(ct.generate())
    del fs
    tmp = torrent_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.rename(tmp, torrent_path)
    print(f"Written: {torrent_path} ({fmt_bytes(len(data))})")

    section("Reloading")
    # The checks use the .torrent on disk, because that is what people download.
    ti = load_torrent(lt, torrent_path)

    section("File list")
    root_entries = {f"{torrent_id}/{name}" for name in root_names}
    storage = ti.files()
    paths = []
    for i in range(storage.num_files()):
        path = storage.file_path(i).replace(os.sep, "/")
        if path not in root_entries:
            paths.append(path[len(torrent_id) + 1 :])
    paths.sort()
    problems = file_list_problems("".join(p + "\n" for p in paths))
    if problems:
        fail(f"Generated file list is malformed: {problems[0]}")
    tmp = txt_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(p + "\n" for p in paths)
    os.rename(tmp, txt_path)
    print(f"Written: {txt_path} ({fmt_count(len(paths))} data files)")

    section("Check")
    v1_hash = check_torrent(
        ti, data, torrent_path, txt_path, torrent_id, files, content_dir, root_names, trackers, comment,
        piece_size, expected_mtimes,
    )

    workflow.complete(
        STEP,
        torrent_id,
        {
            "torrent": torrent_path,
            "txt": txt_path,
            "readme": os.path.join(content_dir, readme_name),
            "pieces": num_pieces,
            "piece_size": piece_size,
            "torrent_bytes": len(data),
            "data_files": len(paths),
            "v1_info_hash": v1_hash,
            "v2_info_hash": None,
            "trackers": trackers,
            "creator": creator,
            "libtorrent_version": lt.__version__,
        },
    )
    print(f"Done in {fmt_duration(time.monotonic() - started)}")
    print(f"v1 info-hash: {v1_hash}")
    ok(f"Make torrent OK for {torrent_id}")


def hashing_progress(num_pieces, piece_size):
    """Returns a callback for set_piece_hashes that prints the progress. libtorrent calls it once per piece, in any order."""
    started = time.monotonic()
    state = {"done": 0, "printed": started}

    def progress(piece):
        state["done"] += 1
        now = time.monotonic()
        if now - state["printed"] >= PROGRESS_INTERVAL or state["done"] == num_pieces:
            state["printed"] = now
            elapsed = now - started
            speed = state["done"] * piece_size / elapsed if elapsed > 0 else 0
            eta = (num_pieces - state["done"]) * piece_size / speed if speed > 0 else 0
            print(
                f"{fmt_count(state['done'])}/{fmt_count(num_pieces)} pieces, {fmt_duration(elapsed)} elapsed, "
                f"{fmt_bytes(speed)}/s, ETA {fmt_duration(eta)}",
                flush=True,
            )

    return progress


def torrent_file_order(torrent_id, files, root_names):
    """The paths in torrent order: the README, the other root files, then the data files sorted by path."""
    readme = f"{torrent_id}-README.md"
    return sorted(root_names, key=lambda name: (name != readme, name)) + sorted(files)


def build_torrent(lt, content_dir, torrent_id, files, root_names, expected_mtimes, trackers, comment, creator):
    """
    Returns (create_torrent, file_storage, piece size, number of pieces, total bytes), ready for set_piece_hashes.

    Keep the file_storage alive until generate() returns. create_torrent only has a reference to it, and Python crashes
    without it (NOTES.md "libtorrent").
    """
    fs = lt.file_storage()
    for path in torrent_file_order(torrent_id, files, root_names):
        full = os.path.join(content_dir, path)
        if not os.path.isfile(full):
            fail(f"Missing file for the torrent: {full}")
        fs.add_file(f"{torrent_id}/{path}", os.path.getsize(full), 0, expected_mtimes[path])
    ct = lt.create_torrent(fs, PIECE_SIZE, lt.create_torrent.v1_only | lt.create_torrent.modification_time)
    for tier, tracker in enumerate(trackers):
        ct.add_tracker(tracker, tier)
    ct.set_comment(comment)
    ct.set_creator(creator)
    total_bytes = sum(files.values()) + sum(
        os.path.getsize(os.path.join(content_dir, name)) for name in root_names
    )
    return ct, fs, ct.piece_length(), ct.num_pieces(), total_bytes


def load_torrent(lt, torrent_path):
    """Loads the .torrent with the default limits of libtorrent."""
    size = os.path.getsize(torrent_path)
    if size > MAX_TORRENT_BYTES:
        fail(f".torrent is {fmt_count(size)} bytes, over MAX_TORRENT_BYTES ({fmt_count(MAX_TORRENT_BYTES)})")
    try:
        ti = lt.torrent_info(torrent_path)
    except RuntimeError as e:
        fail(f"{torrent_path} doesn't load with libtorrent's default limits: {e}")
    print(f"{torrent_path}: {fmt_bytes(size)}, loads with libtorrent's default limits")
    return ti


def check_torrent(
    ti, data, torrent_path, txt_path, torrent_id, files, content_dir, root_names, trackers, comment, piece_size,
    expected_mtimes,
):
    """
    Compares the .torrent and the .txt on disk with what they must contain. Fails with every problem. Returns the v1
    info-hash.
    """
    problems = []

    if ti.name() != torrent_id:
        problems.append(f"name is {ti.name()!r}, expected {torrent_id!r}")
    if ti.priv():
        problems.append("torrent is private")
    if list(ti.web_seeds()):
        problems.append(f"has web seeds: {ti.web_seeds()}")
    if ti.piece_length() != piece_size:
        problems.append(f"piece length is {ti.piece_length()}, expected {piece_size}")
    hashes = ti.info_hashes()
    v1_hash = str(hashes.v1) if hashes.has_v1() else None
    if not v1_hash:
        problems.append("no v1 info-hash")
    if hashes.has_v2():
        problems.append(f"has a v2 info-hash ({hashes.v2}): should be v1 only")
    print(f"v1 info-hash: {v1_hash}")

    actual = sorted(ti.trackers(), key=lambda t: t.tier)
    if [t.url for t in actual] != trackers:
        problems.append(f"trackers don't match GOOD_TRACKERS: {[t.url for t in actual]} != {trackers}")
    if [t.tier for t in actual] != list(range(len(trackers))):
        problems.append(f"trackers aren't one per tier in order: tiers {[t.tier for t in actual]}")
    if ti.comment() != comment:
        problems.append(f"comment doesn't match comment-template.txt rendered with the sequence number:\n{ti.comment()}")

    prefix = torrent_id + "/"
    storage = ti.files()
    data_paths = set()
    torrent_bytes = 0
    size_mismatches = []
    in_torrent_order = []
    expected_file_bytes = {**files, **{name: os.path.getsize(os.path.join(content_dir, name)) for name in root_names}}
    for i in range(storage.num_files()):
        path = storage.file_path(i).replace(os.sep, "/")
        if not path.startswith(prefix):
            problems.append(f"file outside the torrent's root folder: {path}")
            continue
        rel = path[len(prefix) :]
        in_torrent_order.append(rel)
        torrent_bytes += storage.file_size(i)
        expected_size = expected_file_bytes.get(rel)
        if expected_size is not None and storage.file_size(i) != expected_size:
            size_mismatches.append(f"{rel}: {storage.file_size(i)} bytes in the torrent, expected {expected_size}")
        if rel not in root_names:
            data_paths.add(rel)
    expected_order = torrent_file_order(torrent_id, files, root_names)
    if in_torrent_order != expected_order:
        problems.append(
            "files aren't in the expected order (root files first, the README the very first file, then the data "
            f"files sorted by path): starts with {in_torrent_order[:len(root_names) + 1]}"
        )
    if size_mismatches:
        problems.append(f"files with the wrong size: {len(size_mismatches)}, e.g. {size_mismatches[:LOG_SAMPLE]}")
    mtime_mismatches = file_mtime_problems(data, expected_mtimes)
    if mtime_mismatches:
        problems.append(
            f"files with the wrong modification time: {len(mtime_mismatches)}, e.g. {mtime_mismatches[:LOG_SAMPLE]}"
        )
    if data_paths != set(files):
        extra = sorted(data_paths - set(files))
        missing = sorted(set(files) - data_paths)
        if extra:
            problems.append(f"files in the torrent but not the manifest: {len(extra)}, e.g. {extra[:LOG_SAMPLE]}")
        if missing:
            problems.append(f"manifest files missing from the torrent: {len(missing)}, e.g. {missing[:LOG_SAMPLE]}")
    expected_bytes = sum(files.values()) + sum(
        os.path.getsize(os.path.join(content_dir, name)) for name in root_names
    )
    if torrent_bytes != expected_bytes:
        problems.append(
            f"torrent data bytes {fmt_count(torrent_bytes)}, expected {fmt_count(expected_bytes)} "
            "(manifest + root files)"
        )
    print(f"{fmt_count(len(data_paths))} data files plus {fmt_count(len(root_names))} root files, "
          f"{fmt_bytes(torrent_bytes)}")

    with open(txt_path, encoding="utf-8") as f:
        text = f.read()
    list_problems = file_list_problems(text)
    if list_problems:
        problems.append(f"{txt_path} fails file_list_problems: {list_problems[0]}")
    listed = set(text.splitlines())
    if listed != set(files):
        problems.append(f"{txt_path} doesn't match the manifest's paths")
    excluded = sorted(p for p in listed if torrent_excluded(p) is not None)
    if excluded:
        problems.append(f"{txt_path} has excluded paths: {excluded[:LOG_SAMPLE]}")
    print(f"{txt_path}: {fmt_count(len(listed))} lines")

    if problems:
        for problem in problems:
            error(f"  {problem}")
        fail(f"{len(problems)} problems with the torrent")
    print("v1 only, piece length, not private, no web seeds, trackers one per tier, comment, files, sizes and "
          "modification times all as expected")
    return v1_hash


def file_mtime_problems(data, expected_mtimes):
    """
    Returns a problem for each file in the torrent with the wrong modification time. It reads the bencoded data, because
    libtorrent doesn't return modification times.
    """
    import libtorrent as lt

    top = lt.bdecode(data)
    info = top[b"info"]
    problems = []
    for file_e in info.get(b"files", []):
        path = "/".join(part.decode("utf-8") for part in file_e[b"path"])
        want = expected_mtimes.get(path)
        if want is None:
            continue
        got = file_e.get(b"mtime")
        if got != want:
            problems.append(f"{path}: mtime {got}, expected {want}")
    return problems


def read_manifest(path, torrent_id):
    """Returns ({path: size}, {path: modification time})."""
    if not os.path.isfile(path):
        fail(f"Manifest not found: {path}")
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    if manifest.get("torrent_id") != torrent_id:
        fail(f"{path} is for {manifest.get('torrent_id')!r}, not {torrent_id!r}")
    files = manifest.get("files")
    if not files:
        fail(f"No files in {path}")
    return {f["path"]: f["size"] for f in files}, {f["path"]: parse_iso(f["last_modified"]) for f in files}


def content_problems(content_dir, files, mtimes):
    """Finds manifest files that changed on disk, by size and modification time. It doesn't read the data."""
    problems = []
    for path in sorted(files):
        try:
            stat = os.stat(os.path.join(content_dir, path))
        except FileNotFoundError:
            problems.append(f"{path}: missing")
            continue
        if stat.st_size != files[path]:
            problems.append(f"{path}: {fmt_count(stat.st_size)} bytes, manifest {fmt_count(files[path])}")
        elif int(stat.st_mtime) != mtimes[path]:
            problems.append(f"{path}: modified {iso(stat.st_mtime)}, manifest {iso(mtimes[path])}")
    return problems


def write_readme(path, torrent_id, cutoff):
    if not os.path.isfile(README_TEMPLATE):
        fail(f"README template not found: {README_TEMPLATE}")
    with open(README_TEMPLATE, encoding="utf-8") as f:
        template = f.read()
    text = template.format(id=torrent_id, sequence=f"{torrent_sequence(torrent_id):02d}", cutoff=cutoff)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.rename(tmp, path)


def copy_checksum_files(scratch_dir, content_dir, torrent_id):
    """Verifies the signature of the checksum file, then copies both into the content folder."""
    sha256_name = f"{torrent_id}.sha256"
    minisig_name = f"{sha256_name}.minisig"
    for name in (sha256_name, minisig_name):
        src = os.path.join(scratch_dir, name)
        if not os.path.isfile(src):
            fail(f"Missing {src}: run 03-load and 04-sign-sha256 first")
    verify_signature(os.path.join(scratch_dir, sha256_name))
    for name in (sha256_name, minisig_name):
        shutil.copyfile(os.path.join(scratch_dir, name), os.path.join(content_dir, name))
    return sha256_name, minisig_name


if __name__ == "__main__":
    main()

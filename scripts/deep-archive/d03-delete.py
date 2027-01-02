#!/usr/bin/env python3
"""
d03-delete: a step of the EVE Ref Deep Archive purge (README "Purge"). The permanent one: checks the reviewed list
(find/delete.txt) against fresh data, deletes it from the data site, then checks what's left.

    d03-delete.py

Doesn't ask before deleting: reviewing the list (d02) is the confirmation. Any check that fails stops the step with
nothing deleted. Needs d01-find's completion file, and refuses to run twice once it completes (lib/purge.py). If it
fails part way through deleting, running it again finishes the job: files already gone are skipped.

1. Checks the list: made under this year's rule, and every line the path of a data file.
2. Reads everything again (lib/purge.py, load_state): the torrents and their signatures, SEED_DIR against them, and the
   published torrents. qBittorrent must be seeding every torrent cleanly.
3. Lists afresh only the folders the list is in (listing_scopes): a year folder, recursively, or a folder without a
   year folder, not recursively. Verifies every path on the list by the same rules as d01-find: one that is blocked
   now fails the step.
4. Runs rclone's dry run of the list, which must match it exactly, then deletes the same list with
   `rclone delete --files-from-raw` -- never a prefix or a pattern -- and --max-delete set to its length. B2
   soft-deletes (hard_delete is fixed to false, lib/workflow.py), but treat this as permanent (NOTES.md "Deletion").
5. Lists those folders again: every path on the list must be gone, and every other file that was in them must still
   be. Folders the delete left holding only index.html/index.json are listed in index-only-folders.txt: they aren't
   deleted (only files in a torrent ever are), DataIndex has to be run for them (README "Purge"). That check reads
   the rest of the site from d01-find's listing (find/listing.jsonl.gz).

Writes, in PURGE_DIR:

    deleted.jsonl            every path on the list, with size, last_modified, date, dated_by and torrent_id
    index-only-folders.txt   folders the delete left with nothing but index files (if any)
    d03-delete.done          completion file

Environment (or torrents.env, see lib/workflow.py):
    PURGE_DIR, SEED_DIR, DATA_BUCKET, RCLONE_CONFIG_EVEREF_ACCOUNT, RCLONE_CONFIG_EVEREF_KEY,
    QBITTORRENT_URL, QBITTORRENT_API_KEY, QBITTORRENT_SAVE_PATH

Needs rclone, libtorrent 2.x and Docker.
"""

import datetime
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
from purge import (  # noqa: E402
    LOG_SAMPLE,
    PurgeWorkflow,
    check_list_year,
    check_qbittorrent,
    delete_files,
    delete_record,
    describe,
    fail_on,
    in_scopes,
    index_only_folders,
    keep_from_year,
    list_scopes,
    listing_scopes,
    load_state,
    read_listing,
    read_path_list,
    total_bytes,
    verify_list,
    write_text,
)
from workflow import (  # noqa: E402
    data_remote,
    fail,
    fmt_count,
    fmt_duration,
    ok,
    section,
    site_path_problem,
    warning,
)

STEP = "delete"


def main():
    started = time.monotonic()
    workflow = PurgeWorkflow()
    workflow.begin(STEP)
    remote = data_remote()
    today = datetime.datetime.now(datetime.timezone.utc).date()
    check_list_year(workflow.read_done("find")["summary"]["first_kept_year"], today)
    listed = read_reviewed_list(workflow)

    state = load_state(workflow, remote)
    section("qBittorrent")
    fail_on(check_qbittorrent(workflow.seed_dir, state.torrents), "qBittorrent isn't seeding every torrent cleanly")

    scopes = listing_scopes(listed)
    section("Verifying the list")
    before = list_scopes(remote, scopes)
    print(f"Listed the folders of the list afresh: {fmt_count(len(before))} files")
    records, gone = verify_list(listed, state.archived, before, workflow.seed_dir, keep_from_year(today))
    report_gone(gone)
    print(f"To delete: {describe(records)}, each in a torrent, unchanged, old enough and in SEED_DIR")
    if records:
        delete_files(remote, [r["path"] for r in records])

    section("Checking the site")
    after = list_scopes(remote, scopes)
    check_site(set(listed), set(before), set(after))
    stale = report_index_only_folders(workflow, site_after_delete(workflow, scopes, after), listed)

    deleted = [delete_record(path, state.archived[path]) for path in listed]
    write_text(os.path.join(workflow.purge_dir, "deleted.jsonl"), "".join(json.dumps(r) + "\n" for r in deleted))
    workflow.complete(
        STEP, {"deleted_files": len(deleted), "deleted_bytes": total_bytes(deleted), "index_only_folders": len(stale)}
    )
    print(f"Done in {fmt_duration(time.monotonic() - started)}")
    ok(f"Delete OK: {describe(deleted)} are no longer on the site")


def read_reviewed_list(workflow):
    """The paths in find/delete.txt, sorted. Fails if there are none, or one isn't a data file's path."""
    section("Reviewed list")
    list_path = os.path.join(workflow.purge_dir, "find", "delete.txt")
    if not os.path.isfile(list_path):
        fail(f"Not found: {list_path}")
    listed = sorted(read_path_list(list_path))
    fail_on([f"{p!r}: {site_path_problem(p)}" for p in listed if site_path_problem(p)], "Not paths of data files")
    if not listed:
        fail("The list is empty: nothing to delete")
    print(f"{fmt_count(len(listed))} paths in {list_path}")
    return listed


def site_after_delete(workflow, scopes, after):
    """
    The site's paths now, for the index-only check: the listing d01-find made outside the scopes (a folder above
    them can hold files only there), and the fresh listing inside them.
    """
    snapshot = read_listing(os.path.join(workflow.purge_dir, "find", "listing.jsonl.gz"))
    return [path for path in snapshot if not in_scopes(path, scopes)] + list(after)


def report_gone(gone):
    if gone:
        print(f"Already gone from the site (an earlier interrupted run?), skipped: {fmt_count(len(gone))}, e.g.")
        for path in gone[:LOG_SAMPLE]:
            print(f"  {path}")


def check_site(listed, before, after):
    """Fails unless every listed path is gone and every other path that was on the site before is still there."""
    fail_on(
        [f"{p}: vanished" for p in sorted(before - after - listed)],
        "Files that weren't on the list are gone from the site: restore them (NOTES.md \"Deletion\")",
    )
    fail_on(
        [f"{p}: still on the site" for p in sorted(listed & after)],
        "Not everything on the list was deleted: run d03-delete again, it deletes what's left",
    )
    others = len(before - listed)
    print(f"{fmt_count(len(listed))} listed files are gone, the other {fmt_count(others)} are still there")


def report_index_only_folders(workflow, after, listed):
    """Writes index-only-folders.txt and warns, if the delete left any. Returns the folders."""
    stale = index_only_folders(after, listed)
    if stale:
        write_text(os.path.join(workflow.purge_dir, "index-only-folders.txt"), "".join(f + "\n" for f in stale))
        warning(f"{fmt_count(len(stale))} folders hold only index files now: run DataIndex (README \"Purge\")")
        for folder in stale[:LOG_SAMPLE]:
            warning(f"  {folder}")
    return stale


if __name__ == "__main__":
    main()

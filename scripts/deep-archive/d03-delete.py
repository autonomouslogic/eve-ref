#!/usr/bin/env python3
"""
Step d03 of the purge: deletes the files in find/delete.txt from the site. **It doesn't ask first.**

1. Checks the torrents, SEED_DIR, qBittorrent and every path on the list again with fresh data. Any problem stops the
   step before the delete.
2. Deletes the files with rclone, after a dry run that must match the list exactly.
3. Lists the folders again. The listed files must be gone, and all other files must still be there.

If the delete fails part way, run it again. Files that are already gone are skipped.

Writes to PURGE_DIR:
    deleted.jsonl            the deleted files
    index-only-folders.txt   folders that now hold only index files (NOTES.md "Stale index files")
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
    The paths on the site after the delete. It uses the fresh listing for the folders on the list, and the listing from
    d01-find for the rest.
    """
    snapshot = read_listing(os.path.join(workflow.purge_dir, "find", "listing.jsonl.gz"))
    return [path for path in snapshot if not in_scopes(path, scopes)] + list(after)


def report_gone(gone):
    if gone:
        print(f"Already gone from the site (an earlier interrupted run?), skipped: {fmt_count(len(gone))}, e.g.")
        for path in gone[:LOG_SAMPLE]:
            print(f"  {path}")


def check_site(listed, before, after):
    """Fails unless every listed file is gone and every other file is still there."""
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
    """Writes index-only-folders.txt if there are any. Returns the folders."""
    stale = index_only_folders(after, listed)
    if stale:
        write_text(os.path.join(workflow.purge_dir, "index-only-folders.txt"), "".join(f + "\n" for f in stale))
        warning(f"{fmt_count(len(stale))} folders hold only index files now: run DataIndex (README \"Purge\")")
        for folder in stale[:LOG_SAMPLE]:
            warning(f"  {folder}")
    return stale


if __name__ == "__main__":
    main()

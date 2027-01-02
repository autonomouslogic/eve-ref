"""
Tests for the purge (lib/purge.py, d00 to d03).
"""

import contextlib
import datetime
import gzip
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import purge  # noqa: E402
from purge import (  # noqa: E402
    ArchivedFile,
    CHANGED,
    GONE,
    NO_SEED_COPY,
    NOT_ARCHIVED,
    PROTECTED,
    RECENT,
    blockers,
)
from workflow import data_remote, iso  # noqa: E402


def load_script(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "..", file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


preflight = load_script("d00_preflight", "d00-preflight.py")
find = load_script("d01_find", "d01-find.py")
delete = load_script("d03_delete", "d03-delete.py")

ID = "everef-eve-online-deep-archive-00"
OLD = int(datetime.datetime(2023, 5, 1, tzinfo=datetime.timezone.utc).timestamp())
LAST_YEAR = int(datetime.datetime(2025, 5, 1, tzinfo=datetime.timezone.utc).timestamp())
THIS_YEAR = int(datetime.datetime(2026, 5, 1, tzinfo=datetime.timezone.utc).timestamp())
FIRST_KEPT_YEAR = 2025

OLD_FILE = "market-orders/history/2023/2023-05-01/market-orders-2023-05-01_00-00-00.v3.csv.bz2"
OLD_FILE_2 = "public-contracts/history/2023/2023-05-01/public-contracts-2023-05-01_00-00-00.v2.dat.bz2"
LAST_YEAR_FILE = "market-orders/history/2025/2025-05-01/market-orders-2025-05-01_00-00-00.v3.csv.bz2"
THIS_YEAR_FILE = "market-orders/history/2026/2026-05-01/market-orders-2026-05-01_00-00-00.v3.csv.bz2"


def quietly(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return function(*args, **kwargs)


class Fixture(unittest.TestCase):
    """A SEED_DIR with the archived files, and a site listing that matches it."""

    FILES = {OLD_FILE: OLD, OLD_FILE_2: OLD, LAST_YEAR_FILE: LAST_YEAR, THIS_YEAR_FILE: THIS_YEAR}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.seed = os.path.join(self.temp.name, "seed")
        self.purge_dir = os.path.join(self.temp.name, "purge")
        os.makedirs(self.seed)
        os.makedirs(self.purge_dir)
        self.archived = {}
        self.site = {}
        for path, mtime in self.FILES.items():
            self.add_file(path, mtime)

    def add_file(self, path, mtime, content=b"0123456789"):
        full = os.path.join(self.seed, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(content)
        os.utime(full, (mtime, mtime))
        self.archived[path] = ArchivedFile(ID, len(content), mtime)
        self.site[path] = (len(content), mtime + 0.25)

    def blockers(self, path):
        return blockers(path, self.archived, self.site, lambda p: purge.seed_copy_stat(self.seed, p), FIRST_KEPT_YEAR)


class BlockersTest(Fixture):
    def test_old_unchanged_copied_file_may_go(self):
        self.assertEqual(self.blockers(OLD_FILE), [])

    def test_last_year_stays(self):
        self.assertEqual(self.blockers(LAST_YEAR_FILE), [RECENT])

    def test_this_year_stays(self):
        self.assertEqual(self.blockers(THIS_YEAR_FILE), [RECENT])

    def test_the_last_second_of_the_year_before_last_may_go(self):
        UTC = datetime.timezone.utc
        path = "x/boundary.json"
        self.add_file(path, int(datetime.datetime(2024, 12, 31, 23, 59, 59, tzinfo=UTC).timestamp()))
        self.assertEqual(self.blockers(path), [])

    def test_the_first_second_of_last_year_stays(self):
        UTC = datetime.timezone.utc
        path = "x/boundary.json"
        self.add_file(path, int(datetime.datetime(2025, 1, 1, tzinfo=UTC).timestamp()))
        self.assertEqual(self.blockers(path), [RECENT])

    def test_a_year_in_the_name_dates_an_old_upload_old(self):
        path = "ccp/other/backfill-2019.zip"
        self.add_file(path, THIS_YEAR)
        self.assertEqual(self.blockers(path), [])

    def test_a_date_in_the_name_never_makes_an_old_file_recent(self):
        path = "x/report-2026-01-01.json"
        self.add_file(path, OLD)
        self.assertEqual(self.blockers(path), [])

    def test_not_in_a_torrent(self):
        self.site["a/b.json"] = (1, OLD)
        self.assertEqual(self.blockers("a/b.json"), [NOT_ARCHIVED])

    def test_gone_from_the_site(self):
        del self.site[OLD_FILE]
        self.assertEqual(self.blockers(OLD_FILE), [GONE])

    def test_other_size_on_the_site(self):
        self.site[OLD_FILE] = (11, OLD)
        self.assertEqual(self.blockers(OLD_FILE), [CHANGED])

    def test_other_modification_time_on_the_site(self):
        self.site[OLD_FILE] = (10, OLD + 1)
        self.assertEqual(self.blockers(OLD_FILE), [CHANGED])

    def test_no_copy_in_seed_dir(self):
        os.remove(os.path.join(self.seed, *OLD_FILE.split("/")))
        self.assertEqual(self.blockers(OLD_FILE), [NO_SEED_COPY])

    def test_other_size_in_seed_dir(self):
        with open(os.path.join(self.seed, *OLD_FILE.split("/")), "wb") as f:
            f.write(b"short")
        os.utime(os.path.join(self.seed, *OLD_FILE.split("/")), (OLD, OLD))
        self.assertEqual(self.blockers(OLD_FILE), [NO_SEED_COPY])

    def test_other_modification_time_in_seed_dir(self):
        os.utime(os.path.join(self.seed, *OLD_FILE.split("/")), (OLD + 5, OLD + 5))
        self.assertEqual(self.blockers(OLD_FILE), [NO_SEED_COPY])

    def test_symlink_in_seed_dir_isnt_a_copy(self):
        full = os.path.join(self.seed, *OLD_FILE.split("/"))
        target = os.path.join(self.temp.name, "elsewhere")
        os.rename(full, target)
        os.symlink(target, full)
        self.assertEqual(self.blockers(OLD_FILE), [NO_SEED_COPY])

    def test_never_purged_paths(self):
        for path in ("ccp/csm/2019/csm.pdf", "ccp/mer/2019-01/mer.zip", "market-history/2019/2019-01-01/x.csv.bz2",
                     "killmails/2019/2019-01-01/k.tar.bz2"):
            self.add_file(path, OLD)
            self.assertEqual(self.blockers(path), [PROTECTED], path)

    def test_ccp_next_to_csm_and_mer_isnt_protected(self):
        path = "ccp/sde/sde-2019.zip"
        self.add_file(path, OLD)
        self.assertEqual(self.blockers(path), [])

    def test_index_files_and_deep_archive_are_never_deletable(self):
        for path in ("market-orders/index.json", "deep-archive/x.torrent", "index.json"):
            self.add_file(path, OLD)
            self.assertNotEqual(self.blockers(path), [], path)

    def test_seed_dir_isnt_looked_at_for_files_that_stay_anyway(self):
        calls = []
        blockers(LAST_YEAR_FILE, self.archived, self.site, lambda p: calls.append(p), FIRST_KEPT_YEAR)
        self.assertEqual(calls, [])


class PlanTest(Fixture):
    def plan(self):
        return purge.plan_purge(self.archived, self.site, self.seed, FIRST_KEPT_YEAR)

    def test_deletes_only_the_old_files(self):
        plan = self.plan()
        self.assertEqual([r["path"] for r in plan.delete], sorted([OLD_FILE, OLD_FILE_2]))
        self.assertEqual(sorted(plan.stays[RECENT]), sorted([LAST_YEAR_FILE, THIS_YEAR_FILE]))

    def test_records(self):
        record = self.plan().delete[0]
        self.assertEqual(
            record,
            {
                "path": OLD_FILE,
                "size": 10,
                "last_modified": iso(OLD),
                "date": "2023-05-01",
                "dated_by": "modified",
                "torrent_id": ID,
            },
        )

    def test_gone_and_changed_are_reported_not_deleted(self):
        del self.site[OLD_FILE]
        self.site[OLD_FILE_2] = (99, OLD)
        plan = self.plan()
        self.assertEqual((plan.delete, plan.gone, plan.stays[CHANGED]), ([], [OLD_FILE], [OLD_FILE_2]))

    def test_site_files_in_no_torrent_are_never_considered(self):
        self.site["fuzzwork/ordersets/2019/x.csv.gz"] = (5, OLD)
        paths = [r["path"] for r in self.plan().delete]
        self.assertNotIn("fuzzwork/ordersets/2019/x.csv.gz", paths)


class VerifyListTest(Fixture):
    def verify(self, paths):
        return quietly(purge.verify_list, paths, self.archived, self.site, self.seed, FIRST_KEPT_YEAR)

    def test_a_good_list(self):
        records, gone = self.verify([OLD_FILE, OLD_FILE_2])
        self.assertEqual(([r["path"] for r in records], gone), ([OLD_FILE, OLD_FILE_2], []))

    def test_a_trimmed_list_is_fine(self):
        records, _ = self.verify([OLD_FILE])
        self.assertEqual([r["path"] for r in records], [OLD_FILE])

    def test_gone_paths_are_dropped(self):
        del self.site[OLD_FILE_2]
        records, gone = self.verify([OLD_FILE, OLD_FILE_2])
        self.assertEqual(([r["path"] for r in records], gone), ([OLD_FILE], [OLD_FILE_2]))

    def test_a_recent_file_on_the_list_fails_everything(self):
        with self.assertRaises(SystemExit):
            self.verify([OLD_FILE, LAST_YEAR_FILE])

    def test_a_path_in_no_torrent_fails(self):
        self.site["a/b.json"] = (1, OLD)
        with self.assertRaises(SystemExit):
            self.verify(["a/b.json"])

    def test_a_changed_file_fails(self):
        self.site[OLD_FILE] = (10, OLD + 60)
        with self.assertRaises(SystemExit):
            self.verify([OLD_FILE])

    def test_a_missing_seed_copy_fails(self):
        os.remove(os.path.join(self.seed, *OLD_FILE.split("/")))
        with self.assertRaises(SystemExit):
            self.verify([OLD_FILE])

    def test_a_path_in_no_torrent_and_off_the_site_still_fails(self):
        with self.assertRaises(SystemExit):
            self.verify(["never/archived.json"])


class ListYearTest(unittest.TestCase):
    def test_same_year_is_fine(self):
        purge.check_list_year(2025, datetime.date(2026, 12, 31))

    def test_the_new_year_needs_a_new_list(self):
        with self.assertRaises(SystemExit):
            quietly(purge.check_list_year, 2025, datetime.date(2027, 1, 1))

    def test_a_list_keeping_fewer_years_than_the_rule_fails(self):
        with self.assertRaises(SystemExit):
            quietly(purge.check_list_year, 2027, datetime.date(2027, 1, 1))

    def test_first_kept_year(self):
        self.assertEqual(purge.keep_from_year(datetime.date(2026, 1, 1)), 2025)
        self.assertEqual(purge.keep_from_year(datetime.date(2026, 12, 31)), 2025)


class ArchivedDataFilesTest(unittest.TestCase):
    def torrents(self, **by_id):
        return {tid: {"files": files, "v1_hash": "0" * 40} for tid, files in by_id.items()}

    def test_root_files_are_left_out(self):
        files = {OLD_FILE: (10, OLD), f"{ID}-README.md": (5, OLD), f"{ID}.sha256": (5, OLD),
                 f"{ID}-index.tar.xz": (5, OLD)}
        archived, problems = purge.archived_data_files(self.torrents(**{ID: files}))
        self.assertEqual((list(archived), problems), ([OLD_FILE], []))
        self.assertEqual(archived[OLD_FILE], ArchivedFile(ID, 10, OLD))

    def test_odd_paths_are_problems(self):
        files = {"index.json": (1, OLD), "a/index.json": (1, OLD), "deep-archive/x.txt": (1, OLD), "../x/y": (1, OLD)}
        archived, problems = purge.archived_data_files(self.torrents(**{ID: files}))
        self.assertEqual((archived, len(problems)), ({}, 4))

    def test_a_path_in_two_torrents_is_a_problem(self):
        other = "everef-eve-online-deep-archive-01"
        archived, problems = purge.archived_data_files(
            self.torrents(**{ID: {OLD_FILE: (10, OLD)}, other: {OLD_FILE: (10, OLD)}})
        )
        self.assertEqual(len(problems), 1)
        self.assertIn(OLD_FILE, problems[0])


class DryRunLogTest(unittest.TestCase):
    def test_reads_the_skipped_deletes(self):
        text = "\n".join(
            [
                json.dumps({"level": "notice", "msg": "Skipped delete as --dry-run is set", "object": "a/b.txt",
                            "skipped": "delete"}),
                json.dumps({"level": "notice", "msg": "Not deleting anything else"}),
                json.dumps({"level": "error", "msg": "Couldn't delete", "object": "a/c.txt"}),
                "not json",
            ]
        )
        paths, messages = purge.parse_dry_run_log(text)
        self.assertEqual(paths, {"a/b.txt"})
        self.assertEqual(messages, ["Not deleting anything else", "a/c.txt: Couldn't delete", "not json"])


class CheckDryRunTest(unittest.TestCase):
    def run_with(self, would, returncode=0):
        stderr = "\n".join(json.dumps({"msg": "x", "object": p, "skipped": "delete"}) for p in would)
        result = type("R", (), {"stderr": stderr, "returncode": returncode})()
        with patch.object(purge.subprocess, "run", return_value=result) as run:
            quietly(purge.check_dry_run, "everef:bucket", "list.txt", ["a/1", "a/2"])
        return run

    def test_exact_match(self):
        run = self.run_with(["a/1", "a/2"])
        self.assertIn("--dry-run", run.call_args[0][0])

    def test_a_folder_listed_twice_still_matches(self):
        run = self.run_with(["a/1", "a/2", "a/1", "a/2"])
        self.assertNotIn("--max-delete", run.call_args[0][0])

    def test_extra_file_fails(self):
        with self.assertRaises(SystemExit):
            self.run_with(["a/1", "a/2", "a/3"])

    def test_missing_file_fails(self):
        with self.assertRaises(SystemExit):
            self.run_with(["a/1"])

    def test_rclone_error_fails(self):
        with self.assertRaises(SystemExit):
            self.run_with(["a/1", "a/2"], returncode=1)


class IndexOnlyFoldersTest(unittest.TestCase):
    def test_finds_touched_folders_left_with_only_index_files(self):
        site = [
            "a/2020/index.json",
            "a/2020/index.html",
            "a/index.json",
            "b/2020/index.json",
            "b/2021/x.json",
            "b/index.json",
            "deep-archive/index.json",
            "index.json",
        ]
        deleted = {"a/2020/x.json", "b/2020/x.json", "deep-archive/y.txt"}
        self.assertEqual(purge.index_only_folders(site, deleted), ["a", "a/2020", "b/2020"])

    def test_untouched_folders_are_left_alone(self):
        self.assertEqual(purge.index_only_folders(["c/index.json", "index.json"], {"a/x.json"}), [])

    def test_never_the_site_root(self):
        self.assertEqual(purge.index_only_folders(["index.json"], {"x.json"}), [])


class PublishedProblemsTest(unittest.TestCase):
    PATHS = ["a/1", "a/2"]

    def problems(self, published=b"t", listing="a/1\na/2\n"):
        return purge.published_problems(ID, b"t", published, listing, self.PATHS)

    def test_matching(self):
        self.assertEqual(self.problems(), [])

    def test_different_torrent(self):
        self.assertEqual(len(self.problems(published=b"other")), 1)

    def test_unpublished(self):
        self.assertEqual(len(purge.published_problems(ID, b"t", None, None, self.PATHS)), 2)

    def test_list_with_extra_and_missing_paths(self):
        problems = self.problems(listing="a/1\na/3\n")
        self.assertEqual(len(problems), 1)
        self.assertIn("1 extra, 1 missing", problems[0])


class StepsTest(unittest.TestCase):
    def test_every_script_is_a_scripted_step_and_back(self):
        names = [n for n in os.listdir(os.path.join(HERE, "..")) if re.match(r"^d\d\d-.*\.py$", n)]
        scripted = {purge.purge_step_name(s) + ".py" for s in purge.PURGE_STEPS if s not in purge.PURGE_MANUAL_STEPS}
        self.assertEqual(set(names), scripted)

    def test_numbers(self):
        self.assertEqual(
            [purge.purge_step_name(s) for s in purge.PURGE_STEPS],
            ["d00-preflight", "d01-find", "d02-review", "d03-delete"],
        )

    def test_review_is_manual_and_delete_follows_find(self):
        self.assertEqual(purge.previous_purge_step("delete"), "find")
        self.assertEqual(purge.previous_purge_step("preflight"), None)


class PurgeWorkflowTest(Fixture):
    def workflow(self):
        env = {"PURGE_DIR": self.purge_dir, "SEED_DIR": self.seed, "TORRENTS_ENV": os.path.join(self.temp.name, "none")}
        with patch.dict(os.environ, env):
            return purge.PurgeWorkflow()

    def begin(self, workflow, step):
        with patch.object(purge, "lock"), patch.object(purge, "start_log"), patch.object(purge, "print_env_overrides"):
            workflow.begin(step)

    def test_a_step_needs_the_previous_one(self):
        with self.assertRaises(SystemExit):
            quietly(self.begin, self.workflow(), "find")

    def test_a_step_that_completed_wont_rerun(self):
        workflow = self.workflow()
        workflow.complete("preflight", {})
        with self.assertRaises(SystemExit):
            quietly(self.begin, workflow, "preflight")

    def test_the_next_step_runs_after_the_previous(self):
        workflow = self.workflow()
        workflow.complete("preflight", {})
        self.begin(workflow, "find")

    def test_delete_needs_find_not_the_manual_review(self):
        workflow = self.workflow()
        workflow.complete("preflight", {})
        workflow.complete("find", {})
        self.begin(workflow, "delete")

    def test_manual_steps_cant_begin(self):
        with self.assertRaises(ValueError):
            self.begin(self.workflow(), "review")

    def test_seed_dir_must_be_separate(self):
        env = {"PURGE_DIR": os.path.join(self.seed, "purge"), "SEED_DIR": self.seed}
        os.makedirs(env["PURGE_DIR"])
        with patch.dict(os.environ, env), self.assertRaises(SystemExit):
            quietly(purge.PurgeWorkflow)


class RunTest(Fixture):
    """Runs d01-find and d03-delete against a fake site. rclone, qBittorrent and the torrents are patched."""

    def setUp(self):
        super().setUp()
        self.env = {
            "PURGE_DIR": self.purge_dir,
            "SEED_DIR": self.seed,
            "DATA_BUCKET": "bucket",
            "TORRENTS_ENV": os.path.join(self.temp.name, "none"),
        }
        self.deleted = []
        self.listings = []
        self.vanish_on_delete = set()
        self.dry_run_extra = []
        self.dry_run_code = 0
        self.delete_fails_for = set()
        self.qbittorrent_problems = []
        self.archived_problems = []
        for p in (
            patch.dict(os.environ, self.env),
            patch.object(purge, "lock"),
            patch.object(purge, "print_env_overrides"),
            patch.object(purge, "start_log"),
            patch.object(purge.seed_dir, "quick_check", self._quick_check),
            patch.object(purge, "check_published", lambda *a: []),
            patch.object(purge, "lsjson", self._lsjson),
            patch.object(purge.subprocess, "run", self._dry_run),
            patch.object(purge, "rclone_run", self._rclone_run),
            patch.object(delete, "check_qbittorrent", lambda *a: self.qbittorrent_problems),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _quick_check(self, seed, torrents_dir):
        return {ID: {"files": {}, "v1_hash": "0" * 40}}, {}, []

    def _lsjson(self, remote, recursive=False):
        folder = remote[len(data_remote()) :].strip("/")
        self.listings.append((folder, recursive))
        prefix = f"{folder}/" if folder else ""
        for path, (size, mtime) in sorted(self.site.items()):
            if not path.startswith(prefix):
                continue
            rest = path[len(prefix) :]
            if recursive or "/" not in rest:
                yield rest, size, mtime

    def _listed(self, args):
        return purge.read_path_list(args[args.index("--files-from-raw") + 1])

    def _dry_run(self, args, **kwargs):
        self.assertIn("--dry-run", args)
        would = self._listed(args) + self.dry_run_extra
        stderr = "\n".join(json.dumps({"msg": "x", "object": p, "skipped": "delete"}) for p in would)
        return type("R", (), {"stderr": stderr, "returncode": self.dry_run_code})()

    def _rclone_run(self, *args, check=True):
        self.assertEqual(args[0], "delete")
        listed = self._listed(args)
        self.assertEqual(args[args.index("--max-delete") + 1], str(len(listed)))
        for path in listed:
            if path not in self.delete_fails_for:
                self.deleted.append(path)
                del self.site[path]
        for path in self.vanish_on_delete:
            self.site.pop(path, None)
        return 1 if self.delete_fails_for else 0

    def run_step(self, module):
        with patch.object(purge, "archived_data_files", lambda torrents: (self.archived, self.archived_problems)):
            quietly(module.main)

    def assert_delete_refuses(self):
        with self.assertRaises(SystemExit):
            self.run_step(delete)
        self.assertEqual(self.deleted, [])
        self.assertIsNone(purge.PurgeWorkflow().read_done("delete"))

    def fake_today(self, *modules):
        class FakeDatetime(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.datetime(2026, 11, 14, 12, 0, tzinfo=tz)

        for module in modules:
            patcher = patch.object(module.datetime, "datetime", FakeDatetime)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_find(self):
        self.fake_today(find)
        workflow = purge.PurgeWorkflow()
        workflow.complete("preflight", {})
        self.run_step(find)
        return workflow

    def read(self, *parts):
        with open(os.path.join(self.purge_dir, *parts), encoding="utf-8") as f:
            return f.read()

    def test_find_lists_only_old_files_and_writes_the_report(self):
        workflow = self.run_find()
        self.assertEqual(self.read("find", "delete.txt").split(), sorted([OLD_FILE, OLD_FILE_2]))
        self.assertEqual(workflow.read_done("find")["summary"]["first_kept_year"], 2025)
        self.assertIn("this or the previous year: 2 files", self.read("find", "report.txt"))
        self.assertEqual(self.deleted, [])

    def test_find_fails_when_seed_dir_lacks_an_old_file(self):
        os.remove(os.path.join(self.seed, *OLD_FILE.split("/")))
        self.fake_today(find)
        purge.PurgeWorkflow().complete("preflight", {})
        with self.assertRaises(SystemExit):
            self.run_step(find)
        self.assertFalse(os.path.exists(os.path.join(self.purge_dir, "find")))

    def test_find_fails_with_nothing_to_purge(self):
        for path in (OLD_FILE, OLD_FILE_2):
            del self.site[path]
        self.fake_today(find)
        purge.PurgeWorkflow().complete("preflight", {})
        with self.assertRaises(SystemExit):
            self.run_step(find)

    def write_list(self, *paths):
        with open(os.path.join(self.purge_dir, "find", "delete.txt"), "w", encoding="utf-8") as f:
            f.writelines(p + "\n" for p in paths)

    def test_delete(self):
        workflow = self.run_find()
        self.fake_today(delete)
        self.run_step(delete)
        self.assertEqual(sorted(self.deleted), sorted([OLD_FILE, OLD_FILE_2]))
        self.assertEqual(sorted(self.site), sorted([LAST_YEAR_FILE, THIS_YEAR_FILE]))
        self.assertEqual(workflow.read_done("delete")["summary"]["deleted_files"], 2)
        self.assertEqual(len(self.read("deleted.jsonl").splitlines()), 2)

    def test_a_list_with_a_duplicate_or_blank_line_is_refused(self):
        self.run_find()
        self.fake_today(delete)
        for paths in ((OLD_FILE, OLD_FILE), (OLD_FILE, "")):
            with self.subTest(paths):
                self.write_list(*paths)
                self.assert_delete_refuses()

    def test_delete_never_asks(self):
        self.run_find()
        self.fake_today(delete)
        with patch("builtins.input", side_effect=AssertionError):
            self.run_step(delete)

    def test_a_trimmed_review_list_is_all_that_goes(self):
        self.run_find()
        self.write_list(OLD_FILE)
        self.fake_today(delete)
        self.run_step(delete)
        self.assertEqual(self.deleted, [OLD_FILE])

    def test_one_bad_path_on_the_list_stops_everything(self):
        self.run_find()
        self.fake_today(delete)
        self.site["market-orders/history/2023/index.json"] = (10, OLD)
        self.site["killmails/2010/killmails-2010-01-01.tar.bz2"] = (10, OLD)
        for bad in (
            LAST_YEAR_FILE,
            THIS_YEAR_FILE,
            "killmails/2010/killmails-2010-01-01.tar.bz2",
            "market-orders/history/2023/index.json",
            "market-orders/history/2023",
            "market-orders/**",
        ):
            with self.subTest(bad):
                self.write_list(OLD_FILE, bad)
                self.assert_delete_refuses()

    def test_an_empty_list_fails(self):
        self.run_find()
        self.write_list()
        self.fake_today(delete)
        self.assert_delete_refuses()

    def test_the_new_year_stops_the_delete(self):
        self.run_find()

        class NewYear(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.datetime(2027, 1, 1, tzinfo=tz)

        with patch.object(delete.datetime, "datetime", NewYear):
            self.assert_delete_refuses()

    def test_a_file_changed_since_find_stops_the_delete(self):
        self.run_find()
        self.fake_today(delete)
        self.site[OLD_FILE] = (10, OLD + 100)
        self.assert_delete_refuses()

    def test_a_seed_copy_gone_since_find_stops_the_delete(self):
        self.run_find()
        self.fake_today(delete)
        os.remove(os.path.join(self.seed, *OLD_FILE.split("/")))
        self.assert_delete_refuses()

    def test_an_unsafe_path_in_a_torrent_stops_the_delete(self):
        self.run_find()
        self.fake_today(delete)
        self.archived_problems = ["t: '../x': bad"]
        self.assert_delete_refuses()

    def test_qbittorrent_not_seeding_stops_the_delete(self):
        self.run_find()
        self.fake_today(delete)
        self.qbittorrent_problems = ["not in qBittorrent"]
        self.assert_delete_refuses()

    def test_a_dry_run_error_stops_the_delete(self):
        self.run_find()
        self.fake_today(delete)
        self.dry_run_code = 7
        self.assert_delete_refuses()

    def test_a_dry_run_that_would_delete_more_stops_the_delete(self):
        self.run_find()
        self.fake_today(delete)
        self.dry_run_extra = [LAST_YEAR_FILE]
        self.assert_delete_refuses()

    def test_an_interrupted_delete_is_finished_by_a_rerun(self):
        workflow = self.run_find()
        self.fake_today(delete)
        self.delete_fails_for = {OLD_FILE}
        with self.assertRaises(SystemExit):
            self.run_step(delete)
        self.assertEqual(self.deleted, [OLD_FILE_2])
        self.assertIsNone(workflow.read_done("delete"))
        self.delete_fails_for = set()
        self.run_step(delete)
        self.assertEqual(self.deleted, [OLD_FILE_2, OLD_FILE])
        self.assertEqual(workflow.read_done("delete")["summary"]["deleted_files"], 2)
        self.assertEqual(len(self.read("deleted.jsonl").splitlines()), 2)

    def test_rclone_never_gets_an_empty_list(self):
        workflow = self.run_find()
        self.fake_today(delete)
        for path in (OLD_FILE, OLD_FILE_2):
            del self.site[path]
        with patch.object(delete, "delete_files", side_effect=AssertionError):
            self.run_step(delete)
        self.assertEqual(workflow.read_done("delete")["summary"]["deleted_files"], 2)

    def test_only_find_lists_the_whole_site(self):
        self.run_find()
        self.assertIn(("", True), self.listings)
        self.listings.clear()
        self.fake_today(delete)
        self.run_step(delete)
        self.assertEqual(
            set(self.listings), {("market-orders/history/2023", True), ("public-contracts/history/2023", True)}
        )

    def test_an_unlisted_file_vanishing_from_a_listed_folder_fails(self):
        workflow = self.run_find()
        unlisted = "market-orders/history/2023/2023-05-01/unlisted.csv"
        self.site[unlisted] = (5, OLD)
        self.vanish_on_delete = {unlisted}
        self.fake_today(delete)
        with self.assertRaises(SystemExit):
            self.run_step(delete)
        self.assertIsNone(workflow.read_done("delete"))


class SeedCopyStatTest(unittest.TestCase):
    def test_only_a_regular_file_counts(self):
        with tempfile.TemporaryDirectory() as seed:
            os.makedirs(os.path.join(seed, "a", "folder"))
            with open(os.path.join(seed, "a", "file"), "wb") as f:
                f.write(b"0123456789")
            os.utime(os.path.join(seed, "a", "file"), (OLD, OLD))
            os.symlink("file", os.path.join(seed, "a", "link"))
            stats = {name: purge.seed_copy_stat(seed, f"a/{name}") for name in ("file", "folder", "link", "missing")}
        self.assertEqual(stats, {"file": (10, OLD), "folder": None, "link": None, "missing": None})


class ListingScopesTest(unittest.TestCase):
    def test_a_year_folder_is_listed_recursively(self):
        self.assertEqual(
            purge.listing_scopes(["market-orders/history/2023/2023-05-01/x.csv.bz2"]),
            [("market-orders/history/2023", True)],
        )

    def test_a_path_without_a_year_folder_lists_its_parent_alone(self):
        self.assertEqual(
            purge.listing_scopes(["system-jumps/history/rollup.csv.bz2"]), [("system-jumps/history", False)]
        )

    def test_each_folder_once(self):
        self.assertEqual(
            purge.listing_scopes(["a/2023/x/1.json", "a/2023/2023-01-01/2.json", "a/2023/z.json"]),
            [("a/2023", True)],
        )

    def test_a_year_folder_and_its_parent_are_both_listed(self):
        self.assertEqual(
            purge.listing_scopes(["b/backfills/x.json", "b/backfills/2020/y.json"]),
            [("b/backfills", False), ("b/backfills/2020", True)],
        )

    def test_in_scopes(self):
        scopes = [("a/2023", True), ("b/backfills", False)]
        self.assertTrue(purge.in_scopes("a/2023/x/y.json", scopes))
        self.assertTrue(purge.in_scopes("b/backfills/x.json", scopes))
        self.assertFalse(purge.in_scopes("b/backfills/2020/y.json", scopes))
        self.assertFalse(purge.in_scopes("a/2024/y.json", scopes))


class AfterDeleteTest(unittest.TestCase):
    def test_the_site_outside_the_scopes_comes_from_the_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            os.makedirs(os.path.join(temp, "find"))
            with gzip.open(os.path.join(temp, "find", "listing.jsonl.gz"), "wt", encoding="utf-8") as f:
                for path in ["a/2020/x.json", "a/2020/index.json", "a/index.json", "a/sub/y.json", "a/sub/index.json"]:
                    f.write(json.dumps({"path": path, "size": 1, "last_modified": iso(OLD)}) + "\n")
            workflow = types.SimpleNamespace(purge_dir=temp)
            paths = delete.site_after_delete(workflow, [("a/2020", True)], ["a/2020/index.json"])
        self.assertEqual(purge.index_only_folders(paths, ["a/2020/x.json"]), ["a/2020"])


class CheckSiteTest(unittest.TestCase):
    def test_only_the_listed_files_are_gone(self):
        quietly(delete.check_site, {"a/1"}, {"a/1", "a/2"}, {"a/2", "a/new"})

    def test_an_unlisted_file_gone_fails(self):
        with self.assertRaises(SystemExit):
            quietly(delete.check_site, {"a/1"}, {"a/1", "a/2"}, set())

    def test_a_listed_file_left_fails(self):
        with self.assertRaises(SystemExit):
            quietly(delete.check_site, {"a/1"}, {"a/1", "a/2"}, {"a/1", "a/2"})


@unittest.skipUnless(shutil.which("rclone"), "rclone isn't installed")
class RealRcloneTest(unittest.TestCase):
    """Runs delete_files with a real rclone on a local folder."""

    LISTED = ["a/old.zip", "a/[x]*.zip", "a/# {y}.zip", "b/sp ace?.zip"]
    OTHERS = ["a/old.zip.extra", "a/xy.zip", "a/index.json", "b/sp aceZ.zip", "b/new.zip", "index.html"]

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = temp.name
        for path in self.LISTED + self.OTHERS:
            full = os.path.join(self.site, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write("x")
        env = patch.dict(os.environ, {"RCLONE_CONFIG": "/dev/null", "RCLONE_CONFIG_EVEREF_TYPE": "local"})
        env.start()
        self.addCleanup(env.stop)

    def left(self):
        return sorted(path for path, _size, _mtime in purge.lsjson(f"everef:{self.site}", recursive=True))

    def test_deletes_exactly_the_list(self):
        quietly(purge.delete_files, f"everef:{self.site}", self.LISTED)
        self.assertEqual(self.left(), sorted(self.OTHERS))

    def test_a_listed_file_rclone_cant_find_stops_it(self):
        with self.assertRaises(SystemExit):
            quietly(purge.delete_files, f"everef:{self.site}", self.LISTED + ["a/missing.zip"])
        self.assertEqual(self.left(), sorted(self.LISTED + self.OTHERS))


if __name__ == "__main__":
    unittest.main()

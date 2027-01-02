"""
Runs whole steps, from an empty SEED_DIR to a purged site, with the stand-ins in fakes.py. They need libtorrent and
rclone.
"""

import bz2
import datetime
import json
import os
import unittest
from unittest.mock import patch

from fakes import CAN_RUN_STEPS, FakeSite, StepsTestCase, load_script, workflow

if not CAN_RUN_STEPS:
    raise unittest.SkipTest("libtorrent or rclone isn't installed")

preflight = load_script("00-preflight.py")
find = load_script("01-find.py")
load = load_script("03-load.py")
make_torrent = load_script("05-make-torrent.py")
seed = load_script("07-seed.py")
check_seed = load_script("08-check-seed.py")
publish = load_script("09-publish.py")
check_seed_dir = load_script("check-seed-dir.py")
purge_preflight = load_script("d00-preflight.py")
purge_find = load_script("d01-find.py")
purge_delete = load_script("d03-delete.py")

ID_0 = "everef-eve-online-deep-archive-00"
ID_1 = "everef-eve-online-deep-archive-01"
FEED = "deep-archive/everef-eve-online-deep-archive.xml"
LAST_YEAR = datetime.datetime.now(datetime.timezone.utc).year - 1

ORDERS = "market-orders/history/2019/2019-01-01/market-orders-2019-01-01_00-00-00.v3.csv.bz2"
SPECIAL = "ccp/other/# [x] {y}*?.zip"
CSM = "ccp/csm/2019/minutes.pdf"
CONTRACTS = "public-contracts/history/2019/2019-06-01/public-contracts-2019-06-01_00-00-00.v2.tar.bz2"
ROLLUP = "structures/history/structures-2019.tar.xz"
RECENT = f"market-orders/history/{LAST_YEAR}/{LAST_YEAR}-06-01/market-orders-{LAST_YEAR}-06-01_00-00-00.v3.csv.bz2"
TORRENT_0 = sorted([ORDERS, SPECIAL, CSM])
TORRENT_1 = sorted([CONTRACTS, ROLLUP, RECENT])
NEVER_ARCHIVED = [
    "market-history/2019/market-history-2019-01-01.csv.bz2",
    "killmails/2019/killmails-2019-01-01.tar.bz2",
    "structures/history/2019/2019-01-01/structures-2019-01-01_00-00-00.v2.json.bz2",
    "market-orders/market-orders-latest.v3.csv.bz2",
    "robots.txt",
]


def day(year, month, day):
    return datetime.datetime(year, month, day, 12, tzinfo=datetime.timezone.utc)


class WorkflowTestCase(StepsTestCase):
    def setUp(self):
        super().setUp()
        self.site = FakeSite(self.bucket)
        self.addCleanup(self.site.close)
        working_trackers = lambda trackers: [(url, True, None) for url in trackers]  # noqa: E731
        self.start(patch.object(preflight, "check_tracker_connectivity", working_trackers))
        for module, name, value in (
            (preflight, "MAX_BYTES", 3000),
            (find, "MAX_BYTES", 3000),
            (find, "MIN_BYTES", 3000),
            (find, "PIECE_SIZE", 16 * 1024),
            (make_torrent, "PIECE_SIZE", 16 * 1024),
            (publish, "DATA_BASE_URL", self.site.url + "/"),
            (publish, "CHECK_TIMEOUT", 0),
            (publish, "CHECK_INTERVAL", 0),
        ):
            self.start(patch.object(module, name, value))
        self.put(ORDERS, day(2019, 1, 1), bz2.compress(os.urandom(1000)))
        self.put(SPECIAL, day(2019, 1, 2))
        self.put(CSM, day(2019, 1, 2))
        self.put(CONTRACTS, day(2019, 6, 1), bz2.compress(os.urandom(1000)))
        self.put(ROLLUP, day(2020, 1, 1))
        self.put(RECENT, day(LAST_YEAR, 6, 1), bz2.compress(os.urandom(1000)))
        for path in NEVER_ARCHIVED:
            self.put(path, day(2019, 1, 1))
        self.run_data_index()

    def sign(self, script):
        code, output = self.run_script(script)
        self.assertEqual(code, 0, output)

    def run_until_seed(self):
        self.run_step(preflight)
        self.run_step(find)
        self.run_step(load)
        self.sign("04-sign-sha256.sh")
        self.run_step(make_torrent)
        self.sign("06-sign-torrent.sh")

    def run_workflow(self, scratch):
        self.write_settings(SCRATCH_DIR=os.path.join(self.root, scratch))
        self.run_until_seed()
        self.run_step(seed)
        self.run_step(check_seed)
        return self.run_step(publish)

    def read(self, *parts):
        with open(os.path.join(self.root, *parts), encoding="utf-8") as f:
            return f.read()

    def assert_completed(self, scratch, step, completed=True):
        self.assertEqual(os.path.exists(os.path.join(self.root, scratch, f"{step}.done")), completed, step)


class WholeWorkflowTest(WorkflowTestCase):
    def test_two_torrents_and_a_purge(self):
        before = self.files_in(self.bucket)
        output = self.run_workflow("scratch-0")
        self.assertIn(f"Publish OK for {ID_0}", output)
        self.assertEqual(self.read("bucket", "deep-archive", f"{ID_0}.txt").splitlines(), TORRENT_0)

        self.run_data_index()
        self.run_workflow("scratch-1")
        self.assertEqual(self.read("bucket", "deep-archive", f"{ID_1}.txt").splitlines(), TORRENT_1)
        feed = self.read("bucket", *FEED.split("/"))
        self.assertLess(feed.index(f"<title>{ID_1}</title>"), feed.index(f"<title>{ID_0}</title>"))

        seeded = self.files_in(self.seed)
        for path in TORRENT_0 + TORRENT_1:
            self.assertEqual(seeded[path], before[path], path)
        self.assertEqual([path for path in seeded if path.startswith(".staging")], [])
        self.assertIn("2 torrents", self.run_step(check_seed_dir, "--full"))

        self.run_data_index()
        site = self.files_in(self.bucket)
        self.run_step(purge_preflight)
        self.run_step(purge_find)
        to_delete = sorted([ORDERS, SPECIAL, CONTRACTS, ROLLUP])
        self.assertEqual(self.read("purge", "find", "delete.txt").splitlines(), to_delete)
        self.assertEqual(self.files_in(self.bucket), site)

        self.run_step(purge_delete)
        for path in to_delete:
            del site[path]
        self.assertEqual(self.files_in(self.bucket), site)
        self.assertEqual(self.files_in(self.seed), seeded)
        # market-orders/history and structures/history still have other files.
        self.assertEqual(
            self.read("purge", "index-only-folders.txt").splitlines(),
            [
                "ccp/other",
                "market-orders/history/2019",
                "market-orders/history/2019/2019-01-01",
                "public-contracts",
                "public-contracts/history",
                "public-contracts/history/2019",
                "public-contracts/history/2019/2019-06-01",
            ],
        )
        left_over = [name for name in os.listdir(self.purge) if name.endswith((".tmp", ".torrent"))]
        self.assertEqual(left_over, [])
        self.assertIn("2 torrents", self.run_step(check_seed_dir, "--full"))
        self.assertEqual({t["progress"] for t in self.qbittorrent.torrents.values()}, {1})

    def test_the_torrent_holds_what_the_readme_promises(self):
        self.run_until_seed()
        staged = self.files_in(os.path.join(self.seed, ".staging", ID_0))
        root_files = {f"{ID_0}-README.md", f"{ID_0}.sha256", f"{ID_0}.sha256.minisig", f"{ID_0}-index.tar.xz"}
        self.assertEqual(set(staged), set(TORRENT_0) | root_files)
        checksums = staged[f"{ID_0}.sha256"].decode().splitlines()
        self.assertEqual([line.split("  ", 1)[1] for line in checksums], sorted([*TORRENT_0, f"{ID_0}-index.tar.xz"]))
        self.assertIn("dated up to 2019-01-02", staged[f"{ID_0}-README.md"].decode())


class LoadTest(WorkflowTestCase):
    def setUp(self):
        super().setUp()
        self.staging = os.path.join(self.seed, ".staging", ID_0)

    def find(self):
        self.run_step(preflight)
        self.run_step(find)

    def test_a_missing_index_json_can_be_fixed(self):
        index = os.path.join(self.bucket, "ccp", "other", "index.json")
        os.remove(index)
        self.find()
        self.assertIn("run DataIndex", self.run_failing_step(load))
        self.run_data_index()
        self.run_step(load)

    def test_an_interrupted_index_tarball_is_written_again(self):
        self.find()
        with patch.object(load.tarfile.TarFile, "addfile", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_step(load)
        self.run_step(load)

    def test_the_bucket_replaces_a_different_local_copy(self):
        local = os.path.join(self.root, "local")
        original = self.files_in(self.bucket)
        for path in (ORDERS, SPECIAL, "index.json"):
            full = os.path.join(local, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(original[path] if path == ORDERS else b"old")
        self.write_settings(LOCAL_COPY_DIR=local)
        self.find()
        self.assertIn("2 files", self.run_step(load))
        staged = self.files_in(self.staging)
        for path in TORRENT_0:
            self.assertEqual(staged[path], original[path])

    def test_a_damaged_archive_is_only_a_warning(self):
        self.put(ORDERS, day(2019, 1, 1), b"x" * 2000)
        self.run_data_index()
        self.find()
        self.assertIn("1 archive test failures", self.run_step(load))

    def test_a_stray_file_in_the_staging_folder_stops_it(self):
        self.find()
        os.makedirs(self.staging)
        with open(os.path.join(self.staging, "stray.txt"), "w", encoding="utf-8") as f:
            f.write("x")
        self.assertIn("stray.txt", self.run_failing_step(load))


class MakeTorrentTest(WorkflowTestCase):
    def test_a_staged_file_that_changed_stops_it(self):
        self.run_step(preflight)
        self.run_step(find)
        self.run_step(load)
        self.sign("04-sign-sha256.sh")
        with open(os.path.join(self.seed, ".staging", ID_0, SPECIAL), "ab") as f:
            f.write(b"x")
        self.assertIn("changed since 03-load", self.run_failing_step(make_torrent))
        self.assert_completed("scratch", "05-make-torrent", False)


class SeedTest(WorkflowTestCase):
    def setUp(self):
        super().setUp()
        self.run_until_seed()

    def assert_seeded(self):
        self.assertEqual([t["progress"] for t in self.qbittorrent.torrents.values()], [1])
        self.run_step(check_seed)

    def test_continues_after_the_merge(self):
        self.qbittorrent.broken.add("/api/v2/app/version")
        self.assertIn("HTTP 500", self.run_failing_step(seed))
        self.qbittorrent.broken.clear()
        self.run_step(seed)
        self.assert_seeded()

    def test_continues_after_the_torrent_was_added(self):
        self.qbittorrent.broken.add("/api/v2/torrents/files")
        self.assertIn("HTTP 500", self.run_failing_step(seed))
        self.qbittorrent.broken.clear()
        self.run_step(seed)
        self.assertEqual(self.qbittorrent.calls.count("/api/v2/torrents/add"), 1)
        self.assert_seeded()

    def test_a_torrent_added_with_another_save_path_stops_it(self):
        self.qbittorrent.broken.add("/api/v2/torrents/files")
        self.run_failing_step(seed)
        self.qbittorrent.broken.clear()
        next(iter(self.qbittorrent.torrents.values()))["save_path"] = "/elsewhere"
        self.assertIn("/elsewhere", self.run_failing_step(seed))

    def assert_nothing_moved(self, staged):
        self.assertEqual(self.files_in(os.path.join(self.seed, ".staging")), staged)
        self.assertEqual(self.qbittorrent.torrents, {})
        self.assert_completed("scratch", "07-seed", False)

    def test_a_torrent_that_isnt_the_signed_one_stops_it(self):
        staged = self.files_in(os.path.join(self.seed, ".staging"))
        with self.changed_file(os.path.join(self.scratch, f"{ID_0}.torrent.minisig"), b"other"):
            self.assertIn("doesn't verify", self.run_failing_step(seed))
        self.assert_nothing_moved(staged)

    def test_a_torrent_that_isnt_from_make_torrent_stops_it(self):
        staged = self.files_in(os.path.join(self.seed, ".staging"))
        done = os.path.join(self.scratch, "05-make-torrent.done")
        record = json.loads(self.read("scratch", "05-make-torrent.done"))
        record["summary"]["v1_info_hash"] = "0" * 40
        with self.changed_file(done, json.dumps(record).encode()):
            self.assertIn("info-hash", self.run_failing_step(seed))
        self.assert_nothing_moved(staged)

    def test_never_replaces_a_file_in_seed_dir(self):
        target = os.path.join(self.seed, *ORDERS.split("/"))
        os.makedirs(os.path.dirname(target))
        with open(target, "wb") as f:
            f.write(b"other")
        staged = self.files_in(os.path.join(self.seed, ".staging"))
        self.assertIn("a collision", self.run_failing_step(seed))
        self.assertEqual(self.files_in(self.seed)[ORDERS], b"other")
        self.assert_nothing_moved(staged)

    def test_a_bad_link_keeps_the_staged_files(self):
        staged = self.files_in(os.path.join(self.seed, ".staging"))
        with patch.object(seed.merge, "verify_all", return_value=["x: bad"]):
            self.assertIn("1 problems after linking", self.run_failing_step(seed))
        self.assert_nothing_moved(staged)

    def test_a_staged_file_that_cant_be_removed_stops_it(self):
        with patch.object(seed.merge, "unlink_staging", side_effect=seed.merge.MergeError("the only copy")):
            self.assertIn("the only copy", self.run_failing_step(seed))
        self.assertEqual(self.qbittorrent.torrents, {})

    def test_an_error_from_qbittorrent_stops_it(self):
        self.qbittorrent.broken.add("/api/v2/torrents/add")
        self.assertIn("Can't add the torrent", self.run_failing_step(seed))
        self.qbittorrent.broken.clear()
        self.run_step(seed)
        self.assert_seeded()

    def test_a_torrent_that_never_shows_up_stops_it(self):
        with patch.object(self.qbittorrent, "_add"), patch.object(seed, "WAIT_TIMEOUT", 0):
            self.assertIn("didn't report", self.run_failing_step(seed))
        self.assert_completed("scratch", "07-seed", False)

    def test_runs_once_and_in_order(self):
        with self.changed_file(os.path.join(self.scratch, "06-sign-torrent.done")):
            self.assertIn("has not completed yet", self.run_failing_step(seed))
        self.run_step(seed)
        self.assertIn("already completed", self.run_failing_step(seed))

    def test_reports_files_left_in_the_staging_folder(self):
        with open(os.path.join(self.seed, ".staging", ID_0, "stray.txt"), "w", encoding="utf-8") as f:
            f.write("x")
        output = self.run_step(seed)
        self.assertIn("stray.txt", output)

    def test_damaged_data_stops_check_seed(self):
        self.run_step(seed)
        next(iter(self.qbittorrent.torrents.values())).update(progress=0.5, downloaded=100, state="downloading")
        self.assertIn("didn't match the torrent", self.run_failing_step(check_seed))
        self.assert_completed("scratch", "08-check-seed", False)


class PublishTest(WorkflowTestCase):
    def setUp(self):
        super().setUp()
        self.run_until_seed()
        self.run_step(seed)
        self.run_step(check_seed)

    def test_an_old_feed_from_cloudflare_is_fine(self):
        self.site.answers[f"/{FEED}"] = [(200, "application/rss+xml", b"<rss><channel></channel></rss>")]
        self.assertIn("Feed is correct in the bucket", self.run_step(publish))

    def test_a_feed_that_isnt_served_stops_it(self):
        self.site.answers[f"/{FEED}"] = [(503, "text/plain", b"unavailable")]
        self.assertIn("HTTP 503", self.run_failing_step(publish))
        self.assert_completed("scratch", "09-publish", False)

    def test_a_feed_with_the_wrong_content_type_stops_it(self):
        self.site.answers[f"/{FEED}"] = [(200, "text/html", b"<rss></rss>")]
        self.assertIn("text/html", self.run_failing_step(publish))

    def test_waits_for_a_file_that_isnt_served_yet(self):
        self.site.answers[f"/deep-archive/{ID_0}.txt"] = [(404, "text/plain", b"")] * 2
        with patch.object(publish, "CHECK_TIMEOUT", 60):
            self.run_step(publish)

    def test_waits_for_the_site_to_answer(self):
        real_urlopen = publish.urllib.request.urlopen
        failures = [publish.urllib.error.URLError("reset"), TimeoutError("timed out"), ConnectionResetError("reset")]

        def urlopen(*args, **kwargs):
            if failures:
                raise failures.pop(0)
            return real_urlopen(*args, **kwargs)

        with patch.object(publish, "CHECK_TIMEOUT", 60), patch.object(publish.urllib.request, "urlopen", urlopen):
            self.run_step(publish)

    def test_a_second_run_uploads_only_what_is_missing(self):
        self.site.answers[f"/{FEED}"] = [(503, "text/plain", b"unavailable")]
        self.run_failing_step(publish)
        os.remove(os.path.join(self.bucket, "deep-archive", f"{ID_0}.txt"))
        self.run_step(publish)
        uploaded = json.loads(self.read("scratch", "09-publish.done"))["summary"]["uploaded"]
        self.assertEqual([path.rsplit("/", 1)[-1] for path in uploaded], [f"{ID_0}.txt"])

    def test_never_replaces_a_published_torrent(self):
        os.makedirs(os.path.join(self.bucket, "deep-archive"))
        published = os.path.join(self.bucket, "deep-archive", f"{ID_0}.torrent")
        with open(published, "wb") as f:
            f.write(b"another torrent")
        self.assertIn("never overwritten", self.run_failing_step(publish))
        with open(published, "rb") as f:
            self.assertEqual(f.read(), b"another torrent")


class PurgeTest(WorkflowTestCase):
    def setUp(self):
        super().setUp()
        self.run_workflow("scratch")
        self.run_data_index()

    def test_preflight_doesnt_say_that_changed_torrents_match(self):
        with open(os.path.join(self.bucket, "deep-archive", f"{ID_0}.txt"), "a", encoding="utf-8") as f:
            f.write("x/y.zip\n")
        output = self.run_failing_step(purge_preflight)
        self.assertIn(f"{ID_0}.txt on the site isn't the torrent's file list", output)
        self.assertNotIn("files match", output)
        self.assert_completed("purge", "d00-preflight", False)

    def test_a_torrent_that_isnt_seeding_stops_the_delete(self):
        self.run_step(purge_preflight)
        self.run_step(purge_find)
        site = self.files_in(self.bucket)
        next(iter(self.qbittorrent.torrents.values()))["state"] = "stoppedUP"
        self.assertIn("stoppedUP", self.run_failing_step(purge_delete))
        self.assertEqual(self.files_in(self.bucket), site)

    def test_a_damaged_signature_stops_it(self):
        with open(os.path.join(self.seed, ".torrents", f"{ID_0}.torrent.minisig"), "w", encoding="utf-8") as f:
            f.write("other")
        self.assertIn("doesn't verify", self.run_failing_step(purge_preflight))

    def test_a_change_after_the_review_stops_the_delete(self):
        self.run_step(purge_preflight)
        self.run_step(purge_find)
        published = os.path.join(self.bucket, "deep-archive")
        signed = os.path.join(self.seed, ".torrents", f"{ID_0}.torrent")
        for path, content, message in (
            # The CSM file is never purged, so only the check of the whole SEED_DIR finds this one.
            (os.path.join(self.seed, *CSM.split("/")), None, f"{CSM}: owned by {ID_0} but missing from disk"),
            (signed, None, "nothing is archived"),
            (signed + ".minisig", b"other", "doesn't verify"),
            (os.path.join(published, f"{ID_0}.torrent"), None, f"{ID_0}.torrent isn't published"),
            (os.path.join(published, f"{ID_0}.torrent"), b"other", f"{ID_0}.torrent on the site differs"),
            (os.path.join(published, f"{ID_0}.txt"), None, f"{ID_0}.txt isn't published"),
            (os.path.join(published, f"{ID_0}.txt"), b"x/y.zip\n", f"{ID_0}.txt on the site isn't"),
            (os.path.join(self.purge, "d01-find.done"), None, "has not completed yet"),
            (os.path.join(self.purge, "find", "delete.txt"), None, "Not found"),
            (os.path.join(self.purge, "find", "delete.txt"), f"{ORDERS}\n../x\n".encode(), "Not paths of data files"),
        ):
            with self.subTest(message), self.changed_file(path, content):
                site = self.files_in(self.bucket)
                self.assertIn(message, self.run_failing_step(purge_delete))
                self.assertEqual(self.files_in(self.bucket), site)
                self.assert_completed("purge", "d03-delete", False)
        self.run_step(purge_delete)
        self.assertNotIn(ORDERS, self.files_in(self.bucket))
        self.assertIn("already completed", self.run_failing_step(purge_delete))

    def test_two_steps_cant_run_at_the_same_time(self):
        self.run_step(purge_preflight)
        self.run_step(purge_find)
        workflow.lock(self.purge)
        self.addCleanup(self.end_process)
        self.assertIn("Another step is running", self.run_failing_step(purge_delete))
        self.assertIn(ORDERS, self.files_in(self.bucket))


class CheckSeedDirTest(WorkflowTestCase):
    def setUp(self):
        super().setUp()
        self.run_workflow("scratch")

    def damage(self, path):
        full = os.path.join(self.seed, path)
        stat = os.stat(full)
        with open(full, "r+b") as f:
            f.write(b"damaged")
        os.utime(full, (stat.st_mtime, stat.st_mtime))

    def test_only_a_full_check_finds_damaged_data(self):
        self.damage(SPECIAL)
        self.run_step(check_seed_dir)
        self.assertIn(SPECIAL, self.run_failing_step(check_seed_dir, "--full"))

    def test_reports_every_kind_of_problem(self):
        os.remove(os.path.join(self.seed, SPECIAL))
        self.qbittorrent.torrents.clear()
        output = self.run_failing_step(check_seed_dir)
        self.assertIn("missing from disk", output)
        self.assertIn("not in qBittorrent", output)


class SigningStepsTest(StepsTestCase):
    """Runs the bash steps against a SCRATCH_DIR that looks like the step before them has completed."""

    def setUp(self):
        super().setUp()
        os.makedirs(self.scratch)
        self.write("01-find.done", json.dumps({"torrent_id": ID_0}))
        self.write("03-load.done", "{}")
        self.write(f"{ID_0}.sha256", "checksums")

    def write(self, name, text):
        with open(os.path.join(self.scratch, name), "w", encoding="utf-8") as f:
            f.write(text)

    def exists(self, name):
        return os.path.exists(os.path.join(self.scratch, name))

    def test_signs_and_completes(self):
        code, output = self.run_script("04-sign-sha256.sh")
        self.assertEqual(code, 0, output)
        self.assertTrue(self.exists(f"{ID_0}.sha256.minisig"))
        with open(os.path.join(self.scratch, "04-sign-sha256.done"), encoding="utf-8") as f:
            done = json.load(f)
        self.assertEqual((done["step"], done["torrent_id"]), ("sign-sha256", ID_0))

    def test_the_passphrase_prompt_isnt_in_the_log(self):
        _code, output = self.run_script("04-sign-sha256.sh")
        self.assertIn("Password:", output)
        logs = self.files_in(os.path.join(self.scratch, "log"))
        log = next(content for name, content in logs.items() if name.startswith("04-sign-sha256-"))
        self.assertIn(b"Verifying against", log)
        self.assertNotIn(b"Password:", log)

    def test_reads_settings_as_the_other_steps_do(self):
        key = os.path.join(self.root, "keys", "my $key (1).key")
        os.rename(self.settings["MINISIGN_KEY_PATH"], key)
        self.write_settings(MINISIGN_KEY_PATH=key)
        code, output = self.run_script("04-sign-sha256.sh")
        self.assertEqual(code, 0, output)

    def test_the_environment_overrides_torrents_env(self):
        self.write_settings(SCRATCH_DIR="/nonexistent")
        with patch.dict(os.environ, {"SCRATCH_DIR": self.scratch}):
            code, output = self.run_script("04-sign-sha256.sh")
        self.assertEqual(code, 0, output)
        self.assertIn("overriding torrents.env: SCRATCH_DIR", output)

    def assert_refuses(self, reason):
        code, output = self.run_script("04-sign-sha256.sh")
        self.assertNotEqual(code, 0)
        self.assertIn(reason, output)

    def test_runs_once(self):
        self.write("04-sign-sha256.done", "{}")
        self.assert_refuses("already completed")

    def test_needs_the_step_before_it(self):
        os.remove(os.path.join(self.scratch, "03-load.done"))
        self.assert_refuses("03-load has not completed")

    def test_needs_the_private_key(self):
        os.remove(self.settings["MINISIGN_KEY_PATH"])
        self.assert_refuses("MINISIGN_KEY_PATH does not exist")

    def test_needs_its_settings(self):
        for name in ("SCRATCH_DIR", "MINISIGN_KEY_PATH"):
            with self.subTest(name):
                value = self.settings[name]
                self.write_settings(**{name: ""})
                self.assert_refuses(f"{name} is not set")
                self.write_settings(**{name: value})

    def test_never_replaces_a_signature(self):
        self.write(f"{ID_0}.sha256.minisig", "signature")
        self.assert_refuses("Already signed")

    def test_waits_for_no_other_step(self):
        import fcntl

        os.makedirs(os.path.join(self.scratch, "log"))
        with open(os.path.join(self.scratch, "log", ".lock"), "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assert_refuses("Another step is running")

    def test_a_signature_that_doesnt_verify_isnt_complete(self):
        docker = os.path.join(self.root, "bin", "docker")
        with open(docker, encoding="utf-8") as f:
            real = f.read()
        with open(docker, "w", encoding="utf-8") as f:
            f.write(real.replace("exec ", 'case " $* " in *" -V "*) exit 1;; esac\nexec '))
        self.assert_refuses("Verifying against")
        self.assertFalse(self.exists("04-sign-sha256.done"))


if __name__ == "__main__":
    unittest.main()

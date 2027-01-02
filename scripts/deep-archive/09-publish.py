#!/usr/bin/env python3
"""
Step 09 of the torrent workflow: uploads the torrent to deep-archive/ and updates the RSS feed. It doesn't ask first.

1. Verifies the signature, then uploads <ID>.torrent, <ID>.txt and <ID>.torrent.minisig. It never replaces a published
   file. Files from an earlier attempt are skipped if they are identical.
2. Builds the feed again from all published torrents, and shows the change. The old feed is saved in
   SCRATCH_DIR/feed-backup/.
3. Checks what data.everef.net serves. It tries again for some minutes, because Cloudflare can still have the old feed.
4. Prints the values for the docs page.
"""

import datetime
import difflib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import xml.sax.saxutils as xml_escape

import libtorrent as lt

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
from workflow import (  # noqa: E402
    DATA_BASE_URL,
    DEEP_ARCHIVE_DIR,
    FEED_CACHE_MAX_AGE_SECONDS,
    TORRENT_ID_RE,
    Workflow,
    data_remote,
    error,
    fail,
    fmt_bytes,
    fmt_count,
    fmt_duration,
    fmt_size,
    join,
    ok,
    rclone,
    root_file_names,
    section,
    torrent_sequence,
    verify_signature,
    warning,
)

STEP = "publish"
# Limits the length of the magnet links.
MAGNET_TRACKERS = 10

UPLOADS = (
    ("{id}.torrent", "application/x-bittorrent"),
    ("{id}.txt", "text/plain; charset=utf-8"),
    ("{id}.torrent.minisig", "text/plain; charset=utf-8"),
)


def source_path(workflow, name):
    return os.path.join(workflow.scratch_dir, name)


# Long enough for the old feed to expire in Cloudflare.
CHECK_TIMEOUT = FEED_CACHE_MAX_AGE_SECONDS + 60
CHECK_INTERVAL = 15  # seconds


def main():
    started = time.monotonic()
    workflow = Workflow()
    workflow.begin(STEP)
    torrent_id = workflow.torrent_id()
    remote = data_remote()
    deep_archive = join(remote, DEEP_ARCHIVE_DIR)
    make_torrent = workflow.read_done("make-torrent")["summary"]
    v1_hash = make_torrent["v1_info_hash"]
    cutoff = workflow.read_done("find")["summary"]["cutoff"]

    uploaded = upload_torrent(workflow, torrent_id, deep_archive)
    torrents, feed_backup, own_entry = publish_feed(workflow, torrent_id, deep_archive)
    check_published(workflow, torrent_id, v1_hash, deep_archive)

    section("Torrent info - for the docs")
    magnet = build_magnet(
        own_entry["id"], own_entry["v1_info_hash"], own_entry["v2_info_hash"], own_entry["trackers"][:MAGNET_TRACKERS]
    )
    print(f"Torrent: [{torrent_id}.torrent]({torrent_url(torrent_id, 'torrent')})")
    print(f"Files: [{torrent_id}.txt]({torrent_url(torrent_id, 'txt')})")
    print(f"Cutoff: {cutoff}")
    print(f"Size: {fmt_size(own_entry['bytes'])}")
    print(f"Magnet: [Magnet]({magnet})")
    print(f"v1 infohash: {own_entry['v1_info_hash']}")
    print(f"v2 infohash: {own_entry['v2_info_hash']}")

    workflow.complete(
        STEP,
        torrent_id,
        {
            "uploaded": uploaded,
            "torrents_in_feed": torrents,
            "feed_backup": feed_backup,
            "v1_info_hash": own_entry["v1_info_hash"],
            "v2_info_hash": own_entry["v2_info_hash"],
            "data_bytes": own_entry["bytes"],
            "data_files": own_entry["files"],
            "magnet": magnet,
        },
    )
    print(f"Done in {fmt_duration(time.monotonic() - started)}")
    ok(f"Publish OK for {torrent_id}")


def upload_torrent(workflow, torrent_id, deep_archive):
    """Uploads the files that aren't published yet. Returns their remote paths."""
    section("Torrent and file list: targets")
    uploads = []
    for name_fmt, content_type in UPLOADS:
        name = name_fmt.format(id=torrent_id)
        local = source_path(workflow, name)
        if not os.path.isfile(local):
            fail(f"Not found: {local}")
        remote_path = join(deep_archive, name)
        print(f"{local} -> {remote_path} ({content_type}, {fmt_bytes(os.path.getsize(local))})")
        if is_published(remote_path):
            with open(local, "rb") as f:
                local_bytes = f.read()
            if rclone_cat_bytes(remote_path) != local_bytes:
                fail(f"Already published with different content, never overwritten: {remote_path}")
            print("  already published by an earlier attempt, identical: skipped")
            continue
        uploads.append((local, remote_path, content_type))

    section("Torrent signature")
    verify_signature(source_path(workflow, f"{torrent_id}.torrent"))

    if uploads:
        section("Torrent and file list: uploading")
        for local, remote_path, content_type in uploads:
            # With --immutable, rclone refuses to replace a file that has other content.
            rclone("copyto", local, remote_path, "--immutable", "--header-upload", f"Content-Type: {content_type}")
            print(f"Uploaded {remote_path}")
    return [u[1] for u in uploads]


def is_published(remote_path):
    folder, _, name = remote_path.rpartition("/")
    args = ["rclone", "lsjson", "--files-only", "--no-mimetype", folder]
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        lines = [line for line in result.stderr.splitlines() if line.strip()]
        if lines and "directory not found" in lines[-1]:
            return False
        fail(f"Can't list {folder}: {lines[-1] if lines else f'exit code {result.returncode}'}")
    return any(entry["Name"] == name for entry in json.loads(result.stdout))


def rclone_cat_bytes(remote_path):
    result = subprocess.run(["rclone", "cat", remote_path], capture_output=True)
    if result.returncode != 0:
        fail(f"rclone cat {remote_path} failed: exit code {result.returncode}")
    return result.stdout


def publish_feed(workflow, torrent_id, deep_archive):
    """Returns (number of torrents, path of the feed backup, feed entry of this torrent)."""
    section("Feed: published torrents")
    names = list_torrents(deep_archive)
    if torrent_id not in [n[: -len(".torrent")] for n in names]:
        fail(f"{torrent_id}.torrent isn't in {deep_archive}/ after uploading it")
    print(f"{len(names)} published .torrent files")

    tmp_dir = os.path.join(workflow.scratch_dir, "publish")
    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir)
    os.makedirs(tmp_dir)
    try:
        entries = [read_torrent(deep_archive, tmp_dir, name) for name in names]
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    entries.sort(key=lambda e: e["id"])
    print(f"Read {len(entries)} torrents")

    own_entry = next(e for e in entries if e["id"] == torrent_id)
    feed_xml = build_feed(entries)

    section("Feed: diff of everef-eve-online-deep-archive.xml")
    old_xml = fetch_existing(deep_archive, "everef-eve-online-deep-archive.xml")
    print_diff(old_xml, feed_xml, "everef-eve-online-deep-archive.xml")

    section("Feed: backup")
    feed_backup = backup_feed(workflow.scratch_dir, old_xml)

    section("Feed: uploading")
    upload_text(workflow.scratch_dir, deep_archive, "everef-eve-online-deep-archive.xml", feed_xml, "application/rss+xml")
    return len(entries), feed_backup, own_entry


def backup_feed(scratch_dir, old_xml):
    """Saves the published feed. Returns the path, or None if there's no feed yet."""
    if old_xml is None:
        print("No everef-eve-online-deep-archive.xml published yet: nothing to back up")
        return None
    backup_dir = os.path.join(scratch_dir, "feed-backup")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(backup_dir, f"feed-{stamp}.xml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(old_xml)
    print(f"Saved the published everef-eve-online-deep-archive.xml to {path}")
    return path


def list_torrents(deep_archive):
    out = rclone("lsjson", "--files-only", "--no-mimetype", deep_archive)
    names = sorted(e["Path"] for e in json.loads(out) if e["Path"].endswith(".torrent"))
    if not names:
        fail(f"No .torrent files in {deep_archive}")
    return names


def read_torrent(deep_archive, tmp_dir, name):
    local = os.path.join(tmp_dir, name)
    rclone("copyto", join(deep_archive, name), local)
    size = os.path.getsize(local)
    ti = lt.torrent_info(local)
    torrent_id = ti.name()
    if not TORRENT_ID_RE.match(torrent_id):
        fail(f"{name}: torrent name {torrent_id!r} isn't a valid torrent ID")
    hashes = ti.info_hashes()
    storage = ti.files()
    root_names = root_file_names(torrent_id)
    prefix = torrent_id + "/"
    files = 0
    data_bytes = 0
    for i in range(storage.num_files()):
        if storage.file_flags(i) & lt.file_storage.flag_pad_file:
            continue
        path = storage.file_path(i).replace(os.sep, "/")
        rel = path[len(prefix) :] if path.startswith(prefix) else path
        if rel in root_names:
            continue
        files += 1
        data_bytes += storage.file_size(i)
    return {
        "id": torrent_id,
        "torrent_bytes": size,
        "v1_info_hash": str(hashes.v1) if hashes.has_v1() else None,
        "v2_info_hash": str(hashes.v2) if hashes.has_v2() else None,
        "pub_date": datetime.datetime.fromtimestamp(ti.creation_date(), datetime.timezone.utc),
        "files": files,
        "bytes": data_bytes,
        "comment": ti.comment() or "",
        "trackers": [t.url for t in sorted(ti.trackers(), key=lambda t: t.tier)],
    }


def torrent_url(torrent_id, name):
    return f"{DATA_BASE_URL.rstrip('/')}/{DEEP_ARCHIVE_DIR}/{torrent_id}.{name}"


def feed_description(torrent_id):
    return f"EVE Ref EVE Online Deep Archive #{torrent_sequence(torrent_id):02d}"


def build_feed(entries):
    items = []
    for e in sorted(entries, key=lambda e: e["pub_date"], reverse=True):
        magnet = build_magnet(e["id"], e["v1_info_hash"], e["v2_info_hash"], e["trackers"][:MAGNET_TRACKERS])
        torrent_link = xml_escape.escape(torrent_url(e["id"], "torrent"))
        items.append(
            f"""    <item>
      <title>{xml_escape.escape(e['id'])}</title>
      <link>{torrent_link}</link>
      <guid isPermaLink="false">{e['v1_info_hash']}</guid>
      <pubDate>{e['pub_date'].strftime('%a, %d %b %Y %H:%M:%S GMT')}</pubDate>
      <description>{xml_escape.escape(feed_description(e['id']))}</description>
      <enclosure url="{torrent_link}" length="{e['torrent_bytes']}"
                 type="application/x-bittorrent"/>
      <torrent:infoHash>{e['v1_info_hash']}</torrent:infoHash>
      <torrent:magnetURI><![CDATA[{magnet}]]></torrent:magnetURI>
      <torrent:contentLength>{e['bytes']}</torrent:contentLength>
    </item>"""
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:torrent="http://xmlns.ezrss.it/0.1/">
  <channel>
    <title>EVE Ref Deep Archive</title>
    <link>https://docs.everef.net/datasets/deep-archive.html</link>
    <description>Archived datasets from data.everef.net</description>
{chr(10).join(items)}
  </channel>
</rss>
"""


def build_magnet(torrent_id, v1_hash, v2_hash, trackers):
    """The name and the trackers are percent-encoded, because a tracker URL can contain ? or &."""
    params = [f"xt=urn:btih:{v1_hash}"]
    if v2_hash:
        params.append(f"xt=urn:btmh:1220{v2_hash}")
    params.append(f"dn={urllib.parse.quote(torrent_id, safe='')}")
    params += [f"tr={urllib.parse.quote(t, safe='')}" for t in trackers]
    return "magnet:?" + "&".join(params)


def fetch_existing(deep_archive, name):
    """The text of the published file, or None."""
    remote_path = join(deep_archive, name)
    if not is_published(remote_path):
        return None
    return rclone("cat", remote_path)


def print_diff(old_text, new_text, name):
    old_lines = (old_text or "").splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    diff = list(difflib.unified_diff(old_lines, new_lines, fromfile=f"published/{name}", tofile=f"new/{name}"))
    if not diff:
        print(f"No change to {name}")
    else:
        print("".join(diff), end="")


def upload_text(scratch_dir, deep_archive, name, text, content_type):
    tmp_path = os.path.join(scratch_dir, name)
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        rclone(
            "copyto",
            tmp_path,
            join(deep_archive, name),
            "--header-upload",
            f"Content-Type: {content_type}",
            "--header-upload",
            f"Cache-Control: max-age={FEED_CACHE_MAX_AGE_SECONDS}",
        )
    finally:
        os.remove(tmp_path)
    print(f"Uploaded {join(deep_archive, name)}")


def check_published(workflow, torrent_id, v1_hash, deep_archive):
    """
    Checks the published files over HTTPS until they're right or CHECK_TIMEOUT is over. If only the feed is wrong, it
    reads the feed from the bucket. A correct feed there means that Cloudflare still has the old one, which isn't a
    failure.
    """
    section("Checking what data.everef.net serves")
    base = DATA_BASE_URL.rstrip("/") + f"/{DEEP_ARCHIVE_DIR}"
    deadline = time.monotonic() + CHECK_TIMEOUT
    while True:
        problems = []
        for name_fmt, content_type in UPLOADS:
            name = name_fmt.format(id=torrent_id)
            problems += check_file(f"{base}/{name}", source_path(workflow, name), content_type)
        feed_url = f"{base}/everef-eve-online-deep-archive.xml"
        try:
            status, headers, body = fetch(feed_url)
        except urllib.error.URLError as e:
            feed_problems = [f"everef-eve-online-deep-archive.xml: {e.reason}"]
        else:
            feed_problems = check_status(status, headers, body, "everef-eve-online-deep-archive.xml", "application/rss+xml")
            if body:
                feed_problems += check_feed_item(body, torrent_id, v1_hash)
        if feed_problems:
            warning(f"{feed_url}: {feed_problems[0]}; checking the bucket directly instead")
            bucket_body = fetch_from_bucket(join(deep_archive, "everef-eve-online-deep-archive.xml"))
            bucket_problems = check_feed_item(bucket_body, torrent_id, v1_hash) if bucket_body else feed_problems
            if bucket_problems:
                problems += bucket_problems
            else:
                print("Feed is correct in the bucket; Cloudflare is still serving a stale cached copy")
        if not problems:
            print("All published files are served as published")
            return
        if time.monotonic() >= deadline:
            for problem in problems:
                error(f"  {problem}")
            fail(f"{len(problems)} problems with what data.everef.net serves, after {CHECK_TIMEOUT}s")
        warning(f"{len(problems)} problems, e.g. {problems[0]}; retrying in {CHECK_INTERVAL}s (Cloudflare cache)")
        time.sleep(CHECK_INTERVAL)


def fetch(url):
    """Raises URLError if the request itself fails. An HTTP error status is returned."""
    print(f"GET {url}")
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, None


def check_status(status, headers, body, name, expected_content_type):
    if status != 200:
        return [f"{name}: HTTP {status}"]
    content_type = (headers.get("Content-Type") or "").strip()
    print(f"  200 {content_type}, {len(body)} bytes")
    if media_type(content_type) != media_type(expected_content_type):
        return [f"{name}: Content-Type {content_type!r}, expected {expected_content_type!r}"]
    return []


def media_type(content_type):
    """Returns (type, {parameter: value}) in lower case, so that different spellings compare equal."""
    main, *params = content_type.split(";")
    parsed = {}
    for param in params:
        key, _, value = param.partition("=")
        parsed[key.strip().lower()] = value.strip().strip('"').lower()
    return main.strip().lower(), parsed


def fetch_from_bucket(remote_path):
    """Reads a file from the bucket, without Cloudflare."""
    print(f"rclone cat {remote_path}")
    try:
        result = subprocess.run(["rclone", "cat", remote_path], capture_output=True)
    except FileNotFoundError:
        fail("rclone is not installed")
    if result.returncode != 0:
        lines = [line for line in result.stderr.decode(errors="replace").splitlines() if line.strip()]
        fail(f"rclone cat {remote_path} failed: {lines[-1] if lines else f'exit code {result.returncode}'}")
    return result.stdout


def check_file(url, local_path, expected_content_type):
    with open(local_path, "rb") as f:
        local_bytes = f.read()
    try:
        status, headers, body = fetch(url)
    except urllib.error.URLError as e:
        fail(f"{url}: {e.reason}")
    name = url.rsplit("/", 1)[-1]
    problems = check_status(status, headers, body, name, expected_content_type)
    if body is not None and body != local_bytes:
        problems.append(f"{name}: served bytes don't match {local_path} ({len(body)} vs {len(local_bytes)} bytes)")
    return problems


def check_feed_item(body, torrent_id, v1_hash):
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        return [f"everef-eve-online-deep-archive.xml: not valid XML: {e}"]
    guids = {item.findtext("guid") for item in root.iter("item")}
    if v1_hash not in guids:
        return [f"everef-eve-online-deep-archive.xml: no <item> with guid {v1_hash} ({torrent_id})"]
    print(f"  <item> with guid {v1_hash} found")
    return []


if __name__ == "__main__":
    main()

# EVE Ref Deep Archive for EVE Online

These scripts archive data.everef.net in torrents and, as a separate process, delete old archived data from the site.

- [Make a torrent](#make-a-torrent) takes the oldest data that isn't archived yet and publishes it as
  `everef-eve-online-deep-archive-NN`. It deletes nothing from the site.
- [Purge](#purge) deletes archived data from the site. It keeps the current and the previous year.

[`NOTES.md`](NOTES.md) explains the design. Read it before you change the scripts.

A GitHub Actions workflow (`.github/workflows/deep-archive-reminder.yml`) posts a reminder on Discord on 15 February and
15 August.

## Setup

1. Install the tools. Docker runs minisign. libtorrent must be 2.x.
   ```
   sudo apt-get install python3 rclone python3-libtorrent coreutils docker.io
   ```
2. Run qBittorrent-nox 5.2 or later, with its Web API on. Create an API key in its Web UI settings.
3. Copy `torrents.env.example` to `torrents.env` and fill it in.

| Setting | What it is |
|---|---|
| `SCRATCH_DIR` | Work files for one torrent. Must be empty when you start. |
| `PURGE_DIR` | Work files for one purge. Must be empty when you start. |
| `SEED_DIR` | All archived files in one tree, laid out like the site. qBittorrent seeds from it. Use redundant storage (ZFS mirror, RAID) with 300 GiB free for the next torrent. |
| `DATA_BUCKET` | The B2 bucket of the data site. |
| `RCLONE_CONFIG_EVEREF_ACCOUNT`, `RCLONE_CONFIG_EVEREF_KEY` | The B2 key. |
| `QBITTORRENT_URL`, `QBITTORRENT_API_KEY` | The qBittorrent Web API and its key. |
| `QBITTORRENT_SAVE_PATH` | Optional. The path of `SEED_DIR` as qBittorrent sees it, if that is different (Docker). |
| `LOCAL_COPY_DIR` | Optional. A local copy of the data site. It makes the load step faster. |
| `MINISIGN_KEY_PATH` | The minisign private key. Keep it outside this repo. |

Settings in the environment override `torrents.env`. Each step tells you which ones do.

## How to run the steps

- Run the steps in order from `scripts/deep-archive/`. Each one checks that the step before it completed.
- `✅` at the end means success. `🔴` means the step stopped. `🟡` is a warning, and the step continued.
- If a step fails, fix the cause and run it again. It continues from where it stopped.
- A completed step doesn't run twice. To redo one, delete its `.done` file and the `.done` files of all later steps.
- Steps don't ask before they write or delete. They show what they do.
- Logs are in `log/` in the work directory.

## Make a torrent

| Step                     | Run                    | What happens                                                |
|--------------------------|------------------------|-------------------------------------------------------------|
| 00 Preflight             | `./00-preflight.py`    | Checks the setup.                                           |
| 01 Find                  | `./01-find.py`         | Selects the files.                                          |
| 02 Review the selection  | manual                 |                                                             |
| 03 Load                  | `./03-load.py`         | Copies the files to `SEED_DIR/.staging/` and hashes them.   |
| 04 Sign the checksums    | `./04-sign-sha256.sh`  | Signs the checksum file.                                    |
| 05 Make the torrent      | `./05-make-torrent.py` | Makes the `.torrent` and its file list.                     |
| 06 Sign the torrent      | `./06-sign-torrent.sh` | Signs the `.torrent`.                                       |
| 07 Seed                  | `./07-seed.py`         | Moves the files into `SEED_DIR` and adds them to qBittorrent. |
| 08 Check seed            | `./08-check-seed.py`   | Checks that qBittorrent seeds the torrent.                  |
| 09 Publish               | `./09-publish.py`      | **Uploads to `deep-archive/`** and updates the RSS feed.    |
| 10 Update the docs       | manual                 |                                                             |
| 11 Index `deep-archive/` | manual                 |                                                             |
| 12 Clean up              | manual                 |                                                             |

### 00: Preflight
Reports every problem it finds. Fix them all before you continue.

### 01: Find
Lists the whole site, which takes some minutes. Then it selects the oldest files up to the size limit, about 300 GiB. It
stops if there isn't enough new data for a torrent yet.

### 02: Review the selection
Read `$SCRATCH_DIR/find/report.txt`:
- Look at every `FLAG`.
- There are no `market-history/`, `killmails/` or `wars/history/` files.
- Datasets marked "(no year folder)" are archive data, such as yearly rollups. They aren't current files that tools
  fetch by URL.
- "No rollups yet" is normal for new datasets. They're archived after their first rollup.

Read `$SCRATCH_DIR/find/find.log`:
- For files dated by a year in the name, the number is a year and not an ID.

To change the selection, edit `TORRENT_EXCLUDE` or `TORRENT_INCLUDE` in `lib/workflow.py`. Then delete
`$SCRATCH_DIR/01-find.done` and run `01-find` again.

### 03: Load
Downloads up to 300 GiB, less what `LOCAL_COPY_DIR` already has.
- If it lists files that their `index.json` doesn't cover, run `DataIndex` for those folders. Then run the step again.
- If it warns about damaged archives, look at each one. They go into the torrent as they are.

### 04: Sign the checksums
Asks for the passphrase of the minisign key.

### 05: Make the torrent
Slow, because it reads every file. It shows its progress.
- Read `$SCRATCH_DIR/<ID>.txt` and the README in `$SEED_DIR/.staging/<ID>/` when it completes.

### 06: Sign the torrent
Asks for the passphrase again.

### 07: Seed
qBittorrent starts to check the files when the step completes.

### 08: Check seed
Waits until qBittorrent has checked all files. This can take a long time.
- If no tracker works yet, wait some minutes and run it again.
- If qBittorrent downloaded data, **stop**. The files on disk don't match the torrent.

### 09: Publish
Shows the change to the feed. The only difference must be the new torrent. The final check can take a few minutes. If it
says that Cloudflare still serves the old feed, that's normal.

### 10: Update the docs
Add a row to the end of the "Published Torrents" table in `docs/src/datasets/deep-archive.md`. The publish step prints
the values. The Seeds cell is `<TorrentSeeders hash="<v1 info-hash>"></TorrentSeeders>`.

If you changed the selection rules or the size limits, update the text on that page too. Then commit and deploy the
docs.

### 11: Index `deep-archive/`
Run this from a checkout with the production settings in the environment:
```
DATA_INDEX_PREFIX=/deep-archive/ DATA_INDEX_RECURSIVE=false ./gradlew dataIndex
```
Then check that https://data.everef.net/deep-archive/ lists the new files.

### 12: Clean up
Delete `$SCRATCH_DIR`. Keep `$SEED_DIR`.

## Purge

The purge deletes archived data from data.everef.net. It keeps the current and the previous year. A purge in 2026
deletes files dated 2024 or earlier.

**After a purge, `SEED_DIR` and the other seeders have the only copies of the deleted files.** B2 can restore them for
about 2 days.

A file is deleted only if all of these are true:
- It's in one of the signed torrents.
- The site still has the same version of it.
- It's old enough.
- It isn't in a folder that must stay (`NEVER_PURGE` in `lib/purge.py`).
- `SEED_DIR` has a matching copy of it.

Before the first purge, make sure that the current `sync-fuzzwork-ordersets` is deployed. Older versions upload deleted
files again.

| Step                | Run                  | What happens                              |
|---------------------|----------------------|-------------------------------------------|
| d00 Preflight       | `./d00-preflight.py` | Checks the setup, seeding and published torrents. |
| d01 Find            | `./d01-find.py`      | Writes the list of files to delete.       |
| d02 Review the list | manual               |                                           |
| d03 Delete          | `./d03-delete.py`    | **Deletes the files on the list.**        |
| d04 Index the site  | manual               |                                           |

### d00: Preflight
Reports every problem it finds. Fix them all before you continue.

### d01: Find
Lists the whole site and writes the list. It deletes nothing.

### d02: Review the list
**This is the last manual check. d03 doesn't ask before it deletes.** Read `$PURGE_DIR/find/report.txt` and
`$PURGE_DIR/find/delete.txt`:
- The newest date is in the year before the previous year, or earlier.
- The datasets and the total size are what you expect.
- No file is a current file that tools fetch by URL.
- You know why each file under "not the archived version" changed.

To keep a file, remove its line from `delete.txt`. To always keep a folder, add it to `NEVER_PURGE`. Then delete
`$PURGE_DIR/d01-find.done` and run `d01-find` again.

### d03: Delete
Checks the list again with fresh data, deletes the files, then checks the site. If a check before the delete fails,
nothing is deleted. If the delete itself fails part way, run the step again.

Folders that now hold only index files are listed in `$PURGE_DIR/index-only-folders.txt`. The next step updates the
site, but those folders keep their old index files.

### d04: Index the site
Run this from a checkout with the production settings in the environment. Leave `DATA_INDEX_PREFIX` unset.
```
./gradlew dataIndex
```
- Until it completes, `sync-fuzzwork-ordersets` and the market history scrape can fail. They recover on their next run.
- Open some of the deleted URLs. They return 404, or an old copy from Cloudflare for up to 30 days.
- Check that `deep-archive/` still lists every torrent.
- Delete `$PURGE_DIR`.

## Maintenance

Do this every month. There is no backup of `SEED_DIR`.

1. Run `./check-seed-dir.py --full`. It reads every file and compares it with its checksum, so it's slow. It's read-only
   and you can run it at any time.
2. Force a recheck of every torrent in qBittorrent. All of them must return to 100% with 0 bytes downloaded. If a file
   is damaged, qBittorrent downloads it again from other seeders. If there are none, the file is lost.

If qBittorrent loses a torrent, add it again with the content layout "Don't create subfolder" and `SEED_DIR` as the save
path. The signed `.torrent` files are in `$SEED_DIR/.torrents/`.

To restore deleted files to the site, see NOTES.md "Deletion".

## Tests

Run `make test-deep-archive` from the repo root. The tests run every step against a fake site, a fake qBittorrent and a
fake minisign, so they never touch the real ones. Tests that need libtorrent or rclone are skipped if they aren't
installed. CI installs both.

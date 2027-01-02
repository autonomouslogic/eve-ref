# EVE Ref Deep Archive: Notes

Background for people who change the scripts: the reasons behind the design, measurements, and facts from outside the
code. See [`README.md`](README.md) for how to run them. The code and its comments refer to the sections here by name.

## Principles

- A step never starts the next step.
- Steps take their settings from `torrents.env`. Everything else is fixed in `lib/workflow.py`.
- Check steps are read-only. They read everything again from the bucket, the disk, qBittorrent or the site. They don't
  trust the result of an earlier step.
- Steps that write also check their own result. A bug that the write and its check share goes unnoticed.
- Only two steps write to the bucket: `09-publish` (in `deep-archive/`) and `d03-delete` (an explicit list).
- **Nothing may remove or stop a torrent in qBittorrent.** `lib/qbittorrent.py` has no call for it and must never get
  one. After a purge, `SEED_DIR` is the only copy that EVE Ref has. To remove a torrent, do it by hand.

## Storage

- data.everef.net is a Backblaze B2 bucket behind a Cloudflare Worker in another repo. The Worker must pass through the
  Content-Type and Cache-Control of each object. It must not block RSS readers or torrent clients.
- The scripts use only rclone to reach the bucket. Listings come straight from B2, so they're always fresh.
- A full listing is about 1,000 class C transactions for a million files and takes minutes. In the purge, only
  `d01-find` makes one. `d03-delete` lists only the folders on its list, so it doesn't notice files that disappear
  elsewhere.
- A listing can have a folder twice, it seems (see "Purging"). The scripts keep listings by path, so that each file
  counts once.
- On B2, a new upload always gets a new modification time. Size and modification time are enough to detect a change.
- rclone prints "Entry doesn't belong in directory ... (too short)" for folder marker objects such as `ccp/`. It skips
  them, and so does `DataIndex`.

## Selection

### Dating

The date of a file is the earliest of its modification time and the dates in its name. This puts backfills and
re-uploads in the period that they belong to.

- Fuzzwork IDs never look like years. They are 21000 to 59999 for backfills, and 90019 or more for live ones. Nobody has
  checked the IDs of other datasets.
- `MIN_AGE_DAYS` only guards against files that are still being uploaded. Archiving deletes nothing, so there's no other
  reason to wait.

### Never archived

`TORRENT_EXCLUDE` lists what to leave out, so new datasets are archived automatically.

- `market-history/` and `killmails/` are databases. Their old files change, and a torrent can't.
- `*-current.*` and `*-latest.*` files are rewritten in place.
- Daily files in `<dataset>/history/<year>/` are merged into yearly rollups for most datasets. Only the rollups are
  archived. Otherwise the same data would be in two torrents forever.
- All year folders are excluded by default, because that mistake is easy to fix. Daily files that wait too long can
  still be archived later. Daily files that were archived and then rolled up can't be taken back.
- `TORRENT_INCLUDE` holds the datasets that are never rolled up.
- `wars/history/` is excluded until it has rollups.

**Never delete `ccp/csm` and `ccp/mer` from the site.** They're archived, but the syncs don't upload old files again.
`SyncMer` checks only from two months before its latest report. If there are no reports, it starts from
`MER_FIRST_MONTH`. The rest of `ccp/` has the same problem: `SyncStaticData` checks only the latest SDE.

### No path in two torrents

All torrents must fit in one folder tree, because users (and `SEED_DIR`) merge them. `01-find` stops if a selected path
collides with an archived one:
- The paths are equal after case folding and Unicode normalisation. B2 accepts both. Windows and macOS don't.
- One path is a folder of the other.

A path that is already in a torrent is skipped, even if the site has a newer version. The date order of torrents isn't a
rule. A change to `TORRENT_EXCLUDE` or `TORRENT_INCLUDE` can put older files in a later torrent.

## Data per torrent

**Decision: 300 GiB of data per torrent, in 8 MiB pieces.** The size is for volunteers, because the protocol works with
any size.

- Large torrents mean less work and a shorter list, but fewer people have room for one.
- Small torrents are easier to seed, but there are more to build, sign and publish.
- archive.org recommends less than 1 TB. Volunteers say that they will hold 200 to 500 GB.
- The archive was about 5.7 TB in October 2026, which is about 20 torrents.

There is no good research on this. The evidence is mostly anecdotal
([archive.org](https://help.archive.org/help/archive-bittorrents/),
[INTERNETARCHIVE.BAK](https://wiki.archiveteam.org/index.php/INTERNETARCHIVE.BAK/torrents_implementation), [a
volunteer](https://lemmy.dbzer0.com/comment/9326553)).

`MAX_BYTES` is a soft limit. `01-find` never splits a date, so a torrent can be a little larger. `MIN_BYTES` has the
same value, so every torrent is full.

libtorrent also picks 8 MiB pieces for this size. Smaller pieces waste less data when someone downloads only a few
files.

### Torrent size

`MAX_TORRENT_BYTES` (10 MB) is the largest `.torrent` that libtorrent opens with its default settings. The qBittorrent
Web UI hung on an 11.4 MB one.

- The size depends on the number of files, not on the data. The published torrents need about 140 bytes per file, and
  20 bytes per piece.
- A normal 300 GiB torrent is about 3 MB.
- Many small files can reach this limit before `MIN_BYTES`. `01-find` accepts that, because the size limit did its job.

## Torrent format

**Decision: v1 only.** A hybrid v1+v2 torrent was the alternative, in October 2026.

- A hybrid torrent needs pad files, so that each file starts on a piece boundary. libtorrent clients skip them.
  Transmission and aria2 download and store them, which can double the data. Older rTorrent versions refuse the torrent.
- A hybrid `.torrent` is about 2.4 times as large per file, and takes about three times as long to hash.
- Alignment helps when torrents share files, change, or have web seeds. These torrents do none of that.
- The cost of v1 is that files share pieces. Someone who downloads one file also gets parts of its neighbours. For a
  month of files, the extra data is less than 0.1%.

Other choices:
- The torrent includes the modification time of each file. This isn't a standard and most clients ignore it. Our own
  checks use it. Downloaders can find the dates in the index snapshot.
- There's no web seed, because the files will be deleted from the site.
- The comment isn't in the info dictionary, so people who use a magnet link don't see it. The README in the torrent has
  the same link.

### libtorrent

- `create_torrent` keeps a reference to the `file_storage`, not a copy. Keep the `file_storage` alive until `generate()`
  returns, or Python crashes.
- The Python API doesn't return the modification time of a file in a loaded torrent. Read the bencoded data instead.
- Hashing uses one thread, and Python can't change that. It ran at 990 MB/s for v1 on an i5-10400 with cached data.
- Versions before 2.0.12 can crash on a read error while hashing. 2.0.14 and 2.0.15 fixed bugs that matter to a seeder:
  write corruption with mmap, and the hash picker. `00-preflight` warns about older versions in qBittorrent.
- libtorrent 2.1 deprecates `create_torrent(file_storage)`, the comment and the creator.

### Trackers

**Decision: a fixed list, picked by hand** (`lib/trackers.txt`).

- A published torrent can't change. If the domain of a tracker expires, a stranger can register it and see the IP
  address of everyone who shares the torrent. Public tracker lists contain many short-lived and piracy domains.
- Of the 20 best trackers on the ngosang list, only 7 to 9 were still listed after one to three years. The UDP trackers
  in our list are the 7 that survived every time.
- The three HTTP trackers are for networks that block UDP. No HTTPS tracker was stable enough.
- Each tracker has its own tier. qBittorrent announces to all tiers. Other libtorrent clients use the next tier only if
  the first one fails.
- To refresh the list, look at [ngosang/trackerslist](https://github.com/ngosang/trackerslist) and
  [XIU2/TrackersListCollection](https://github.com/XIU2/TrackersListCollection).

## Published files

- `<ID>.txt` lists the data files of a torrent. `01-find` checks the format of every published list. With a wrong
  format, its paths would match nothing and the files would go into a second torrent.
- The `guid` of a feed item is the v1 info-hash, so feed readers never add a torrent twice.
- `<ID>.sha256` is only inside the torrent. It's the only lasting record of the SHA-256 of each file.
- The licence text in `lib/README-template.md` is a copy of `LICENSE-CCP`. Update both.
- The public minisign key is on the main site, not in the data bucket. Someone who can write to the bucket can't replace
  it.

## Index snapshot

`DataIndex` rewrites every `index.json` on each run, so they can't be data files. They hold information that exists
nowhere else, such as the `etag` from B2 and the parsed `type`, `file_time` and `sequence_number`. For that reason,
`03-load` puts the `index.json` of each selected folder in `<ID>-index.tar.xz`.

- It always downloads them from the bucket, because `LOCAL_COPY_DIR` can be out of date.
- It stops if an `index.json` doesn't list a selected file with the same size and time. The fix is a `DataIndex` run for
  that folder.
- The names in the tarball are site paths, so it extracts into a copy of the site.
- The same input always gives the same tarball.

## Merged seed directory

`SEED_DIR` holds the files of all torrents in one tree, without a folder per torrent. Users who download all torrents
into one folder get the same tree, so our own checks test what they rely on.

- `.staging/<ID>/` holds a torrent while it's being built. If a workflow is abandoned, its files aren't mixed with the
  archive.
- `.torrents/` holds a signed copy of every `.torrent`. They are the record of what `SEED_DIR` must contain.
- `07-seed` merges with hard links (`lib/merge.py`). It removes a staged file only after it has checked that the target
  is the same file. A link never replaces an existing file.
- The merge plan is saved in `merge-plan.json`. After a staged file is gone, its inode can't be read again, so a second
  run needs the saved plan.
- qBittorrent must use the content layout `NoSubfolder`. With `Original` it looks in `SEED_DIR/<ID>/`, finds nothing and
  starts to download.

### Super seeding

`07-seed` leaves it off. It's for starting a new swarm, and EVE Ref seeds for years.

## Purging

- `blockers` in `lib/purge.py` makes every decision about what may be deleted.
- The rule is by calendar year, not by age. The current and the previous year always stay.
- A file is dated the same way as in `01-find`. A file named for 2019 and uploaded in 2026 counts as 2019.
- `NEVER_PURGE` also lists folders that no torrent holds. That is a second line of defence.
- `market-orders/` needs no rule. The market history scrape looks back 30 days, and the previous year always stays.
- `d03-delete` checks every path on the list again. It stops if a path may not be deleted, because then the list is old
  or wrong. A path that is already gone is skipped.
- A list that was made in an earlier calendar year is refused, because it was reviewed under another rule.
- rclone is the last check. Its dry run must match the list exactly, and `--max-delete` is the length of the list.
- The dry run doesn't use `--max-delete`. On 2027-01-02 a dry run counted 4 files too many and failed. The likely cause
  is that B2 listed a folder twice. In the real delete this can leave some files behind. `d03-delete` reports them, and
  a second run deletes them.

## Deletion

Deletes on B2 are soft, but the bucket removes hidden versions after about 2 days. Treat a delete as permanent.

To restore files, upload them from `SEED_DIR`. This keeps their modification times. Then run a full `DataIndex`.
```
rclone copy "$SEED_DIR" <remote> --files-from-raw <ID>.txt
```

### Stale index files

`DataIndex` never deletes index files. A folder with no other files left keeps its old `index.html` and `index.json`,
which still link to the deleted files. The purge lists these folders but doesn't delete anything that isn't in a
torrent.

### Cloudflare cache

Cloudflare can serve a deleted file for up to 30 days (`DATA_ARCHIVE_CACHE_CONTROL_MAX_AGE`). Index pages expire after 2
minutes. The scripts don't clear the cache.

### Code that depends on deleted data

| Code | What happens | Solution |
|---|---|---|
| `SyncFuzzworkOrdersets` | It would upload deleted ordersets again. | It ignores IDs below the lowest one on the site. Backfills don't count. |
| `DataCrawler` | It fails on links to removed folders until `DataIndex` has run. | Accepted. The jobs recover on their next run. |
| `SyncMer` | It starts again from `MER_FIRST_MONTH` if there are no files. | `ccp/mer` is never deleted. |
| `ScrapeMarketHistory`, `import-market-history` | They read old files in `market-history/`. | It's never deleted. |
| Users who run `rclone sync` | Their local copies are deleted too. | The docs tell them to use `rclone copy`. |

## Durability

After a purge, the only copies are in `SEED_DIR` and with other seeders. The data can't be scraped again, and there is
**no backup**. These options were rejected:
- S3 Glacier Deep Archive is cheap to store, but a restore costs about $90 per TB.
- Internet Archive recommends at most 500 GB and 1,000 files per item. The rights to redistribute the data would also
  need a check.

A second copy could be another seeder, an offline disk in another place, or B2.

## Known limitations

- Nobody has checked on real files that the `ModTime` from rclone is the upload time for files that the Java code
  uploaded.
- A 4-digit ID in a file name looks like a year, and dates the file too early.
- `05-make-torrent` compares sizes and times, and the checksums of a sample. It doesn't read all files again, because
  `03-load` did that.

## Open issues

- `site_path_problem` accepts names that Windows doesn't allow: invalid characters, reserved names such as `CON`, and a
  dot or space at the end. Clients rename such files, and then `sha256sum -c` fails.
- `check-seed-dir.py` doesn't report torrents in qBittorrent that aren't in `.torrents/`.

## Sources

The research on formats and trackers is from October 2026. The full version, with measurements and source code
references, is in the git history of this file.

- Specifications: [BEP 3](https://www.bittorrent.org/beps/bep_0003.html) (v1), [BEP
  12](https://www.bittorrent.org/beps/bep_0012.html) (tracker tiers), [BEP
  15](https://www.bittorrent.org/beps/bep_0015.html) (UDP trackers), [BEP
  47](https://www.bittorrent.org/beps/bep_0047.html) (pad files), [BEP
  52](https://www.bittorrent.org/beps/bep_0052.html) (v2 and hybrid).
- libtorrent: [create torrents](https://www.libtorrent.org/reference-Create_Torrents.html).
- Pad files in other clients: [Transmission #3387](https://github.com/transmission/transmission/issues/3387), [aria2
  #2312](https://github.com/aria2/aria2/issues/2312), [rTorrent
  #1156](https://github.com/rakshasa/rtorrent/issues/1156).

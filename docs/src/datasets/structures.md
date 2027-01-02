# Structures

[data.everef.net/structures/](https://data.everef.net/structures/) contains scrapes of the structures ESI endpoints.

Since 2026-04-27, the v1 scrape moved to [/universe-structures](https://data.everef.net/universe-structures/).

These are:
* `/universe/structures/`
* `/universe/structures/{structure_id}/`

Queries are also made to `/markets/structures/{structure_id}/` to determine if there's a market present at the structure.

The v2 scrape files are single JSON files containing an object with the structure IDs as keys.
The object values themselves are verbatim from the structure endpoint, with the following additional fields:
* `structure_id`
* `constellation_id`
* `region_id`
* `is_gettable_structure` - true if the _latest_ scrape was able to get the structure details
* `last_structure_get` - when structure details were last updated
* `is_public_structure` - true if the _latest_ scrape saw it on the public structure ESI endpoint
* `last_seen_public_structure` - when the structure was last seen as public
* `is_market_structure` - true if the _latest_ scrape saw it on the structure market ESI endpoint
* `last_seen_market_structure` - when the structure was last seen with a market
* `first_seen` - when the structure was first seen

The [latest file](https://data.everef.net/structures/structures-latest.v2.json) is intended to be a list of all _current_ structures.
Whenever the scrape runs, any structure which hasn't been seen on any of the endpoints for 30 days will be removed.
To get structures older than this, please refer to older files.

## Notes

### Backfills

Several backfills were provided by [Sir SmashAlot](https://evewho.com/character/178497468)
and [Ethan02](https://evewho.com/character/1056136399) of [Adam4Eve](https://www.adam4eve.eu/).
Thank you.
These have been fully incorporated into the first proper scrape here:
`structures-2024-03-31_04-34-43.v2.json.bz2`, now inside
[`structures-2024.tar.xz`](https://data.everef.net/structures/history/structures-2024.tar.xz)
(see [History Rollups](history-rollups.md)).
Details are available on [this Github issue](https://github.com/autonomouslogic/eve-ref/issues/2).

The v1 structure scrapes only included the `/universe/structures/` endpoint.
All the IDs from the v1 files have been incorporated into the file above.

Many of the backfilled structures are no longer available to be queried and therefore do not have accurate timestamps.
To show that they were once queryable, placeholder timestamps of `1970-01-01T00:00:00Z` were used.

Ethan02 later extended their structure export to include more data, such as `first_seen`.
This was first incorporated into this file: `structures-2024-05-06_05-03-39.v2.json.bz2`, also inside
[`structures-2024.tar.xz`](https://data.everef.net/structures/history/structures-2024.tar.xz).

### Sovereignty structures

Some of the early v2 scrape files contain sovereignty structures, including the following fields:
* `is_sovereignty_structure` - true if the _latest_ scrape saw it on the sovereignty ESI endpoint
* `last_seen_sovereignty_structure` - when the structure was last seen as sovereignty

These structures were fetched from the `/sovereignty/structures/` ESI endpoint.
However, these structures are not queryable at all on the ESI `/universe/structures/{structure_id}/` endpoint, so they were removed from the scrape.
A separate scrape of current sovereignty structures is already maintained.

### Scripting

To get all market structures:
```shell
curl -s https://data.everef.net/structures/structures-latest.v2.json | jq '.[] | select(.is_market_structure)'
```

### Version 1

The version 1 files are simply a lists of public structure IDs from the `/universe/structures/` ESI endpoint.

### 2026 resets

Seven scrape runs started without the previous file and replaced the latest file with a much smaller one.
These runs were at:
* 2026-05-20 18:41 UTC
* 2026-09-06 18:41 UTC
* 2026-09-10 12:41 UTC
* 2026-10-18 06:41 UTC
* 2026-10-24 00:41 UTC
* 2026-12-10 12:41 UTC
* 2026-12-10 18:41 UTC

Archived files from 2026-05-20 18:41 UTC until the structures are restored have missing structures.
Their `first_seen` values can also be too late.
These archived files are not corrected.

Runs now restore `first_seen` from the files before each reset.
The earliest value is used for each structure, so the latest file shows the original value for 1,568 structures.
For 371 structures, none of those files has a `first_seen` value, so their current value is kept.
For 543 of the restored structures, the only known timestamp is more than 30 days old.
The scrape removes these structures at the start of the next run, so they stay only if they are seen again.

A run fails when it can't download the previous file.
The latest file is not changed in this case.

### Other sources

* Adam4Eve maintains a list of structures accessible at [adam4eve.eu/structures.php](https://www.adam4eve.eu/structures.php) with exports at [static.adam4eve.eu/IDs/](https://static.adam4eve.eu/IDs/).

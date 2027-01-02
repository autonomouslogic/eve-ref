"""Builds the earliest first_seen per structure from structures archive files.

Usage: python3 first_seen_restore.py OUTPUT.json.gz ARCHIVE.json.bz2...
"""

import bz2
import gzip
import json
import sys
from datetime import datetime


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def earliest_first_seen(archive_paths):
    earliest = {}
    for path in archive_paths:
        with bz2.open(path, "rt") as f:
            structures = json.load(f)
        for structure_id, structure in structures.items():
            first_seen = structure.get("first_seen")
            if first_seen is None:
                continue
            current = earliest.get(structure_id)
            if current is None or parse_time(first_seen) < parse_time(current):
                earliest[structure_id] = first_seen
    return earliest


def main():
    output_path, archive_paths = sys.argv[1], sys.argv[2:]
    earliest = earliest_first_seen(archive_paths)
    with gzip.open(output_path, "wt", encoding="utf-8") as f:
        json.dump(earliest, f, sort_keys=True)
    print(f"Wrote {len(earliest)} structures to {output_path}")


if __name__ == "__main__":
    main()

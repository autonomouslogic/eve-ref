"""
The date of a file on the site. 01-find and the purge both use it, so they always agree.
"""

import datetime
import re

NAME_DATE_RE = re.compile(r"(?<![0-9])([0-9]{4})-([0-9]{2})-([0-9]{2})(?![0-9])")
NAME_YEAR_RE = re.compile(r"(?<![0-9])([0-9]{4})(?![0-9])")
# EVE Online was released in 2003, so an earlier number isn't a year.
FIRST_YEAR = 2003


def file_name(path):
    return path.rsplit("/", 1)[-1]


def file_date(path, modified):
    """
    Returns (date, source). The date is the earliest of the modification date ("modified"), a date in the file name
    ("name date"), and 31 December of a year in the file name ("name year").
    """
    name = file_name(path)
    dates = [(modified, "modified")]
    for match in NAME_DATE_RE.finditer(name):
        try:
            date = datetime.date(int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            continue
        if date.year >= FIRST_YEAR:
            dates.append((date, "name date"))
    for match in NAME_YEAR_RE.finditer(name):
        year = int(match[1])
        if year >= FIRST_YEAR:
            dates.append((datetime.date(year, 12, 31), "name year"))
    return min(dates, key=lambda d: d[0])

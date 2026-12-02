"""CSV that's safe to open in Excel or LibreOffice.

A cell starting with = + - @ (or a tab or carriage return) is read by a
spreadsheet as a formula, so a job note, maintenance check or tenancy
reference typed by one person could run as a formula on another's computer
(=HYPERLINK, =WEBSERVICE, DDE). Such text gets a leading apostrophe, which
the spreadsheet shows as plain text. Numbers are left alone: -3.5 stays a
number.
"""
import csv

RISKY = ("=", "+", "-", "@", "\t", "\r")


def cell(v):
    if isinstance(v, str) and v.startswith(RISKY):
        return "'" + v
    return v


class _Writer:
    def __init__(self, out, **kw):
        self._w = csv.writer(out, **kw)

    def writerow(self, row):
        return self._w.writerow([cell(v) for v in row])

    def writerows(self, rows):
        for r in rows:
            self.writerow(r)


def writer(out, **kw) -> _Writer:
    return _Writer(out, **kw)

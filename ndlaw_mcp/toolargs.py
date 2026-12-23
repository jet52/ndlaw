"""Argument checks every MCP tool goes through before its body runs.

Two classes of bad argument used to pass straight into SQL (review of
2026-12-21):

* A negative ``limit``. Each tool caps its own maximum with ``min(limit, N)``,
  which leaves -1 alone, and SQLite reads ``LIMIT -1`` as no limit: one
  anonymous call to ``list_opinions_by_date`` returned all 20,177 opinions.
  ``scan_limit`` had no cap of any kind in three tools.
* A date in any form but ``YYYY-MM-DD``. Dates are compared as strings, so
  ``9/1/2001`` sorted after every stored date and § 12.1-20-03 "as of" that day
  came back as the 2017 text, marked current, with no warning.

The guard is applied where the tool is registered (``server.tool``), so a new
tool gets it by having the usual parameter names, and a direct Python call gets
the same treatment as one over the wire. The tools keep their own maximums.
"""
from __future__ import annotations

import functools
import inspect
import re
import typing
from datetime import date, datetime

from fastmcp.exceptions import ToolError

# name -> (floor, ceiling); None = the tool sets its own ceiling
_INT_BOUNDS: dict[str, tuple[int, int | None]] = {
    "limit": (1, None),
    "offset": (0, None),
    "scan_limit": (1, 1000),
    "max_cases": (1, 200),
    "max_quotes": (1, 200),
}
_DATE_ARGS = ("as_of_date", "date_from", "date_to")

_YMD = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ]\d{2}:.*)?")
_COMPACT = re.compile(r"(\d{4})(\d{2})(\d{2})")
_YEAR_MONTH = re.compile(r"(\d{4})(?:-(\d{1,2}))?")
_NAMED = ("%B %d, %Y", "%b %d, %Y", "%b. %d, %Y", "%B %d %Y", "%d %B %Y", "%d %b %Y")


class BadDate(ValueError):
    """A date argument that cannot be read as one calendar day."""


def iso_date(value: str, name: str = "as_of_date") -> str:
    """``value`` as ``YYYY-MM-DD``, or :class:`BadDate`.

    Unambiguous spellings are read ("2005-6-1", "20050601", "June 1, 2005").
    A slash date is refused, not guessed: 6/1/2005 is two different days
    depending on who wrote it. A bare year or year-month bounds a RANGE
    (``date_from`` its first day, ``date_to`` its last) but is no single day,
    so ``as_of_date`` refuses it."""
    v = re.sub(r"\s+", " ", str(value)).strip()
    m = _YMD.fullmatch(v) or _COMPACT.fullmatch(v)
    if m:
        try:
            return date(*(int(g) for g in m.groups())).isoformat()
        except ValueError:
            raise BadDate(f"{name}={value!r} is not a calendar date.") from None
    m = _YEAR_MONTH.fullmatch(v)
    if m and name in ("date_from", "date_to"):
        y, mo = int(m.group(1)), int(m.group(2) or 0)
        try:
            if name == "date_from":
                return date(y, mo or 1, 1).isoformat()
            if mo in (0, 12):
                return date(y, 12, 31).isoformat()
            return date.fromordinal(date(y, mo + 1, 1).toordinal() - 1).isoformat()
        except ValueError:
            raise BadDate(f"{name}={value!r} is not a calendar date.") from None
    for fmt in _NAMED:
        try:
            return datetime.strptime(v, fmt).date().isoformat()
        except ValueError:
            continue
    raise BadDate(f"{name}={value!r} was not understood; give it as YYYY-MM-DD "
                  "(for example 2005-06-01).")


def guard(fn):
    """``fn`` with its numeric arguments bounded and its dates made ISO.

    An unreadable date is the tool's error, never a guess: a tool that returns
    a dict answers ``{"error": …}`` like its other errors, and one that returns
    a list raises ``ToolError``, since a dict would break its own schema."""
    sig = inspect.signature(fn)
    ints = [n for n in _INT_BOUNDS if n in sig.parameters]
    dates = [n for n in _DATE_ARGS if n in sig.parameters]
    if not ints and not dates:
        return fn
    returns = typing.get_type_hints(fn).get("return")
    returns_dict = (typing.get_origin(returns) or returns) is dict

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        bound = sig.bind(*args, **kwargs)
        a = bound.arguments
        for n in ints:
            if isinstance(a.get(n), int):
                lo, hi = _INT_BOUNDS[n]
                a[n] = max(lo, a[n]) if hi is None else min(max(lo, a[n]), hi)
        try:
            for n in dates:
                if a.get(n) is None:
                    continue
                if not str(a[n]).strip() and sig.parameters[n].default is None:
                    a[n] = None         # an empty optional date is no date
                    continue
                a[n] = iso_date(a[n], n)
        except BadDate as e:
            if returns_dict:
                return {"error": str(e)}
            raise ToolError(str(e)) from None
        return fn(*bound.args, **bound.kwargs)

    return wrapper

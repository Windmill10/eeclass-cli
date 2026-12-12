"""Plain-text tables that line up with Chinese (double-width) characters."""

from __future__ import annotations

import datetime as dt
import shutil
import unicodedata


def width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)


def truncate(s: str, w: int) -> str:
    if width(s) <= w:
        return s
    out, used = [], 0
    for ch in s:
        cw = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if used + cw > w - 1:
            break
        out.append(ch)
        used += cw
    return "".join(out) + "…"


def pad(s: str, w: int) -> str:
    return s + " " * max(0, w - width(s))


def table(headers: list[str], rows: list[list[str]], flex: int | None = None, out=print) -> None:
    """Print rows under headers. Column `flex` (default: the widest) shrinks to fit the terminal."""
    if not rows:
        return
    rows = [[str(c) if c is not None else "" for c in r] for r in rows]
    widths = [max(width(h), *(width(r[i]) for r in rows)) for i, h in enumerate(headers)]
    term = shutil.get_terminal_size((120, 24)).columns
    total = sum(widths) + 2 * (len(widths) - 1)
    if total > term:
        if flex is None:
            flex = max(range(len(widths)), key=lambda i: widths[i])
        widths[flex] = max(width(headers[flex]), 12, widths[flex] - (total - term))
    out("  ".join(pad(h, widths[i]) for i, h in enumerate(headers)).rstrip())
    out("  ".join("-" * w for w in widths))
    for r in rows:
        out("  ".join(pad(truncate(c, widths[i]), widths[i]) for i, c in enumerate(r)).rstrip())


def when(d: dt.datetime | None) -> str:
    return d.strftime("%Y-%m-%d %H:%M") if d else ""


def relative(d: dt.datetime | None, now: dt.datetime | None = None) -> str:
    """'in 3d 4h', 'in 5h', 'in 20m', or '2d ago'."""
    if not d:
        return ""
    now = now or dt.datetime.now()
    secs = int((d - now).total_seconds())
    future, secs = secs >= 0, abs(secs)
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days:
        s = f"{days}d {hours}h" if days < 3 and hours else f"{days}d"
    elif hours:
        s = f"{hours}h"
    else:
        s = f"{mins}m"
    return f"in {s}" if future else f"{s} ago"


def size(n: int | None) -> str:
    if n is None:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"

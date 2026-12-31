"""High-level eeclass actions built on Client (HTTP) and parse (HTML -> data)."""

from __future__ import annotations

import datetime as dt
import mimetypes
import re
from html import unescape
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import parse
from .session import BASE, Client, EeclassError

XHR = {"X-Requested-With": "XMLHttpRequest"}


# ---------------------------------------------------------------- courses

def courses(client: Client) -> list[parse.Course]:
    items = parse.courses(client.page("/dashboard"))
    if not items:
        raise EeclassError("no courses found on your eeclass dashboard")
    return items


def resolve_course(client: Client, ref: str, items: list[parse.Course] | None = None) -> parse.Course:
    items = items or courses(client)
    hits = parse.match_course(items, ref)
    if len(hits) == 1:
        return hits[0]
    listing = "\n".join(f"  {c.id}  {c.code:<15} {c.name}" for c in (hits or items))
    if not hits:
        raise EeclassError(f"no course matches {ref!r}. Your courses:\n{listing}")
    raise EeclassError(f"{ref!r} matches several courses; use the ID or code:\n{listing}")


# ---------------------------------------------------------------- homework / deadlines

def homework(client: Client, course: parse.Course) -> list[parse.Homework]:
    items = parse.homework_list(client.page(f"/course/homeworkList/{course.id}"))
    for h in items:
        h.course_id, h.course = course.id, course.name
    return items


def todo(client: Client) -> list[parse.Event]:
    """Upcoming deadlines from all courses, with each homework's submission state filled in."""
    events = parse.events(client.page("/dashboard/latestEvent"))
    submitted: dict[int, bool] = {}
    for cid in sorted({e.course_id for e in events if e.kind == "homework" and e.course_id}):
        for h in parse.homework_list(client.page(f"/course/homeworkList/{cid}")):
            submitted[h.id] = h.submitted
    for e in events:
        if e.homework_id is not None:
            e.submitted = submitted.get(e.homework_id)
    return sorted(events, key=lambda e: e.due or dt.datetime.max)


# ---------------------------------------------------------------- announcements / materials

def bulletins(client: Client, course: parse.Course | None, limit: int) -> list[parse.Bulletin]:
    url = client.url(f"/course/bulletin/{course.id}" if course else "/dashboard/latestBulletin")
    out: list[parse.Bulletin] = []
    seen_pages = set()
    while url and url not in seen_pages and len(out) < limit:
        seen_pages.add(url)
        html = client.page(url)
        out.extend(parse.bulletins(html))
        url = parse.next_page(parse.soup(html), url)
    if course:
        for b in out:
            b.course, b.course_id = course.name, course.id
    return out[:limit]


def bulletin_content(client: Client, b: parse.Bulletin) -> tuple[str, list[parse.Attachment]]:
    html = client.page(b.content_url, headers=XHR)
    text = parse.html_to_text(parse.main_content(html), b.content_url, links=True)
    return text, parse.attachments(html, b.content_url)


def materials(client: Client, course: parse.Course) -> list[parse.Material]:
    url = client.url(f"/course/material/{course.id}")
    out, seen_pages = [], set()
    while url and url not in seen_pages:
        seen_pages.add(url)
        html = client.page(url)
        out.extend(parse.materials(html))
        url = parse.next_page(parse.soup(html), url)
    return out


# ---------------------------------------------------------------- downloads

def safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    return name[:200] or "download"


def filename_from(headers, url: str, fallback: str = "") -> str:
    cd = headers.get("Content-Disposition", "")
    m = re.search(r"filename\*\s*=\s*([\w-]*)'[^']*'([^;]+)", cd, re.IGNORECASE)
    if m:
        return safe_name(unquote(m.group(2).strip().strip('"'), encoding=m.group(1) or "utf-8"))
    m = re.search(r'filename\s*=\s*"([^"]*)"', cd, re.IGNORECASE) or re.search(r"filename\s*=\s*([^;]+)", cd, re.IGNORECASE)
    if m:
        name = m.group(1).strip()
        try:  # requests decodes headers as latin-1; eeclass sends raw UTF-8 bytes
            name = name.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        return safe_name(unquote(name))
    return safe_name(fallback or Path(urlparse(url).path).name)


def download(client: Client, url: str, dest: Path, fallback: str = "", force: bool = False,
             taken: set[Path] | None = None) -> tuple[Path, str, int | None]:
    """Download one file into the directory dest.

    Returns (path, status, size) where status is "downloaded" or "unchanged" (a file with
    the same name and size is already there). `taken` collects paths written in this run so
    two different files with the same name do not overwrite each other.
    """
    r = client.get(url, stream=True)
    try:
        if r.status_code >= 400:
            raise EeclassError(f"HTTP {r.status_code} for {url}")
        if "text/html" in r.headers.get("Content-Type", ""):
            raise EeclassError(f"{url} is a web page, not a file")
        name = filename_from(r.headers, url, fallback)
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / name
        if taken is not None:
            n = 2
            while path in taken:
                path = dest / f"{Path(name).stem} ({n}){Path(name).suffix}"
                n += 1
            taken.add(path)
        length = int(r.headers["Content-Length"]) if r.headers.get("Content-Length", "").isdigit() else None
        if path.exists() and not force and (length is None or path.stat().st_size == length):
            return path, "unchanged", path.stat().st_size
        part = path.with_name(path.name + ".part")
        size = 0
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                size += len(chunk)
        part.replace(path)
        return path, "downloaded", size
    finally:
        r.close()


def page_attachments(client: Client, url: str) -> list[parse.Attachment]:
    return parse.attachments(client.page(url), client.url(url))


# ---------------------------------------------------------------- submission

class Submission:
    """The submission dialog of one homework, opened fresh (eeclass gives each opening
    its own empty upload area, so files from an earlier attempt are never included)."""

    def __init__(self, client: Client, hw_id: int):
        self.client, self.hw_id = client, hw_id
        self.page_url = f"{BASE}/course/homework/{hw_id}"
        page = client.page(self.page_url)
        self.title = parse.page_title(page)
        self.info = parse.definition_list(page)
        m = re.search(r"/course/(\d+)['\"]", page)
        self.course_id = int(m.group(1)) if m else None
        m = re.search(r"data-url='(/homework/editReport/\?homeworkId=" + str(hw_id) + r"[^']*)'", page)
        if not m:
            raise EeclassError(
                "eeclass shows no submit button for this homework right now. It may not be open yet, "
                "be past its deadline, or already have your submission (changing an existing "
                "submission is not supported here; use the website for that).")
        form_html = client.page(unescape(m.group(1)), headers=XHR)
        try:
            self.form = parse.submit_form(form_html)
        except ValueError as e:
            raise EeclassError(f"{e} (homework {hw_id})") from e
        m = re.search(r"(\d+)\s*MB", parse.soup(form_html).get_text(" "))
        self.max_bytes = int(m.group(1)) * 1024 * 1024 if m else 100 * 1024 * 1024
        self.headers = {**XHR, "Referer": self.page_url}

    @property
    def deadline(self) -> str:
        for k, v in self.info.items():
            if "期限" in k or "deadline" in k.lower() or "due" in k.lower():
                return v
        return ""

    def upload(self, path: Path) -> None:
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            r = self.client.post(self.form.upload_url, files={"files[]": (path.name, f, mime)},
                                 headers=self.headers)
        if r.status_code >= 400:
            raise EeclassError(f"uploading {path.name} failed: HTTP {r.status_code}")
        _fail_on_false_status(r, f"uploading {path.name}")

    def uploaded(self) -> list[dict]:
        r = self.client.get(self.form.fetch_url, headers=XHR)
        try:
            return list(r.json()["data"]["items"])
        except (ValueError, KeyError, TypeError):
            raise EeclassError(f"could not list the uploaded files (HTTP {r.status_code})") from None

    def submit(self, message: str = "") -> None:
        if self.form.check_url:
            r = self.client.post(self.form.check_url, headers=self.headers)
            _fail_on_false_status(r, "the deadline check")
        # The same fields the page's fsFormSubmit() sends; without _fmSubmit eeclass
        # answers 200 but stores nothing.
        data = {"_fmSubmit": "yes", "formVer": "3.0", "formId": "media-edit-form",
                "action": "submit", "title": self.form.title, "content": message,
                "collapse": "", "anticsrf": self.form.csrf}
        r = self.client.post(self.form.action, data=data, headers=self.headers)
        if r.status_code >= 400:
            raise EeclassError(f"submitting failed: HTTP {r.status_code}")
        _fail_on_false_status(r, "submitting")

    def confirmed(self) -> bool | None:
        """True if the course's homework list now marks this homework as submitted."""
        if not self.course_id:
            return None
        for h in parse.homework_list(self.client.page(f"/course/homeworkList/{self.course_id}")):
            if h.id == self.hw_id:
                return h.submitted
        return None


def _fail_on_false_status(r, what: str) -> None:
    """Raise if an eeclass JSON reply says status false (at the top level or under "ret")."""
    try:
        j = r.json()
    except ValueError:
        return
    if not isinstance(j, dict):
        return
    for obj in (j, j.get("ret")):
        if isinstance(obj, dict) and obj.get("status") in (False, "false"):
            raise EeclassError(f"{what} was refused by eeclass: {obj.get('msg') or obj.get('message') or obj}")

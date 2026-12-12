"""Turn eeclass HTML pages into plain data.

eeclass list pages (homework, announcements, materials, events) all render one
<table id=...> whose header cells carry layout classes (col-date, col-name, ...).
Columns are located by those classes rather than by header text, so parsing
does not depend on the interface language.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

BASE = "https://eeclass.nthu.edu.tw"


def soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


# ---------------------------------------------------------------- dates

def parse_date(text: str, today: dt.date | None = None) -> dt.datetime | None:
    """Parse 'YYYY-MM-DD[ HH:MM[:SS]]' or 'MM-DD[ HH:MM]'.

    eeclass omits the year in some lists; the missing year is the one that puts the
    date closest to today. A date without a time means the end of that day.
    """
    m = re.search(r"(?:(\d{4})-)?(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?", text or "")
    if not m:
        return None
    year, month, day, hh, mm, ss = m.groups()
    time = dt.time(int(hh), int(mm), int(ss or 0)) if hh else dt.time(23, 59, 59)
    if year:
        try:
            return dt.datetime.combine(dt.date(int(year), int(month), int(day)), time)
        except ValueError:
            return None
    today = today or dt.date.today()
    best = None
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            d = dt.date(y, int(month), int(day))
        except ValueError:
            continue
        if best is None or abs((d - today).days) < abs((best - today).days):
            best = d
    return dt.datetime.combine(best, time) if best else None


# ---------------------------------------------------------------- tables

def _classes(tag: Tag) -> list[str]:
    return tag.get("class") or []


def table(doc: BeautifulSoup, table_id: str) -> tuple[list[list[str]], list[list[Tag]]]:
    """(header classes per column, data rows as lists of <td>) for the table with this id."""
    t = doc.find("table", id=table_id)
    if t is None:
        return [], []
    heads = [_classes(th) for th in t.find_all("th")]
    rows = []
    for tr in t.find_all("tr"):
        tds = tr.find_all("td", recursive=False)
        if heads and len(tds) == len(heads):  # skips "no data" rows that span the table
            rows.append(tds)
    return heads, rows


def col(heads: list[list[str]], cls: str, which: int = 0) -> int | None:
    """Index of the column whose header has class cls (which=-1: the last such column)."""
    hits = [i for i, h in enumerate(heads) if cls in h]
    if not hits:
        return None
    try:
        return hits[which]
    except IndexError:
        return None


def title_col(heads: list[list[str]]) -> int:
    """The title column is the one whose header has no col-* layout class."""
    for i, h in enumerate(heads):
        if not any(c.startswith("col-") for c in h):
            return i
    return 1


def cell_text(row: list[Tag], i: int | None) -> str:
    return clean(row[i].get_text(" ")) if i is not None and i < len(row) else ""


def cell_link(row: list[Tag], i: int | None) -> Tag | None:
    if i is None or i >= len(row):
        return None
    return row[i].find("a", href=True)


def next_page(doc: BeautifulSoup, current_url: str) -> str | None:
    """URL of the next page of a paginated list, if there is one."""
    for a in doc.select(".pagination a[href]"):
        if clean(a.get_text()) in (">", "›", "»", "下一頁", "Next"):
            return urljoin(current_url, a["href"])
    return None


# ---------------------------------------------------------------- courses

@dataclass
class Course:
    id: int
    name: str
    code: str = ""
    teacher: str = ""

    @property
    def zh(self) -> str:
        return split_name(self.name)[0]

    @property
    def en(self) -> str:
        return split_name(self.name)[1]

    @property
    def short(self) -> str:
        return self.zh or self.en or self.name

    def to_dict(self) -> dict:
        return {**asdict(self), "name_zh": self.zh, "name_en": self.en,
                "url": f"{BASE}/course/{self.id}"}


def split_name(full: str) -> tuple[str, str]:
    """Split '平行程式Parallel Programming' into ('平行程式', 'Parallel Programming').

    The cut is the last place where a non-ASCII character is followed by a Latin
    letter, so Chinese names that contain ASCII ('進階C++：...') stay whole.
    """
    full = clean(full)
    cuts = [m.start() for m in re.finditer(r"(?<=[^\x00-\x7f])(?=[A-Za-z])", full)]
    if not cuts:
        return (full, "") if re.search(r"[^\x00-\x7f]", full) else ("", full)
    i = cuts[-1]
    return full[:i].strip(), full[i:].strip()


def courses(dashboard_html: str) -> list[Course]:
    doc = soup(dashboard_html)
    out, seen = [], set()
    for li in doc.select(".fs-thumblist li"):
        a = li.select_one(".fs-label a[href]")
        m = re.fullmatch(r"/course/(\d+)", a["href"]) if a else None
        if not m or int(m.group(1)) in seen:
            continue
        hints = [clean(d.get_text()) for d in li.select(".fs-hint div")]
        hints = [h for h in hints if h]
        code = next((c.group(0) for h in hints if (c := re.search(r"\b\d{5}[A-Z]{2,}\d{4,}\b", h))), "")
        teacher = re.split(r"[:：]\s*", hints[0], maxsplit=1)[-1] if hints else ""
        seen.add(int(m.group(1)))
        out.append(Course(id=int(m.group(1)), name=clean(a.get_text()), code=code, teacher=teacher))
    return out


def _acronym(words: list[str]) -> str:
    return "".join(w[0] for w in words if w and w[0].isalnum()).lower()


def match_course(items: list[Course], ref: str) -> list[Course]:
    """Courses matching ref, tried in this order: eeclass course ID, course code, initials of
    the English name ('pp' = Parallel Programming), then any part of the name. Initials come
    before substrings because short refs like 'pp' also occur inside words ('Applications')."""
    ref = ref.strip()
    if ref.isdigit():
        hits = [c for c in items if str(c.id) == ref]
        if hits:
            return hits
    low = ref.lower()
    hits = [c for c in items if c.code and (c.code.lower() == low or c.code.lower().endswith(low))]
    if hits:
        return hits
    stop = {"and", "of", "the", "to", "for", "in", "on", "a", "an"}
    hits = []
    for c in items:
        words = re.findall(r"[A-Za-z0-9+#]+", c.en)
        if low in (_acronym(words), _acronym([w for w in words if w.lower() not in stop])):
            hits.append(c)
    if hits:
        return hits
    return [c for c in items if low in c.name.lower()]


# ---------------------------------------------------------------- events / homework

@dataclass
class Event:
    title: str
    url: str
    course: str
    course_id: int | None
    due: dt.datetime | None
    kind: str  # homework, exam, questionnaire, other
    submitted: bool | None = None

    @property
    def homework_id(self) -> int | None:
        m = re.search(r"/course/homework/(\d+)", self.url)
        return int(m.group(1)) if m else None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["due"] = self.due.isoformat(sep=" ") if self.due else None
        d["homework_id"] = self.homework_id
        return d


def _kind(url: str) -> str:
    if "/course/homework/" in url:
        return "homework"
    if "/exam" in url:
        return "exam"
    if "questionnaire" in url:
        return "questionnaire"
    return "other"


def events(html: str, today: dt.date | None = None) -> list[Event]:
    """Upcoming deadlines across all courses (/dashboard/latestEvent)."""
    doc = soup(html)
    heads, rows = table(doc, "recentEventTable")
    i_title, i_course, i_due = title_col(heads), col(heads, "col-char7"), col(heads, "col-date")
    out = []
    for row in rows:
        a = cell_link(row, i_title)
        if not a:
            continue
        url = urljoin(BASE, a["href"])
        ca = cell_link(row, i_course)
        cid = re.search(r"/course/(\d+)", ca["href"]) if ca else None
        due_div = row[i_due].find(attrs={"title": True}) if i_due is not None else None
        due = parse_date(due_div["title"] if due_div else cell_text(row, i_due), today)
        out.append(Event(title=clean(a.get_text(" ")), url=url,
                         course=clean(ca.get_text(" ")) if ca else cell_text(row, i_course),
                         course_id=int(cid.group(1)) if cid else None, due=due, kind=_kind(url)))
    return out


@dataclass
class Homework:
    id: int
    title: str
    opens: dt.datetime | None
    due: dt.datetime | None
    submitted: bool
    score: str
    group: bool
    course_id: int | None = None
    course: str = ""

    @property
    def url(self) -> str:
        return f"{BASE}/course/homework/{self.id}"

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("opens", "due"):
            d[k] = d[k].isoformat(sep=" ") if d[k] else None
        d["url"] = self.url
        return d


def homework_list(html: str, today: dt.date | None = None) -> list[Homework]:
    """Rows of a course's homework list (/course/homeworkList/<course>)."""
    doc = soup(html)
    heads, rows = table(doc, "homeworkListTable")
    i_title = title_col(heads)
    i_open, i_due = col(heads, "col-date", 0), col(heads, "col-date", -1)
    i_sub = col(heads, "col-char2")
    char4 = [i for i, h in enumerate(heads) if "col-char4" in h]
    i_group = next((i for i in char4 if i_open is not None and i < i_open), None)
    i_score = next((i for i in char4 if i_sub is not None and i > i_sub), None)
    out = []
    for row in rows:
        a = cell_link(row, i_title)
        m = re.search(r"/course/homework/(\d+)", a["href"]) if a else None
        if not m:
            continue
        sub_cell = row[i_sub] if i_sub is not None else None
        out.append(Homework(
            id=int(m.group(1)),
            title=clean(a.get("title") or a.get_text(" ")),
            opens=parse_date(cell_text(row, i_open), today) if i_open != i_due else None,
            due=parse_date(cell_text(row, i_due), today),
            submitted=bool(sub_cell and sub_cell.select_one(".fa-check")),
            score=cell_text(row, i_score),
            group=bool(cell_text(row, i_group)),
        ))
    return out


# ---------------------------------------------------------------- announcements / materials

@dataclass
class Bulletin:
    title: str
    content_url: str
    date: str
    author: str = ""
    course: str = ""
    course_id: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def bulletins(html: str) -> list[Bulletin]:
    """Announcement rows from a course's bulletin page or /dashboard/latestBulletin."""
    doc = soup(html)
    heads, rows = table(doc, "bulletinMgrTable")
    i_title, i_date = title_col(heads), col(heads, "col-date")
    i_author, i_course = col(heads, "col-name"), col(heads, "col-char7")
    out = []
    for row in rows:
        a = row[i_title].select_one("a.fs-bulletin-item[data-url]") if i_title < len(row) else None
        if not a:
            continue
        ca = cell_link(row, i_course)
        cid = re.search(r"/course/(\d+)", ca["href"]) if ca else None
        if not cid:
            cid = re.search(r"pageId=course\.(\d+)", a["data-url"])
        out.append(Bulletin(
            title=clean(a.get("data-modal-title") or a.get_text(" ")),
            content_url=urljoin(BASE, a["data-url"]),
            date=cell_text(row, i_date),
            author=cell_text(row, i_author),
            course=clean(ca.get_text(" ")) if ca else "",
            course_id=int(cid.group(1)) if cid else None,
        ))
    return out


@dataclass
class Material:
    title: str
    url: str
    kind: str
    author: str
    updated: str

    def to_dict(self) -> dict:
        return asdict(self)


_MATERIAL_ICONS = {"fa-file-pdf": "pdf", "fa-file-video": "video", "fa-file-alt": "page",
                   "fa-link": "link", "fa-file-powerpoint": "slides", "fa-file-word": "doc",
                   "fa-file-archive": "archive", "fa-file-image": "image", "fa-file": "file"}


def materials(html: str) -> list[Material]:
    """Rows of a course's material list (/course/material/<course>)."""
    doc = soup(html)
    heads, rows = table(doc, "materialListTable")
    i_title, i_author, i_date = title_col(heads), col(heads, "col-name"), col(heads, "col-date")
    out = []
    for row in rows:
        a = cell_link(row, i_title)
        if not a:
            continue
        icon = a.select_one(".fs-iconfont")
        kind = next((v for k, v in _MATERIAL_ICONS.items() if icon and k in _classes(icon)), "other")
        out.append(Material(title=clean(a.get_text(" ")), url=urljoin(BASE, a["href"]), kind=kind,
                            author=cell_text(row, i_author), updated=cell_text(row, i_date)))
    return out


# ---------------------------------------------------------------- page content

@dataclass
class Attachment:
    name: str
    url: str
    size: str = ""


def attachments(html: str, base_url: str = BASE) -> list[Attachment]:
    """Downloadable files linked from a page (homework attachments, material downloads, ...)."""
    doc = soup(html)
    out, seen = [], set()
    for a in doc.find_all("a", href=True):
        href = a["href"]
        if not re.search(r"/filedownload/\d+|/media/docDownload/\d+|/sys/read_attach", href):
            continue
        url = urljoin(base_url, href)
        if url in seen:
            continue
        seen.add(url)
        hint = a.select_one(".fs-hint")
        size = clean(hint.get_text()).strip("()") if hint else ""
        if hint:
            hint.extract()
        out.append(Attachment(name=clean(a.get_text(" ")), url=url, size=size))
    return out


def main_content(html: str) -> Tag:
    """The page's own content, without the site navigation, course sidebar, dialogs and the
    mobile-only duplicates (.visible-xs*) of text that is already shown."""
    doc = soup(html)
    main = doc.select_one("#page-main .col-md-9") or doc.select_one("#page-main") or doc.body or doc
    for junk in main.select("script, style, noscript, svg, .modal, [class*='-breadcrumb'], "
                            ".visible-xs, .visible-xs-block"):
        junk.decompose()
    return main


_BLOCK = {"address", "article", "aside", "blockquote", "dd", "div", "dl", "dt", "fieldset", "figure",
          "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav",
          "ol", "p", "pre", "section", "table", "tr", "ul"}
_PARAGRAPH = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dl", "pre", "blockquote"}
_PARA = "\x00"  # marks a paragraph break (blank line) in the intermediate text


def html_to_text(node: Tag, base_url: str = BASE, links: bool = True) -> str:
    """Readable text that keeps inline content on one line.

    Block elements start new lines, paragraphs/lists/tables are separated by a blank line,
    <dt>/<dd> pairs become 'term: value', list items get '- ', and with links=True each
    link is followed by <absolute url> unless its text already is the URL.
    """
    from bs4 import Comment, NavigableString

    parts: list[str] = []

    def walk(el: Tag) -> None:
        for child in el.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                parts.append(re.sub(r"\s+", " ", str(child)))
                continue
            name = child.name
            if name in ("script", "style", "noscript", "svg"):
                continue
            if name == "br":
                parts.append("\n")
                continue
            if name == "dd" and "".join(parts[-4:]).rstrip().endswith(":"):
                walk(child)  # the value continues the 'term: ' line
                parts.append("\n")
                continue
            block = name in _BLOCK
            if block:
                parts.append(_PARA if name in _PARAGRAPH else "\n")
            if name == "li":
                parts.append("- ")
            walk(child)
            if name == "a" and links and child.get("href"):
                href = child["href"]
                text = clean(child.get_text())
                if not href.startswith(("#", "javascript:")):
                    url = urljoin(base_url, href)
                    if text not in (url, href):
                        parts.append(f" <{url}>")
            if name == "dt":
                parts.append(": ")
            elif block:
                parts.append(_PARA if name in _PARAGRAPH else "\n")

    walk(node)
    out: list[str] = []
    bullet = ""
    for line in "".join(parts).replace(_PARA, "\n" + _PARA + "\n").split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line == ":":
            continue
        if line == "-":  # a list item whose content starts with a block: join it to that block
            bullet = "- "
            continue
        if line == _PARA:  # only paragraph-level elements produce blank lines
            if out and out[-1] and not bullet:
                out.append("")
            continue
        if not line:
            continue
        line, bullet = bullet + line, ""
        last = next((x for x in reversed(out) if x), None)
        if line == last:
            continue  # the same text rendered twice (e.g. a heading repeated in the page)
        out.append(line)
    return "\n".join(out).strip() + "\n"


def render_text(node: Tag, base_url: str = BASE, links: bool = False) -> str:
    """Readable text of an HTML node; with links=True every link is followed by <url>."""
    node = soup(str(node))
    for tag in node(["script", "style", "noscript", "svg"]):
        tag.decompose()
    if links:
        for a in node.find_all("a", href=True):
            href = a["href"]
            if href.startswith(("#", "javascript:")):
                continue
            a.append(f" <{urljoin(base_url, href)}>")
    out, blank = [], False
    for line in (line.strip() for line in node.get_text("\n").splitlines()):
        if line:
            out.append(line)
            blank = False
        elif not blank:
            out.append("")
            blank = True
    return "\n".join(out).strip() + "\n"


def page_title(html: str) -> str:
    t = soup(html).title
    return clean(t.get_text()).split(" | ")[0] if t else ""


def definition_list(html: str) -> dict[str, str]:
    """Key/value pairs of the first <dl> (e.g. homework type, opening time, deadline)."""
    dl = soup(html).find("dl")
    out = {}
    if dl:
        for dt_tag in dl.find_all("dt"):
            dd = dt_tag.find_next_sibling("dd")
            out[clean(dt_tag.get_text())] = clean(dd.get_text(" ")) if dd else ""
    return out


@dataclass
class SubmitForm:
    action: str
    csrf: str
    title: str
    upload_url: str
    fetch_url: str
    check_url: str | None = None
    extra: dict = field(default_factory=dict)


def _js_url(text: str, key: str) -> str | None:
    # The upload widget's config is JSON escaped inside the HTML: uploadUrl\":\"\\/ajax\\/...\"
    m = re.search(key + r'[\\"]*:[\\"]*(/?[\\/]*ajax[^"]*?)\\*"', text)
    if not m:
        return None
    from html import unescape

    return unescape(m.group(1).replace("\\", ""))


def submit_form(form_html: str) -> SubmitForm:
    """Fields of the homework submission dialog (/homework/editReport/?homeworkId=...)."""
    from html import unescape

    action = re.search(r"<form id='media-edit-form' action='([^']+)'", form_html)
    csrf = re.search(r"name='anticsrf' value='([^']+)'", form_html)
    title = re.search(r"name='title' class='[^']*' value='([^']*)'", form_html)
    upload, fetch = _js_url(form_html, "uploadUrl"), _js_url(form_html, "fetchUrl")
    if not (action and csrf and upload and fetch):
        raise ValueError("the submission form looks different than expected")
    check = re.search(r'url: "(/ajax/sys.pages.homework_report/checkSubmitTime/[^"]+)"', form_html)
    return SubmitForm(action=unescape(action.group(1)), csrf=csrf.group(1),
                      title=unescape(title.group(1)) if title else "",
                      upload_url=upload, fetch_url=fetch,
                      check_url=unescape(check.group(1)) if check else None)

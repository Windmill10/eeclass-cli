"""eeclass: NTHU eeclass from the command line."""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import re
import sys
from pathlib import Path

import requests

from . import __version__, api, fmt, parse
from .session import (
    START,
    Client,
    EeclassError,
    LoginError,
    Paths,
    SessionExpired,
    forget_password,
    open_in_browser,
    saved_password,
)

FILE_URL = re.compile(r"/filedownload/\d+|/media/docDownload/\d+|/sys/read_attach")


def err(msg: str) -> None:
    print(msg, file=sys.stderr)


def emit_json(items) -> None:
    print(json.dumps([i.to_dict() if hasattr(i, "to_dict") else i for i in items],
                     ensure_ascii=False, indent=2))


def is_location(target: str) -> bool:
    """A URL or an eeclass path, as opposed to a course name / ID."""
    return bool(re.match(r"https?://", target)) or target.startswith("/")


# ---------------------------------------------------------------- account

LOGIN_STEPS = """\
1. Log in to eeclass in your browser{opened}
     {url}
2. On the eeclass page, open the developer tools: F12, or Cmd+Option+I on a Mac.
3. Chrome, Edge:  Application > Cookies > https://eeclass.nthu.edu.tw
   Firefox:       Storage > Cookies > https://eeclass.nthu.edu.tw
4. Copy the value of PHPSESSID and paste it here. It works like a password: do not share it.
"""


def interactive_login(client: Client, browser: bool = True) -> None:
    opened = browser and open_in_browser(START)
    err(LOGIN_STEPS.format(url=START, opened=" (the page is opening now):" if opened else ":"))
    client.login(getpass.getpass("PHPSESSID (hidden as you paste): "))


def cmd_login(args, client: Client) -> int:
    if not sys.stdin.isatty():
        client.login(sys.stdin.readline())
    else:
        if not args.force:
            try:
                client.ensure_login()
                print("Already logged in.")
                return 0
            except SessionExpired:
                pass
        interactive_login(client, browser=not args.no_browser)
    print("Logged in. Try: eeclass todo")
    where = saved_password(client.paths)
    if where:
        print(f"\nAn older version saved your NTHU password in {where}. It is not used any more; "
              "delete it with: eeclass forget-password")
    return 0


def cmd_logout(args, client: Client) -> int:
    client.paths.cookies.unlink(missing_ok=True)
    print("Logged out (session cookie deleted).")
    return 0


def cmd_forget_password(args, client: Client) -> int:
    where = forget_password(client.paths)
    print(f"Deleted the NTHU password an older version saved in {where}." if where
          else "No password from an older version is saved.")
    return 0


def cmd_status(args, client: Client) -> int:
    ok = client.paths.cookies.exists() and client.session_valid()
    print(f"Session: {'valid' if ok else 'not logged in (run: eeclass login)'}")
    print(f"Files:   {client.paths.root}")
    where = saved_password(client.paths)
    if where:
        print(f"Note:    an older version saved your password in {where}; delete it with: eeclass forget-password")
    return 0 if ok else 1


# ---------------------------------------------------------------- lists

def cmd_courses(args, client: Client) -> int:
    items = api.courses(client)
    if args.json:
        emit_json(items)
        return 0
    fmt.table(["ID", "Code", "Course", "Teacher"],
              [[c.id, c.code, f"{c.zh} {c.en}".strip(), c.teacher] for c in items], flex=2)
    print("\nUse a course by ID, code, or part of its name, e.g.  eeclass hw "
          f"{items[0].id}  or  eeclass hw {items[0].short[:2] or items[0].id}")
    return 0


def _status(submitted: bool | None, due: dt.datetime | None, kind: str = "homework") -> str:
    if kind != "homework" or submitted is None:
        return ""
    if submitted:
        return "submitted"
    return "MISSING" if due and due < dt.datetime.now() else "not submitted"


def cmd_todo(args, client: Client) -> int:
    events = api.todo(client)
    shown = [e for e in events if args.all or not e.submitted]
    if args.json:
        emit_json(shown)
        return 0
    hidden = len(events) - len(shown)
    if not shown:
        print("Nothing due." + (f" ({hidden} submitted item(s) hidden; --all shows them)" if hidden else ""))
        return 0
    rows = [[fmt.when(e.due), fmt.relative(e.due), parse.split_name(e.course)[0] or e.course,
             e.title, _status(e.submitted, e.due, e.kind), e.homework_id or e.kind]
            for e in shown]
    fmt.table(["Due", "Left", "Course", "Title", "Status", "ID"], rows, flex=3)
    if hidden:
        print(f"\n{hidden} submitted item(s) hidden; eeclass todo --all shows them.")
    print("Details: eeclass show <ID>    Submit: eeclass submit <ID> <file>...")
    return 0


def cmd_hw(args, client: Client) -> int:
    all_courses = api.courses(client)
    targets = [api.resolve_course(client, args.course, all_courses)] if args.course else all_courses
    items = []
    for c in targets:
        items.extend(api.homework(client, c))
    if args.json:
        emit_json(items)
        return 0
    if not items:
        print("No homework.")
        return 0
    head = ["ID", "Title", "Due", "Status", "Score"]
    rows = [[h.id, h.title + (" (group)" if h.group else ""), fmt.when(h.due),
             _status(h.submitted, h.due), h.score] for h in items]
    if not args.course:
        head.insert(1, "Course")
        for r, h in zip(rows, items):
            r.insert(1, parse.split_name(h.course)[0] or h.course)
    fmt.table(head, rows, flex=2 if not args.course else 1)
    print("\nDetails: eeclass show <ID>")
    return 0


def cmd_show(args, client: Client) -> int:
    target = args.target
    if not (is_location(target) or target.isdigit()):
        raise EeclassError("give a homework ID (from eeclass todo / hw) or an eeclass URL")
    url = client.url(target if is_location(target) else f"/course/homework/{target}")
    html = client.page(url)
    title = parse.page_title(html)
    body = parse.html_to_text(parse.main_content(html), url, links=True)
    if body.startswith(title + "\n"):
        body = body[len(title):].lstrip("\n")
    print(title)
    print(url)
    print()
    print(body, end="")
    files = parse.attachments(html, url)
    if files:
        print("\nAttachments:")
        for i, a in enumerate(files, 1):
            print(f"  {i}. {a.name}" + (f" ({a.size})" if a.size else "") + f"\n     {a.url}")
        print(f"\nDownload them: eeclass download {target}")
    hw = re.search(r"/course/homework/(\d+)", url)
    if hw and re.search(r"editReport/\?homeworkId=" + hw.group(1), html):
        print(f"Submit: eeclass submit {hw.group(1)} <file>...")
    return 0


def cmd_news(args, client: Client) -> int:
    course_ref, item = args.course, args.item
    if course_ref and item is None and course_ref.isdigit() and len(course_ref) <= 3:
        course_ref, item = None, int(course_ref)  # `eeclass news 3` = item 3 of all courses
    course = api.resolve_course(client, course_ref) if course_ref else None
    limit = max(args.limit, item or 0)
    items = api.bulletins(client, course, limit)
    if item is not None:
        if not 1 <= item <= len(items):
            raise EeclassError(f"there is no announcement #{item} (the list has {len(items)})")
        b = items[item - 1]
        text, files = api.bulletin_content(client, b)
        print(b.title)
        print(" | ".join(x for x in (b.date, parse.split_name(b.course)[0] or b.course, b.author) if x))
        print()
        print(text, end="")
        if files:
            print("\nAttachments:")
            for a in files:
                print(f"  {a.name}" + (f" ({a.size})" if a.size else "") + f"\n     {a.url}")
            print("\nDownload one: eeclass download '<url>'")
        return 0
    if args.json:
        emit_json(items)
        return 0
    if not items:
        print("No announcements.")
        return 0
    rows = [[i, b.date, parse.split_name(b.course)[0] or b.course, b.title] for i, b in enumerate(items, 1)]
    fmt.table(["#", "Date", "Course", "Title"], rows, flex=3)
    hint = f"eeclass news {course_ref} <#>" if course_ref else "eeclass news <#>"
    print(f"\nRead one: {hint}")
    return 0


def cmd_materials(args, client: Client) -> int:
    course = api.resolve_course(client, args.course)
    items = api.materials(client, course)
    if args.json:
        emit_json(items)
        return 0
    if not items:
        print("No materials.")
        return 0
    fmt.table(["#", "Updated", "Type", "Title", "By"],
              [[i, m.updated, m.kind, m.title, m.author] for i, m in enumerate(items, 1)], flex=3)
    print(f"\nDownload all: eeclass download {args.course}    Just one: eeclass download {args.course} <#>")
    return 0


# ---------------------------------------------------------------- download

def _fetch_all(client: Client, files: list[tuple[str, str]], dest: Path, force: bool,
               taken: set[Path]) -> tuple[int, int, int]:
    """Download (url, fallback name) pairs into dest; returns (new, unchanged, failed)."""
    new = same = failed = 0
    for url, fallback in files:
        try:
            path, status, n = api.download(client, url, dest, fallback, force, taken)
        except EeclassError as e:
            err(f"  failed     {fallback or url}: {e}")
            failed += 1
            continue
        if status == "downloaded":
            new += 1
        else:
            same += 1
        print(f"  {status:<10} {path} ({fmt.size(n)})")
    return new, same, failed


def cmd_download(args, client: Client) -> int:
    target, force, taken = args.target, args.force, set()
    out_dir = Path(args.dir) if args.dir else None
    if is_location(target):
        url = client.url(target)
        if FILE_URL.search(url):
            new, same, failed = _fetch_all(client, [(url, "")], out_dir or Path("."), force, taken)
        else:
            files = api.page_attachments(client, url)
            if not files:
                print("That page has no downloadable files.")
                return 1
            new, same, failed = _fetch_all(client, [(a.url, a.name) for a in files],
                                           out_dir or Path("."), force, taken)
        return _summary(new, same, failed)

    items = api.courses(client)
    hits = parse.match_course(items, target)
    if target.isdigit() and not hits:  # a homework ID
        files = api.page_attachments(client, f"/course/homework/{target}")
        if not files:
            print("That homework has no attachments.")
            return 1
        return _summary(*_fetch_all(client, [(a.url, a.name) for a in files], out_dir or Path("."),
                                    force, taken))

    course = api.resolve_course(client, target, items)
    mats = api.materials(client, course)
    if args.item is not None:
        if not 1 <= args.item <= len(mats):
            raise EeclassError(f"there is no material #{args.item} (the course has {len(mats)}; "
                               f"see eeclass materials {target})")
        mats = [mats[args.item - 1]]
        dest = out_dir or Path(".")
    else:
        dest = out_dir or Path(api.safe_name(course.short))
        print(f"Downloading materials of {course.name} into {dest}/")
    totals = [0, 0, 0]
    nothing = []
    for m in mats:
        files = api.page_attachments(client, m.url)
        if not files:
            nothing.append(m)
            continue
        # The material's own "download" link is labelled 下載; name it after the material instead.
        pairs = [(a.url, m.title if "/media/docDownload/" in a.url else a.name or m.title) for a in files]
        for i, n in enumerate(_fetch_all(client, pairs, dest, force, taken)):
            totals[i] += n
    if args.homework and args.item is None:
        for h in api.homework(client, course):
            files = api.page_attachments(client, h.url)
            if files:
                hw_dir = dest / "homework" / api.safe_name(h.title)
                for i, n in enumerate(_fetch_all(client, [(a.url, a.name) for a in files], hw_dir,
                                                 force, taken)):
                    totals[i] += n
    if nothing:
        print(f"\nNo file to download for {len(nothing)} item(s) (videos or web pages), open them online:")
        for m in nothing:
            print(f"  {m.title}  {m.url}")
    return _summary(*totals)


def _summary(new: int, same: int, failed: int) -> int:
    print(f"\n{new} downloaded, {same} already up to date" + (f", {failed} failed" if failed else "") + ".")
    return 1 if failed else 0


# ---------------------------------------------------------------- submit

def cmd_submit(args, client: Client) -> int:
    files = [Path(f) for f in args.files]
    for f in files:
        if not f.is_file():
            raise EeclassError(f"not a file: {f}")
    sub = api.Submission(client, args.homework_id)
    print(f"Homework: {sub.title}")
    if sub.deadline:
        print(f"Deadline: {sub.deadline}")
    print("Files:")
    for f in files:
        print(f"  {f.name}  ({fmt.size(f.stat().st_size)})")
        if f.stat().st_size > sub.max_bytes:
            raise EeclassError(f"{f.name} is larger than eeclass's {fmt.size(sub.max_bytes)} per-file limit")
    if args.message:
        print(f"Message: {args.message}")
    if args.dry_run:
        print("\nDry run: nothing uploaded or submitted.")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            raise EeclassError("not submitting without confirmation; add --yes to submit non-interactively")
        if input(f"\nSubmit {len(files)} file(s) to \"{sub.title}\"? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Cancelled; nothing uploaded.")
            return 1
    for f in files:
        print(f"Uploading {f.name} ...")
        sub.upload(f)
    uploaded = sub.uploaded()
    if len(uploaded) != len(files):
        raise EeclassError(f"uploaded {len(files)} file(s) but eeclass lists {len(uploaded)}; "
                           "nothing was submitted, please try again")
    print("Submitting ...")
    sub.submit(args.message or "")
    ok = sub.confirmed()
    if ok:
        print(f"Done: eeclass now marks \"{sub.title}\" as submitted.")
        return 0
    print("eeclass accepted the request, but the homework list does not show it as submitted yet. "
          f"Please check the page: {sub.page_url}")
    return 1


# ---------------------------------------------------------------- raw access

def cmd_get(args, client: Client) -> int:
    r = client.get(args.target, timeout=120)
    if r.status_code >= 400:
        err(f"HTTP {r.status_code} for {r.url}")
    if args.output:
        Path(args.output).write_bytes(r.content)
        err(f"saved {len(r.content)} bytes to {args.output} ({r.headers.get('Content-Type', '?')})")
    elif args.text or args.links:
        sys.stdout.write(parse.render_text(parse.soup(r.text), r.url, args.links))
    else:
        sys.stdout.write(r.text)
    return 0 if r.status_code < 400 else 1


def cmd_cookiejar(args, client: Client) -> int:
    client.ensure_login()
    print(client.paths.cookies)
    return 0


# ---------------------------------------------------------------- main

EXAMPLES = """\
examples:
  eeclass login                        log in with the session of your browser
  eeclass todo                         upcoming deadlines you have not submitted yet
  eeclass courses                      your courses this semester
  eeclass hw "data structures"         homework of a course (ID, code or part of the name)
  eeclass show 71234                   a homework's details and attachments
  eeclass news                         latest announcements; eeclass news 2 reads #2
  eeclass materials 34567              course materials
  eeclass download 34567               download all materials of a course (or: ... 34567 3 for #3)
  eeclass submit 71234 report.pdf      submit files to a homework (asks first)
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="eeclass", description="NTHU eeclass from the command line.",
                                epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"eeclass-cli {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="<command>")

    def add(name, fn, help, **kw):
        sp = sub.add_parser(name, help=help, description=help, **kw)
        sp.set_defaults(fn=fn)
        return sp

    sp = add("login", cmd_login, "log in with the session of your browser (shows how)")
    sp.add_argument("--force", action="store_true", help="log in even if the session is valid")
    sp.add_argument("--no-browser", action="store_true", help="do not open the login page")
    sp = add("todo", cmd_todo, "upcoming deadlines across all courses (submitted ones hidden)")
    sp.add_argument("-a", "--all", action="store_true", help="also show items you already submitted")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp = add("courses", cmd_courses, "list your courses")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp = add("hw", cmd_hw, "list homework with deadlines, submission state and scores")
    sp.add_argument("course", nargs="?", help="course ID, code or part of the name (default: all)")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp = add("show", cmd_show, "show a homework (by ID) or any eeclass page, with its attachments")
    sp.add_argument("target", help="homework ID, or an eeclass URL / path")
    sp = add("news", cmd_news, "list announcements, or read one by its number")
    sp.add_argument("course", nargs="?", help="course (default: all courses)")
    sp.add_argument("item", nargs="?", type=int, help="number from the list to read in full")
    sp.add_argument("-n", "--limit", type=int, default=15, help="how many to list (default 15)")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp = add("materials", cmd_materials, "list a course's materials (slides, documents, videos)")
    sp.add_argument("course", help="course ID, code or part of the name")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp = add("download", cmd_download, "download a course's materials, a page's attachments, or one file")
    sp.add_argument("target", help="course (all its materials), homework ID, eeclass page URL, or file URL")
    sp.add_argument("item", nargs="?", type=int, help="with a course: only material number # from eeclass materials")
    sp.add_argument("-d", "--dir", help="destination folder (default: the course name, or here)")
    sp.add_argument("--homework", action="store_true", help="with a course: also homework attachments")
    sp.add_argument("-f", "--force", action="store_true", help="re-download files that already exist")
    sp = add("submit", cmd_submit, "submit files to a homework (shows a summary and asks first)")
    sp.add_argument("homework_id", type=int, help="homework ID (from eeclass todo / hw)")
    sp.add_argument("files", nargs="+", help="files to hand in")
    sp.add_argument("-m", "--message", help="text to put in the submission's content field")
    sp.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    sp.add_argument("--dry-run", action="store_true", help="check everything but upload nothing")
    add("logout", cmd_logout, "delete the saved session")
    add("forget-password", cmd_forget_password, "delete the NTHU password that version 0.1 saved")
    add("status", cmd_status, "show whether the session is valid and where files are kept")
    sp = add("get", cmd_get, "fetch any eeclass page or file as-is (for scripts)")
    sp.add_argument("target", help="eeclass path like /course/34567, or a full URL")
    sp.add_argument("-o", "--output", help="write the raw bytes to this file")
    sp.add_argument("-t", "--text", action="store_true", help="print the page as readable text")
    sp.add_argument("-l", "--links", action="store_true", help="like --text, with <url> after each link")
    add("cookiejar", cmd_cookiejar, "check the session and print the cookie file path (for curl -b)")
    return p


def _fix_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if os.name == "nt":
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> None:
    _fix_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        parser.print_help()
        sys.exit(0)
    try:
        client = Client(Paths())
        try:
            code = args.fn(args, client)
        except SessionExpired as e:
            if client.posted:
                # Running the command again could hand in the same files twice.
                raise LoginError(f"{e}. It ended partway through; run eeclass login, then check the "
                                 "homework page before submitting again") from e
            if not sys.stdin.isatty():
                raise LoginError(f"{e}; run: eeclass login") from e
            err(f"eeclass: {e}.")
            interactive_login(client)
            code = args.fn(args, client)
    except KeyboardInterrupt:
        err("Interrupted.")
        sys.exit(130)
    except LoginError as e:
        err(f"eeclass: {e}")
        sys.exit(2)
    except EeclassError as e:
        err(f"eeclass: {e}")
        sys.exit(1)
    except requests.RequestException as e:
        err(f"eeclass: could not reach eeclass ({e.__class__.__name__}). Check your network and try again.")
        sys.exit(1)
    sys.exit(code or 0)


if __name__ == "__main__":
    main()

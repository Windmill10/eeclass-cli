"""Credentials, login and the HTTP session for NTHU eeclass.

eeclass logs students in through the NTHU Academic Information System OAuth
(oauth.ccxp.nthu.edu.tw). Its login form has a 4-digit image captcha, which is
read with ddddocr; a misread captcha is simply retried, while any other
rejection (wrong password, locked account) stops immediately so repeated
attempts can never lock the account.

Where the password is stored:
  macOS          the login Keychain (service "eeclass-nthu", account = student ID)
  Windows/Linux  the system keyring when one is available (Windows Credential
                 Manager, GNOME Keyring / KWallet), otherwise a file readable
                 only by you (mode 600) in the state directory
The session cookies are kept in <state dir>/cookies.txt (Netscape format, so
`curl -b` can use them).
"""

from __future__ import annotations

import contextlib
import getpass
import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin

import requests
from filelock import FileLock

from . import __version__

BASE = "https://eeclass.nthu.edu.tw"
OAUTH = "https://oauth.ccxp.nthu.edu.tw/v1.1/"
SERVICE = "eeclass-nthu"
USER_AGENT = f"eeclass-cli/{__version__} (+https://github.com/Windmill10/eeclass-cli)"
MAX_CAPTCHA_TRIES = 8
TIMEOUT = 30


class EeclassError(Exception):
    """An error with a message meant for the user."""


class LoginError(EeclassError):
    """Login failed in a way the user has to fix (wrong password, locked account, ...)."""


class NoCredentials(LoginError):
    """No student ID / password has been saved yet."""


def state_dir() -> Path:
    if os.environ.get("EECLASS_HOME"):
        return Path(os.environ["EECLASS_HOME"]).expanduser()
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home()) / "eeclass"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "eeclass"


class Paths:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else state_dir()
        self.cookies = self.root / "cookies.txt"
        self.lock = self.root / "login.lock"
        self.credentials = self.root / "credentials"
        self.config = self.root / "config.json"
        self.last_failure = self.root / "last_login_failure.html"

    def ensure(self) -> None:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)


def _private_write(path: Path, text: str) -> None:
    """Write a file that only the current user can read."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    if os.name != "nt":
        os.chmod(path, 0o600)


# ---------------------------------------------------------------- credentials

def _use_keychain() -> bool:
    return sys.platform == "darwin" and shutil.which("security") is not None


def _keyring():
    """The keyring module when the OS offers a real backend, else None (e.g. WSL, headless Linux)."""
    if sys.platform == "darwin":
        return None
    try:
        import keyring
        from keyring.backends import fail

        backend = keyring.get_keyring()
    except Exception:
        return None
    if isinstance(backend, fail.Keyring) or getattr(backend, "backends", None) == []:
        return None
    return keyring


def read_config(paths: Paths) -> dict:
    try:
        return json.loads(paths.config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _keychain_read(sid: str | None) -> tuple[str, str] | None:
    account = ["-a", sid] if sid else []
    try:
        meta = subprocess.run(["security", "find-generic-password", "-s", SERVICE, *account],
                              capture_output=True, text=True, check=True).stdout
        pw = subprocess.run(["security", "find-generic-password", "-s", SERVICE, *account, "-w"],
                            capture_output=True, text=True, check=True).stdout.rstrip("\n")
    except subprocess.CalledProcessError:
        return None
    m = re.search(r'"acct"<blob>="([^"]*)"', meta)
    return (m.group(1), pw) if m else None


def load_credentials(paths: Paths) -> tuple[str, str]:
    cfg = read_config(paths)
    store, sid = cfg.get("store"), cfg.get("id")
    if store == "keyring":
        kr = _keyring()
        if kr and sid:
            try:
                pw = kr.get_password(SERVICE, sid)
            except Exception as e:
                raise LoginError(f"could not read your password from the system keyring: {e}") from e
            if pw:
                return sid, pw
        raise NoCredentials("your saved password is no longer in the system keyring")
    if store in (None, "keychain") and _use_keychain():
        found = _keychain_read(sid)
        if found:
            return found
        if store == "keychain":
            raise NoCredentials("your saved password is no longer in the macOS Keychain")
    if paths.credentials.exists():
        if os.name != "nt" and paths.credentials.stat().st_mode & 0o077:
            raise LoginError(f"{paths.credentials} is readable by other users; run: chmod 600 {paths.credentials}")
        data = json.loads(paths.credentials.read_text(encoding="utf-8"))
        return data["id"], data["password"]
    raise NoCredentials("no saved login yet")


def save_credentials(paths: Paths, sid: str | None = None, out=print) -> str:
    """Ask for the student ID and password and store them. Returns where they went."""
    paths.ensure()
    sid = (sid or input("NTHU student ID (學號): ")).strip()
    if not sid:
        raise LoginError("no student ID given")
    if _use_keychain():
        out("Type your NTHU password (the one for 校務資訊系統) at the prompts below.")
        out("It goes straight into your macOS Keychain; this tool never sees it on screen.")
        # -U updates an existing item, -T lets the `security` tool read it back without a GUI
        # prompt, and a trailing -w makes `security` prompt for the password so it never
        # appears in a process list.
        subprocess.run(["security", "add-generic-password", "-U", "-s", SERVICE, "-a", sid,
                        "-T", "/usr/bin/security", "-w"], check=True)
        store = "keychain"
    else:
        pw = getpass.getpass("NTHU password (the one for 校務資訊系統, hidden as you type): ")
        if not pw:
            raise LoginError("no password given")
        store = "file"
        kr = _keyring()
        if kr:
            try:
                kr.set_password(SERVICE, sid, pw)
                store = "keyring"
            except Exception:
                store = "file"
        if store == "file":
            _private_write(paths.credentials, json.dumps({"id": sid, "password": pw}))
        elif paths.credentials.exists():
            paths.credentials.unlink()  # the keyring copy replaces an older plain-file copy
    _private_write(paths.config, json.dumps({"id": sid, "store": store}))
    return store


def forget_credentials(paths: Paths) -> list[str]:
    """Delete the stored password wherever it is. Returns what was removed."""
    removed = []
    sid = read_config(paths).get("id")
    if _use_keychain():
        account = ["-a", sid] if sid else []
        r = subprocess.run(["security", "delete-generic-password", "-s", SERVICE, *account],
                           capture_output=True, text=True)
        if r.returncode == 0:
            removed.append("macOS Keychain item")
    kr = _keyring()
    if kr and sid:
        try:
            kr.delete_password(SERVICE, sid)
            removed.append("system keyring entry")
        except Exception:
            pass
    for path in (paths.credentials, paths.config):
        if path.exists():
            path.unlink()
            removed.append(str(path))
    return removed


# ---------------------------------------------------------------- session

def is_login_url(url: str) -> bool:
    return url.startswith(BASE + "/index/login")


def _page_errors(html: str) -> list[str]:
    from bs4 import BeautifulSoup

    text = BeautifulSoup(html, "html.parser").get_text("\n")
    lines = (line.strip() for line in text.splitlines())
    # Only lines that report a failure: the login form itself also contains the word
    # 驗證碼 (captcha) as a field label, which must not count as a captcha error.
    return [line for line in lines
            if line and re.search(r"錯誤|失敗|鎖|停用|error|fail|invalid|incorrect|wrong|lock", line, re.I)]


def _ocr():
    # ddddocr prints a banner on some versions; keep stdout clean for --json output.
    with contextlib.redirect_stdout(sys.stderr):
        import ddddocr

        return ddddocr.DdddOcr(show_ad=False, beta=True)


class Client:
    """A requests session that keeps eeclass logged in."""

    def __init__(self, paths: Paths | None = None, log=None):
        self.paths = paths or Paths()
        self.paths.ensure()
        self.log = log or (lambda msg: print(msg, file=sys.stderr))
        self.http = requests.Session()
        self.http.headers["User-Agent"] = USER_AGENT
        self.http.cookies = http.cookiejar.MozillaCookieJar(str(self.paths.cookies))
        self._load_cookies()

    def _load_cookies(self) -> None:
        if not self.paths.cookies.exists():
            return
        try:
            self.http.cookies.load(ignore_discard=True, ignore_expires=True)
        except (OSError, http.cookiejar.LoadError):
            # An unreadable jar holds no usable session; the next login rewrites it.
            self.http.cookies.clear()

    def save(self) -> None:
        self.http.cookies.save(ignore_discard=True, ignore_expires=True)
        if os.name != "nt":
            os.chmod(self.paths.cookies, 0o600)

    @staticmethod
    def url(target: str) -> str:
        return target if re.match(r"https?://", target) else urljoin(BASE + "/", target.lstrip("/"))

    def request(self, method: str, target: str, **kw) -> requests.Response:
        """Send a request, logging in first if eeclass redirects to its login page.

        Only GETs are replayed after a login; a POST that hit an expired session raises,
        because its body (e.g. an upload stream) may already be consumed.
        """
        kw.setdefault("timeout", TIMEOUT)
        url = self.url(target)
        r = self.http.request(method, url, **kw)
        if is_login_url(r.url):
            if method.upper() != "GET":
                raise LoginError("the eeclass session expired during the request; run the command again")
            r.close()
            self.login(expired=True)
            r = self.http.request(method, url, **kw)
            if is_login_url(r.url):
                raise LoginError("eeclass still asks for a login after logging in")
        self.save()
        return r

    def get(self, target: str, **kw) -> requests.Response:
        return self.request("GET", target, **kw)

    def post(self, target: str, **kw) -> requests.Response:
        return self.request("POST", target, **kw)

    def page(self, target: str, **kw) -> str:
        """GET a page and return its HTML, raising on HTTP errors."""
        r = self.get(target, **kw)
        if r.status_code >= 400:
            raise EeclassError(f"HTTP {r.status_code} for {r.url}")
        return r.text

    def session_valid(self) -> bool:
        r = self.http.get(BASE + "/dashboard", allow_redirects=False, timeout=TIMEOUT)
        return r.status_code == 200

    def login(self, force: bool = False, expired: bool = False) -> bool:
        """Make sure the session is logged in. Returns True if a new login happened.

        expired: the caller already saw the session expire, so skip the first validity check.
        force: log in again even if the session is valid.
        """
        if not (force or expired) and self.session_valid():
            return False
        self.paths.ensure()
        with FileLock(str(self.paths.lock)):
            if not force:
                # Another process may have logged in while this one waited for the lock.
                self._load_cookies()
                if self.session_valid():
                    return False
            self.http.cookies.clear()
            self._do_login()
            self.save()
        return True

    def _do_login(self) -> None:
        sid, pw = load_credentials(self.paths)
        self.log(f"Logging in to eeclass as {sid} ...")
        ocr = _ocr()
        for attempt in range(1, MAX_CAPTCHA_TRIES + 1):
            r = self.http.get(BASE + "/service/oauthRedir", timeout=TIMEOUT)
            # A still-valid OAuth single-sign-on cookie bounces straight back to eeclass.
            if r.url.startswith(BASE) and not is_login_url(r.url) and self.session_valid():
                return
            m = re.search(r'name="captcha_id" value="([0-9a-f]+)"', r.text)
            if not m:
                self.paths.last_failure.write_text(r.text, encoding="utf-8")
                raise LoginError(f"the NTHU login page looks different than expected ({r.url}); "
                                 f"saved it to {self.paths.last_failure}")
            img = self.http.get(urljoin(OAUTH, "captchaimg.php"), params={"id": m.group(1)},
                                timeout=TIMEOUT).content
            code = re.sub(r"\D", "", ocr.classification(img))
            if len(code) != 4:
                continue
            r = self.http.post(r.url, timeout=TIMEOUT, data={
                "id": sid, "password": pw, "school": "", "cid": "",
                "captcha_id": m.group(1), "captcha": code, "action": "login",
            })
            if r.url.startswith(BASE) and not is_login_url(r.url) and self.session_valid():
                return
            errors = _page_errors(r.text)
            if any("驗證碼" in e or "captcha" in e.lower() for e in errors):
                continue  # OCR misread the captcha; a fresh one comes with the next attempt
            self.paths.last_failure.write_text(r.text, encoding="utf-8")
            raise LoginError("NTHU rejected the login: " + (" | ".join(errors) or "no error message")
                             + "\nCheck your student ID / password (run `eeclass setup` to change them)."
                             + " Not retrying, so the account does not get locked.")
        raise LoginError(f"could not read the login captcha in {MAX_CAPTCHA_TRIES} tries; please run the command again")

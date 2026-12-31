"""Login and the HTTP session for NTHU eeclass.

eeclass logs students in through the NTHU Academic Information System OAuth
(oauth.ccxp.nthu.edu.tw), whose login page is protected by Cloudflare Turnstile. Turnstile
is there to make sure a person logs in, in a normal browser, so that is what happens: you
log in in your own browser and give this tool the resulting session cookie. The tool
reuses it until it expires, and never asks for or stores your password.

The cookies are kept in <state dir>/cookies.txt (Netscape format, so `curl -b` can use
them), readable only by you.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from urllib.parse import urljoin

import requests
from filelock import FileLock

from . import __version__

BASE = "https://eeclass.nthu.edu.tw"
START = BASE + "/service/oauthRedir"
SESSION_COOKIE = "PHPSESSID"
USER_AGENT = f"eeclass-cli/{__version__} (+https://github.com/Windmill10/eeclass-cli)"
TIMEOUT = 30


class EeclassError(Exception):
    """An error with a message meant for the user."""


class LoginError(EeclassError):
    """Login failed in a way the user has to fix."""


class SessionExpired(LoginError):
    """There is no valid session, and only the user can get a new one."""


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

    def ensure(self) -> None:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)


# ---------------------------------------------------------------- passwords saved by 0.1

# Version 0.1 filled in the login form itself and stored the password. Nothing reads it any
# more; this only finds a leftover copy and deletes it when the user asks.
OLD_SERVICE = "eeclass-nthu"


def _old_store(paths: Paths) -> dict:
    try:
        return json.loads(paths.config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def saved_password(paths: Paths) -> str | None:
    """Where version 0.1 left the password, or None. Does not read the password."""
    if sys.platform == "darwin" and shutil.which("security"):
        r = subprocess.run(["security", "find-generic-password", "-s", OLD_SERVICE], capture_output=True,
                           check=False)
        if r.returncode == 0:
            return "the macOS Keychain"
    if _old_store(paths).get("store") == "keyring":
        return "the Windows Credential Manager" if os.name == "nt" else "the system keyring"
    return str(paths.credentials) if paths.credentials.exists() else None


def forget_password(paths: Paths) -> str | None:
    """Delete a password saved by version 0.1. Returns where it was, or None if there was none."""
    where = saved_password(paths)
    if where is None:
        return None
    if where == "the macOS Keychain":
        cmd = ["security", "delete-generic-password", "-s", OLD_SERVICE]
    elif where == "the Windows Credential Manager":
        cmd = ["cmdkey", f"/delete:{OLD_SERVICE}"]
    elif where == "the system keyring":
        cmd = ["secret-tool", "clear", "service", OLD_SERVICE]
    else:
        cmd = None
    if cmd:
        try:
            subprocess.run(cmd, capture_output=True, check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            raise EeclassError(f"could not delete the saved password from {where}; "
                               f"please remove the entry \"{OLD_SERVICE}\" there yourself") from e
    paths.credentials.unlink(missing_ok=True)
    paths.config.unlink(missing_ok=True)
    return where


# ---------------------------------------------------------------- session

def open_in_browser(url: str) -> bool:
    """Open a page in the user's own browser. False if there is no screen to open it on."""
    if os.environ.get("SSH_CONNECTION"):
        return False
    if sys.platform == "linux":
        cmd = Path("/mnt/c/Windows/System32/cmd.exe")
        if os.environ.get("WSL_DISTRO_NAME") and cmd.exists():
            try:
                return subprocess.run([str(cmd), "/c", "start", "", url], cwd="/mnt/c", capture_output=True,
                                      timeout=20, check=False).returncode == 0
            except (OSError, subprocess.SubprocessError):
                return False
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return False
    try:
        return webbrowser.open(url)
    except webbrowser.Error:
        return False


def is_login_url(url: str) -> bool:
    return url.startswith(BASE + "/index/login")


class Client:
    """A requests session that keeps eeclass logged in."""

    def __init__(self, paths: Paths | None = None, log=None):
        self.paths = paths or Paths()
        self.paths.ensure()
        self.log = log or (lambda msg: print(msg, file=sys.stderr))
        self.http = requests.Session()
        self.http.headers["User-Agent"] = USER_AGENT
        self.http.cookies = http.cookiejar.MozillaCookieJar(str(self.paths.cookies))
        self.posted = False  # whether this process has sent eeclass anything but GETs
        self._load_cookies()

    def _load_cookies(self) -> None:
        if not self.paths.cookies.exists():
            return
        self.http.cookies.clear()
        try:
            self.http.cookies.load(ignore_discard=True, ignore_expires=True)
        except (OSError, http.cookiejar.LoadError):
            # An unreadable jar holds no usable session; the next login rewrites it.
            self.http.cookies.clear()

    def save(self) -> None:
        # Create the file private before any cookie is written to it.
        os.close(os.open(self.paths.cookies, os.O_WRONLY | os.O_CREAT, 0o600))
        if os.name != "nt":
            os.chmod(self.paths.cookies, 0o600)
        self.http.cookies.save(ignore_discard=True, ignore_expires=True)

    @staticmethod
    def url(target: str) -> str:
        return target if re.match(r"https?://", target) else urljoin(BASE + "/", target.lstrip("/"))

    def request(self, method: str, target: str, **kw) -> requests.Response:
        """Send a request, renewing the session if eeclass redirects to its login page.

        Only GETs are replayed after a renewal; a POST that hit an expired session raises,
        because its body (e.g. an upload stream) may already be consumed.
        """
        kw.setdefault("timeout", TIMEOUT)
        url = self.url(target)
        self.posted = self.posted or method.upper() != "GET"
        r = self.http.request(method, url, **kw)
        if is_login_url(r.url):
            if method.upper() != "GET":
                raise LoginError("the eeclass session expired during the request; run the command again")
            r.close()
            self.renew()
            r = self.http.request(method, url, **kw)
            if is_login_url(r.url):
                raise LoginError(f"eeclass still asks for a login when opening {url}")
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

    def renew(self) -> None:
        """Pick up a login another process has saved meanwhile, or raise SessionExpired."""
        with FileLock(str(self.paths.lock)):
            self._load_cookies()
        if not self.session_valid():
            raise SessionExpired("not logged in to eeclass, or the session has expired")

    def ensure_login(self) -> None:
        if not self.session_valid():
            self.renew()

    def login(self, value: str) -> None:
        """Use the session cookie of a browser that is logged in to eeclass."""
        value = value.strip().removeprefix(SESSION_COOKIE + "=").strip()
        if not re.fullmatch(r"[A-Za-z0-9,-]+", value):
            raise LoginError(f"that does not look like the value of the {SESSION_COOKIE} cookie")
        self.http.cookies.clear()
        self.http.cookies.set_cookie(requests.cookies.create_cookie(
            SESSION_COOKIE, value, domain="eeclass.nthu.edu.tw", path="/", secure=True))
        if not self.session_valid():
            raise LoginError("eeclass does not accept that cookie as a logged-in session. Check that the browser "
                             "shows you as logged in, and copy the cookie of eeclass.nthu.edu.tw, not of oauth.ccxp")
        with FileLock(str(self.paths.lock)):
            self.save()

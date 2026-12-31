import http.cookiejar

import pytest

from eeclass_cli import cli, session
from eeclass_cli.session import Client, LoginError, Paths, SessionExpired


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Run a command whose first attempt finds the session expired."""
    monkeypatch.setenv("EECLASS_HOME", str(tmp_path))
    logins = []
    monkeypatch.setattr(cli, "interactive_login", lambda client: logins.append(1))

    def go(tty, posted=False):
        calls = []

        def cmd(args, client):
            calls.append(1)
            if len(calls) == 1:
                client.posted = posted
                raise SessionExpired("session expired")
            return 0

        monkeypatch.setattr(cli, "cmd_courses", cmd)
        monkeypatch.setattr("sys.stdin.isatty", lambda: tty, raising=False)
        with pytest.raises(SystemExit) as e:
            cli.main(["courses"])
        return e.value.code, len(calls), len(logins)

    return go


def test_expired_session_logs_in_and_reruns(run):
    assert run(tty=True) == (0, 2, 1)


def test_expired_session_without_a_terminal_only_reports(run, capsys):
    assert run(tty=False) == (2, 1, 0)
    assert "run: eeclass login" in capsys.readouterr().err


def test_never_reruns_after_something_was_posted(run, capsys):
    assert run(tty=True, posted=True) == (2, 1, 0)
    assert "check the homework page" in capsys.readouterr().err


def test_cookie_value_is_checked(tmp_path, monkeypatch):
    client = Client(Paths(tmp_path))
    monkeypatch.setattr(Client, "session_valid", lambda self: True)
    client.login(" PHPSESSID=abc123 \n")
    jar = http.cookiejar.MozillaCookieJar(str(client.paths.cookies))
    jar.load(ignore_discard=True, ignore_expires=True)
    assert [(c.name, c.value, c.domain, c.secure) for c in jar] == [("PHPSESSID", "abc123", "eeclass.nthu.edu.tw", True)]
    for bad in ("", "abc; other=1", "a b"):
        with pytest.raises(LoginError, match="does not look like"):
            client.login(bad)


def test_rejected_cookie_is_not_saved(tmp_path, monkeypatch):
    client = Client(Paths(tmp_path))
    monkeypatch.setattr(Client, "session_valid", lambda self: False)
    with pytest.raises(LoginError, match="does not accept"):
        client.login("abc123")
    assert not client.paths.cookies.exists()


def test_piped_cookie_never_opens_a_browser(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EECLASS_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "open_in_browser", lambda url: pytest.fail("opened a browser"))
    monkeypatch.setattr(Client, "session_valid", lambda self: True)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("abc123\n"))
    with pytest.raises(SystemExit) as e:
        cli.main(["login"])
    assert e.value.code == 0
    out = capsys.readouterr()
    assert "Logged in" in out.out and "abc123" not in out.out + out.err


def test_no_browser_over_ssh(monkeypatch):
    monkeypatch.setenv("SSH_CONNECTION", "1.2.3.4 1 5.6.7.8 22")
    monkeypatch.setattr(session.webbrowser, "open", lambda url: pytest.fail("opened a browser"))
    assert session.open_in_browser("https://example.com") is False


def test_picks_up_a_login_saved_by_another_process(tmp_path, monkeypatch):
    waiting, other = Client(Paths(tmp_path)), Client(Paths(tmp_path))
    monkeypatch.setattr(Client, "session_valid", lambda self: any(c.value == "fresh" for c in self.http.cookies))
    with pytest.raises(SessionExpired):
        waiting.renew()
    other.login("fresh")
    waiting.renew()


def test_forgetting_the_old_password_keeps_the_session(tmp_path, monkeypatch):
    monkeypatch.setenv("EECLASS_HOME", str(tmp_path))
    monkeypatch.setattr(session.sys, "platform", "linux")  # leave a real macOS Keychain alone
    paths = Paths(tmp_path)
    paths.credentials.write_text("{}")
    paths.cookies.write_text("# Netscape HTTP Cookie File\n")
    with pytest.raises(SystemExit) as e:
        cli.main(["forget-password"])
    assert e.value.code == 0
    assert not paths.credentials.exists() and paths.cookies.exists()

# eeclass-cli

A command-line client for [NTHU eeclass](https://eeclass.nthu.edu.tw): see what is due, read
announcements, download course materials and submit homework without opening a browser.

```
$ eeclass todo
Due               Left      Course    Title             Status         ID
----------------  --------  --------  ----------------  -------------  -----
2026-12-13 23:59  in 1d 8h  資料結構  HW4 - Heaps       not submitted  71234
2026-12-20 23:59  in 8d     線性代數  Final Project     not submitted  71656

1 submitted item(s) hidden; eeclass todo --all shows them.
```

Login is automatic. It goes through the NTHU Academic Information System (校務資訊系統) OAuth
page and reads its 4-digit captcha with [ddddocr](https://github.com/sml2h3/ddddocr), so once your
student ID and password are saved, every command just works. The session is reused until it
expires, and then the tool logs in again by itself.

Unofficial; not affiliated with NTHU. Works on macOS, Linux, WSL and Windows.

## Install

You need [uv](https://docs.astral.sh/uv/) (it also fetches a suitable Python for you):

```sh
# macOS / Linux / WSL
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Then install eeclass-cli:

```sh
uv tool install --python 3.12 git+https://github.com/Windmill10/eeclass-cli
```

`--python 3.12` matters: the captcha reader needs onnxruntime, which has no build for the newest
Python releases yet, and uv fetches 3.12 for this tool without touching your other Pythons.
The installed tool takes about 450 MB, mostly the OCR model and its runtime (onnxruntime,
OpenCV).

Update later with `uv tool upgrade eeclass-cli`; remove it with `uv tool uninstall eeclass-cli`.

## First run

```sh
eeclass setup
```

This asks for your student ID (學號) and your NTHU password (the one for 校務資訊系統),
stores them, and tests the login. If you skip this step, the first command that needs a login
asks for them instead.

## Commands

| Command | What it does |
| --- | --- |
| `eeclass todo` | Upcoming deadlines across all your courses, soonest first; already submitted ones are hidden (`--all` shows them) |
| `eeclass courses` | Your courses this semester |
| `eeclass hw [COURSE]` | Homework with deadlines, submission state and scores (all courses if none given) |
| `eeclass show ID` | A homework's description, links and attachments (also takes any eeclass URL) |
| `eeclass news [COURSE] [#]` | Latest announcements; add the number from the list to read one in full |
| `eeclass materials COURSE` | A course's materials (slides, documents, videos) |
| `eeclass download COURSE [#]` | Download every material of a course into a folder named after it (run again to fetch only what changed; `--homework` adds homework attachments), or only material `#` from `eeclass materials` |
| `eeclass download ID-or-URL` | Download a homework's attachments, a page's attachments, or a single file |
| `eeclass submit ID FILE...` | Hand in files; shows the homework, deadline and files and asks before uploading. `--dry-run` checks without uploading |
| `eeclass status` | Shows the saved login, whether the session is valid, and where files are kept |
| `eeclass logout [--forget]` | Deletes the session; `--forget` also deletes the saved password |

`COURSE` can be the eeclass course ID (`34567`), the course code (`CS135601`), part of the name
(`structures`, `資料`), or the initials of the English name (`ds` for Data Structures).

List commands take `--json` for scripting. For anything not covered, `eeclass get PATH` fetches
any eeclass page with your session (`--text` for readable text, `-o FILE` to save it), and
`curl -b "$(eeclass cookiejar)" URL` lets other tools use the session.

## Where your password goes

| System | Storage |
| --- | --- |
| macOS | Your login Keychain (item `eeclass-nthu`) |
| Windows | Windows Credential Manager |
| Linux desktop | The system keyring (GNOME Keyring / KWallet) |
| WSL, servers without a keyring | A file only you can read (mode 600) in `~/.config/eeclass/` |

The password is only ever sent to NTHU's own login page. Session cookies live in
`~/.config/eeclass/cookies.txt` (`%APPDATA%\eeclass` on Windows). Set `EECLASS_HOME` to use a
different folder.

## Notes

- If NTHU rejects the login (wrong password, locked account), the tool stops right away instead
  of retrying, so it cannot lock your account. A misread captcha is simply retried with a new
  captcha.
- `submit` creates a new submission. Changing a submission you already made is not supported;
  use the website for that.
- The tool reads eeclass's HTML pages, so a redesign of eeclass can break a command. Please open
  an issue with the command and error.

## Development

```sh
git clone https://github.com/Windmill10/eeclass-cli && cd eeclass-cli
uv sync
uv run pytest
uv run eeclass --help
```

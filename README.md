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

You log in in your own browser and hand the session to the tool, which reuses it for every
command until it expires. It never asks for, sees or stores your NTHU password.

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
uv tool install git+https://github.com/Windmill10/eeclass-cli
```

Update later with `uv tool upgrade eeclass-cli`; remove it with `uv tool uninstall eeclass-cli`.

## Logging in

```sh
eeclass login
```

1. The NTHU login page opens in your browser. Log in as usual.
2. On the eeclass page, open the developer tools: F12, or Cmd+Option+I on a Mac.
3. Go to Application > Cookies > `https://eeclass.nthu.edu.tw` (in Firefox: Storage > Cookies).
4. Copy the value of `PHPSESSID` and paste it into the terminal.

That value works like a password: whoever has it is logged in as you, so do not share it.

A session ends when it has not been used for some hours, typically overnight, or when you log out
of eeclass in that browser. The next command you type then shows these steps again.

To log in less often, keep the session in use. On a computer that stays on, this crontab line does
it with one request an hour (`crontab -e`; use the path that `which eeclass` prints):

```
0 * * * * ~/.local/bin/eeclass status >/dev/null 2>&1
```

**Why not automatic?** NTHU's login page uses Cloudflare Turnstile to check that a person is
logging in with a normal browser. This tool does not try to get around that.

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
| `eeclass login` | Log in with the session of your browser (see above) |
| `eeclass status` | Shows whether the session is valid and where files are kept |
| `eeclass logout` | Deletes the saved session |
| `eeclass forget-password` | Deletes the NTHU password that version 0.1 saved |

`COURSE` can be the eeclass course ID (`34567`), the course code (`CS135601`), part of the name
(`structures`, `資料`), or the initials of the English name (`ds` for Data Structures).

List commands take `--json` for scripting. For anything not covered, `eeclass get PATH` fetches
any eeclass page with your session (`--text` for readable text, `-o FILE` to save it), and
`curl -b "$(eeclass cookiejar)" URL` lets other tools use the session.

## Use it from Claude Code

The repository is also a Claude Code plugin with an `eeclass` skill, so you can ask things like
"what is due this week?" or "download the slides of my algorithms course". With the tool
installed, run these in Claude Code:

```
/plugin marketplace add Windmill10/eeclass-cli
/plugin install eeclass@eeclass-cli
```

The skill tells Claude to submit homework only when you ask for that specific homework.

## What is stored on your computer

Only the session cookie, in `~/.config/eeclass/cookies.txt` (`%APPDATA%\eeclass` on Windows). On
macOS and Linux the file is readable only by you. Set `EECLASS_HOME` to use a different folder.

**Upgrading from 0.1?** That version stored your NTHU password. It is no longer used;
`eeclass forget-password` deletes it.

## Notes

- `submit` creates a new submission. Changing a submission you already made is not supported;
  use the website for that.
- The tool reads eeclass's HTML pages, so a redesign of eeclass can break a command. Please open
  an issue with the command and error, but never include your cookies.

## Development

```sh
git clone https://github.com/Windmill10/eeclass-cli && cd eeclass-cli
uv sync
uv run pytest
uv run eeclass --help
```

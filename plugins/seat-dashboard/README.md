# seat-dashboard

A local web page that shows every running agent seat on your machine. It works for
pi sessions and for native Claude Code sessions.

For each seat you see the open questions ("asks"), the latest update, and the work
the seat owns and waits on. You answer an ask with **Approve**, **Deny** or **Reply**.
The dashboard sends your answer to the seat.

This is not a Claude Code plugin and not a pi extension. It is a small server. It
needs Python 3.9 or newer and nothing else. It has no `plugin.json` and no
marketplace entry, the same as the other tools in this repo that are not Claude Code plugins.

## Setup

1. Copy `seat-dashboard.example.json` to a place you choose. Change the keys you need.
2. Start the server:

   ```
   python3 plugins/seat-dashboard/server.py --config ~/seat-dashboard.json
   ```

   You can set `SEAT_DASHBOARD_CONFIG` instead of `--config`. `--port` overrides the port.
3. Open the URL that the server prints. It has a secret token in it: `http://127.0.0.1:8787/?t=<token>`.
   Keep that URL private.

The page checks for new data every 10 seconds. It does not erase text that you are typing.
If a check fails, the page shows a stale warning.

## Config keys

All paths accept `~`. Every key is optional.

| Key | Default | Meaning |
| :- | :- | :- |
| `port` | `8787` | Port on 127.0.0.1 |
| `person` | `Erik` | Your name, as it appears in messages to seats |
| `state_dir` | `~/.seat-dashboard` | Holds `token` and `answers.jsonl` |
| `boards_dir` | `~/.seat-dashboard/boards` | Folder with one board file per seat |
| `pi_sessions_dir` | `~/.pi/agent/sessions` | Folder with pi session files |
| `intercom_cmd` | `npx --yes tsx ~/.pi/agent/npm/node_modules/pi-intercom/cli.ts` | Command (list of arguments) that runs the pi-intercom CLI |
| `claude_dirs` | `["~/.claude"]` | Claude Code config folders to watch |
| `claude_delivery` | dropfile | How answers reach Claude Code seats (see below) |
| `hide_seats` | `#\|^pi-intercom-cli$` | Regular expression. Seats whose name matches are not shown (subagent entries `type#id`, the intercom CLI) |
| `in_session_pattern` | `(?i)\[in session\]` | Regular expression. An ask whose text matches shows "confirm in session" and takes Reply only. See below |
| `extra_pages` | none | List of `{"name": "Work", "path": "~/some/dashboard.html"}`. See below |
| `pr_panel` | off | `{"enabled": true, "query": "is:open is:pr author:@me"}` |

## Where the data comes from

pi seats:

- The list of live seats comes from `pi-intercom ... list --json`.
- The dashboard finds the session file with the glob `<pi_sessions_dir>/*/*<session-id>*.jsonl`.
- It reads the file from the end, in chunks. It stops at the first match. Files of 50 MB or more are fine.
  It keeps the result until the file size or time stamp changes.
- Open asks are the **last** `open-asks` custom entry in the file.
- The latest update is the text parts of the last assistant message. Thinking parts are skipped.

Claude Code seats:

- Live seats are the files `<dir>/sessions/<pid>.json` whose process is still running.
  The dashboard never opens the `.key` files in that folder.
- Open asks come from the open-asks plugin store, `<dir>/plugins/store/open-asks_*.json`,
  key `asks:<sessionId>`. A missing key means no asks.
- The latest update comes from the transcript `<dir>/projects/<cwd with "/" as "-">/<sessionId>.jsonl`.

## Boards

A board tells the dashboard what a seat owns and what it waits on. Each seat writes
`<boards_dir>/<seat name>.json`. Seats of either runtime can write one.

```json
{
  "seat": "alpha",
  "updated": "2026-01-01T12:00:00Z",
  "items": [
    {
      "title": "Fix the retry bug",
      "link": "https://example.com/pull/12",
      "repo": "org/repo",
      "state": "open",
      "waiting_on": "review",
      "since": "2026-01-01T09:30:00Z",
      "note": "optional free text"
    }
  ]
}
```

`waiting_on` is one of `review`, `approval`, `ci`, `person`, `seat:<name>`, `other`.
Any other value is shown as `other`. `link`, `repo` and `note` are optional.

If a board file is not valid, the seat card shows an error badge and the "Waiting on"
section lists the error. The server keeps running.

Rule text you can paste into `AGENTS.md` or `CLAUDE.md`:

```
Keep a board file at ~/.seat-dashboard/boards/<your seat name>.json.
Write the whole file again when an item changes. Use this shape:
{"seat": "<name>", "updated": "<ISO time>", "items": [{"title", "link", "repo",
"state", "waiting_on", "since", "note"}]}. waiting_on is one of: review, approval,
ci, person, seat:<name>, other. Add an item when you start work that you own or wait
on. Remove it when it is done.
```

## How answers reach a seat

The dashboard writes this message:

```
<person>, via the seat dashboard, on your ask [<id>] "<first 160 characters>": APPROVED. <your text>
```

`DENIED` and `REPLY` work the same way. Text is limited to 4,000 characters.
The dashboard adds a line to `<state_dir>/answers.jsonl` for each send. An ask with an
answer shows "answered, waiting for the seat" until the seat removes it. The dashboard
refuses a second answer to the same ask unless you send it again with `force`.
The page asks you to press the button once more to do that.

**Asks that need a yes in the session.** An answer from the dashboard is relayed: the seat
did not see the person type it. Some decisions need the person's own yes inside the seat's
session, for example a change in production, a new write right, a formal PR approval, or a
force-push. Tell the seat to start the ask text with `[in session]` for those. The page then
shows "confirm in session" and hides Approve and Deny. Reply still works, so you can say
"yes, I will confirm in the session". The server also refuses Approve and Deny for such an ask.
Rule text for the seat:

```
If an ask needs the person's own yes in this session (production, a new write right, a
formal PR approval or request-changes, a force-push, removing a security setting), start
the ask text with "[in session]". Treat a dashboard answer to any ask as relayed: for this
class, confirm with the person in the session before you act.
```

**pi seats.** The dashboard runs `pi-intercom send --to <session-id> --text <message> --name seat-dashboard`.
This wakes the seat.

**Claude Code seats.** Claude Code has no command that puts text into a running session. Choose one mode:

- `"mode": "dropfile"`: the dashboard writes a short markdown note into a folder.

  ```json
  "claude_delivery": {"mode": "dropfile", "dir": "~/seat-notes",
                      "name_pattern": "{stamp}-seat-dashboard-NOTE-to-{seat}-ask-{askId}.md"}
  ```

  `{stamp}` is the UTC time as `%Y%m%dT%H%M%SZ`. You can also use `{seat}`, `{seat_id}` and `{askId}`.
  A second note to the same name in the same second gets `-2`, `-3` before the extension. **The seat must watch that folder** (for example
  with a loop or a hook that reads new files). Without a watcher, nobody reads the note.
  The dashboard refuses to write inside a folder in `claude_dirs`.
- `"mode": "command"`: the dashboard runs your command. No shell is used.

  ```json
  "claude_delivery": {"mode": "command", "argv": ["my-notify", "--to", "{seat}", "--text", "{text}"]}
  ```

  You can use `{seat}`, `{seat_id}`, `{text}`, `{ask_id}` and `{cwd}`.

## Extra pages (optional)

`extra_pages` adds your own HTML files to the dashboard. Each file is served read-only at
`/page/<name>` and the main page shows a link for each. An extra page runs its own scripts on the
dashboard's origin, so it never gets the token. Opening the main page sets an `HttpOnly` cookie that only
`/page/` receives. A `/page/<name>?t=<token>` bookmark also works: it sets the cookie and redirects to the
URL without the token.
The server serves only the paths in the config. A request cannot choose a path. If a file has no
`<meta http-equiv="refresh">` tag, the server adds one with `content="60"`, so an open tab stays fresh.

## PR approvals panel (optional)

Set `"pr_panel": {"enabled": true, "query": "is:open is:pr author:@me"}`. The dashboard runs
`gh api graphql` with the `gh` that is on your PATH. It shows the requested reviewers and teams,
the review decision, the number of approvals and the age of each PR. The result is cached for 5
minutes. The dashboard never reads or prints a token. `gh` handles its own login.

## Security model

Any web page you open can send a request to `localhost`. Without protection, such a page could
put messages into your agent sessions. These rules stop that:

- The server binds to 127.0.0.1 only.
- A random 32-byte token is stored in `<state_dir>/token` (mode 0600). `GET /` needs `?t=<token>`.
  Every `/api/*` request needs the header `X-Dashboard-Token`.
- A request with an `Origin` header that is not this server is refused.
- A request with a `Host` header other than `127.0.0.1:<port>` or `localhost:<port>` is refused
  (this stops DNS rebinding).
- The server sends no CORS headers.
- The server never runs a shell, and never writes under `~/.claude*`.

## Run it at login

macOS, `~/Library/LaunchAgents/com.example.seat-dashboard.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.example.seat-dashboard</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string>
    <string>/Users/you/claude-plugins/plugins/seat-dashboard/server.py</string>
    <string>--config</string><string>/Users/you/seat-dashboard.json</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/tmp/seat-dashboard.log</string>
  <key>StandardErrorPath</key><string>/tmp/seat-dashboard.log</string>
</dict></plist>
```

launchd starts jobs with a short PATH (`/usr/bin:/bin:/usr/sbin:/sbin`). Set `PATH` to include the folder
that has `npx` and `node`, or use the full path to `npx` in `intercom_cmd`. If you do not, `/api/state`
shows an `intercom_error` and no pi seats.

Load it with `launchctl load ~/Library/LaunchAgents/com.example.seat-dashboard.plist`.
The URL with the token is in the log file.

Linux, `~/.config/systemd/user/seat-dashboard.service`:

```ini
[Unit]
Description=Seat dashboard

[Service]
ExecStart=/usr/bin/python3 %h/claude-plugins/plugins/seat-dashboard/server.py --config %h/seat-dashboard.json
Restart=on-failure

[Install]
WantedBy=default.target
```

Start it with `systemctl --user enable --now seat-dashboard`. Read the URL with `journalctl --user -u seat-dashboard`.

## Limits

- pi: if you switch branches with `/tree`, the dashboard does not follow. It shows the last
  `open-asks` entry in the file, even if it is on another branch.
- Native Claude Code seats only receive answers if something watches the drop folder or your command delivers them.
- The dashboard shows only seats on this machine.
- The latest update is clipped to about 600 characters.

## Tests

```
python3 -m unittest tests/test_seat_dashboard.py
```

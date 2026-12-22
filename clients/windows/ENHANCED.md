# Freefall on Windows: the enhanced build

This fork adds a session that stays open, tools for agents, dialogs and Drive
mode to the Windows client, a tray with a hotkey and voice, and two ways to
hand over a task (your Claude Code, or your ChatGPT plan). Install it all with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-enhanced.ps1 -Tray -StartWithWindows -McpForClaude
```

- The client goes to `~\freefall-enhanced\bin\freefall-windows.exe`, where
  `freefall_attach` looks for it (or set `FREEFALL_WINDOWS_CLIENT`).
- `-Tray` adds a Freefall entry to the Start menu; `-StartWithWindows` also
  starts the tray when you sign in (or use the tray menu's "Start with
  Windows"); `-McpForClaude` registers the MCP server for Claude Code.

## Let an agent drive Freefall (MCP)

Register the MCP server once (`claude mcp add freefall --scope user -- <venv>\Scripts\freefall.exe mcp`).
The tools:

| Tool | What it does |
| --- | --- |
| `freefall_apps` | Apps with an open window, as `{app, title}` |
| `freefall_open_app(name)` | Start an app by program name, as Win+R does |
| `freefall_attach(app, mode)` | Start a private brain and a client bound to one app; stays connected |
| `freefall_observe` | Screenshot plus the app's `#N role "name" @x,y` elements |
| `freefall_act(lines)` | Run command lines through the safety gate |
| `freefall_status` / `freefall_detach` | Show or end the attachment |

Attaching restores the app's window if it is minimized (without taking the
focus): Freefall sees and acts only in windows on screen. Detaching closes the
session the normal way, so the client lets go of any held key.

Modes: `background` acts inside the app without the mouse; `drive` uses the real
mouse and keyboard in that app's windows (shortcuts, focus, typing anywhere)
after you allow it in a dialog.

You answer Freefall's dialogs yourself: sharing the screen (once per set of
recipients), Drive, and each confirmation (sends, deletes, payments). A
confirmation answers No by itself after its countdown. **Esc twice** stops
everything.

In Drive mode the client reports which element has the keyboard focus, so
typing into a known field runs without a confirmation. Enter in a text field
still asks, because Enter may send. The brain trusts a focus report only
about 1.2 s after the last click or key press, so leave a pause between those
and typing.

## Hand a task to Claude Code: `freefall ask`

```powershell
freefall ask "open Notepad and write a shopping list: milk, eggs, bread"
```

This starts your own Claude Code (`claude -p`, signed in with
`claude auth login`), with the Freefall MCP server as its only tools: no
shell, files or web. Claude Code plans and drives Freefall, and its progress
prints as it works. Options: `--model sonnet|opus|fable|haiku`, `--minutes N`.

Freefall never reads Claude Code's credentials and sends no model request
through your Claude plan itself. Claude Code runs as itself, the way it does
when you ask it in a chat.

## The tray: a hotkey and a box

```powershell
freefall tray
```

A Freefall icon sits in the tray. **Ctrl+Alt+Space** (or a click on the icon)
opens a box: type a task and press Enter. **Ctrl+Alt+V** opens it and starts
listening; press Enter when you are done speaking. A small window shows the
progress, with Stop.

- The box notes the app you were in when you pressed the hotkey; "Only ... in
  <app>" (on by default) keeps the task to that app. With the ChatGPT engine,
  only that app's windows are shared with the planner.
- A finished task's window hides itself after 10 seconds (not while the
  pointer is over it); a failed one stays. Starting the tray again opens the
  running tray's box instead of a second tray.
- Right-click the icon to pick who does the task (Claude Code or your ChatGPT
  plan), to stop a task or to quit. The choice is kept in `~\.freefall\tray.json`;
  `--hotkey` picks another hotkey.
- Voice uses the speech-to-text Freefall is set up with (`stt` in
  `~\.config\freefall\config.toml` or `FREEFALL_STT`). To keep your voice on
  this PC: `uv pip install -e .[local-stt]`, then
  `freefall speech-model install parakeet:v3` and `stt = "parakeet:v3"`.

`freefall ask --engine chatgpt --app Notepad "..."` does the same as the
ChatGPT engine from a terminal.

## Freefall's own planner on your ChatGPT plan: `chatgpt:`

`--provider chatgpt:` plans through your own Codex CLI and works on Windows
too:

1. Install Codex (for example `npm install -g @openai/codex`).
2. Run `codex login` and choose Sign in with ChatGPT.

Freefall runs the real `codex.exe`, the native file npm ships inside its
package (`node_modules\@openai\codex-win32-x64\vendor\...\bin`), not the `codex.cmd` wrapper. It trusts it only under your profile or
Program Files, gives it a trimmed environment (no API keys) and locks it down
(no shell, MCP servers or web).

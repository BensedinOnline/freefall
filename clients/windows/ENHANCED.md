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
| `freefall_attach(app, mode)` | Start a private brain and a client bound to one app; stays connected. Takes everyday names (Calculator, Word), returns the screen at once, brings the app to the front in drive |
| `freefall_observe` | Screenshot plus the app's `#N role "name" @x,y` elements |
| `freefall_act(lines, screenshot)` | Run command lines through the safety gate and return the screen after them (no separate observe); a line that types or presses Enter right after a click waits for a fresh focus report instead of asking |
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

## The Freefall bar: type, say, watch, repeat

```powershell
freefall tray
```

Or double-click **Install Freefall.cmd** once: it sets everything up (Python
packages, the Windows client, the Start menu entry, start with Windows and the
Freefall tools for Claude Code).

A Freefall icon sits in the tray. **Ctrl+Alt+Space** (or a click on the icon)
opens the bar: a floating glass bar (Windows 11 acrylic). Type a task, Enter.

- **Speak:** **Ctrl+Alt+V**, or the mic button. Talk; captions appear as you
  speak, listening ends by itself after a pause, and the words are sent 1.5 s
  later: press any key first to edit them. Saying **"stop"** during a task you
  started by voice stops it (tray menu: Listen for "stop").
- **Watch:** the bar shows each step in words ("Connecting to Calculator",
  "Pressing Enter") and moves to the bottom of the screen while it works; ⌄
  lists the steps; ■ stops. The answer opens below with **Copy**. A ring marks
  the element Freefall is about to press or type into. The bar and the ring
  are left out of screen capture, so Freefall never sees them.
- **Follow-ups:** Claude Code stays open between tasks (it closes after 15
  minutes without one), so the next task starts at once, stays attached to the
  app and can say "now reply to it". The tray menu picks the model (Sonnet or
  Haiku are faster).
- **Repeat instantly:** after a task, **Save as replay** keeps its steps by
  element name. Typing the same words later, or "again" right after, replays
  them without a model in a few seconds, through the same safety checks. When
  the screen changed and a step cannot be found, Claude Code does the task.
- **Scope:** the chip shows the app you were in; "in Brave ✕" keeps the task
  to that app ("+ Brave" offers it). With the ChatGPT engine only that app's
  windows are shared with the planner.
- **Updates:** the tray checks the branch this checkout follows once a day;
  **Update now** in its menu pulls the changes (never over your own edits),
  rebuilds the Windows client when it changed, and restarts the tray.
- Right-click the icon for the engine (Claude Code or your ChatGPT plan), the
  model, the microphone, start with Windows, Stop, or Quit. Settings live in
  `~\.freefall\tray.json`; `--hotkey` picks another hotkey.
- Voice uses the speech-to-text Freefall is set up with (`stt` in
  `~\.config\freefall\config.toml` or `FREEFALL_STT`). To keep your voice on
  this PC: `freefall speech-model install parakeet:v3` and `stt = "parakeet:v3"`.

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

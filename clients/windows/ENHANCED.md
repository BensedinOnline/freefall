# Freefall on Windows: the enhanced build

This fork adds a session that stays open, tools for agents, dialogs and Drive
mode to the Windows client. Build and install the client with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-enhanced.ps1
```

It goes to `~\freefall-enhanced\bin\freefall-windows.exe`, where
`freefall_attach` looks for it (or set `FREEFALL_WINDOWS_CLIENT`).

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

## Freefall's own planner on your ChatGPT plan: `chatgpt:`

`--provider chatgpt:` plans through your own Codex CLI and works on Windows
too:

1. Install Codex (for example `npm install -g @openai/codex`).
2. Run `codex login` and choose Sign in with ChatGPT.

Freefall runs the real `codex.exe`, the native file npm ships inside its
package, not the `codex.cmd` wrapper. It trusts it only under your profile or
Program Files, gives it a trimmed environment (no API keys) and locks it down
(no shell, MCP servers or web).

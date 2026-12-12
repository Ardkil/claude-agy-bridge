# Setting up the Claude Code ⇄ Antigravity (agy) bridge on this device

You are a Claude agent asked to install this bridge on the machine you are running on. Follow these steps in order, report each result to the user, and stop to ask them when a step needs something only they can do (installing apps, signing in).

## What this installs

| Piece | Source here | Installed to | What it does |
|---|---|---|---|
| `gemini` MCP tool | `mcp/agy_bridge.py` | `~/.claude/mcp/` + user-scope MCP server `agy` | Lets Claude call Gemini models through `agy -p --mode auto` (sandboxed to the working directory), with `conversation_id` to continue threads. Images Gemini generates (found in `~/.gemini/antigravity-cli/brain/<conversation_id>/`) come back as image content, up to 4 per call |
| Subagents | `agents/gemini-*.md` | `~/.claude/agents/` | `gemini-neon`, `gemini-hydrogen`: background workers that relay a task to Gemini |
| Slash commands | `mods/agy-commands/` | `~/.claude/mods/agy-commands` + `env.CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json` | `/neon`, `/hydrogen`, `/gemini "<model>"`: run agy directly (auto mode), answer shown to the user, **zero Claude tokens** |
| Reverse link | — | agy MCP server `claude-code` | Gemini (inside agy) can use Claude Code's tools via `claude mcp serve` |

## Steps

1. **Check the OS.** macOS and Linux: continue. Windows: use WSL (install Claude Code and agy inside WSL), or tell the user native Windows is not supported by `install.sh`.
2. **Check prerequisites** and tell the user which are missing:
   - `claude --version` (Claude Code CLI)
   - `python3 --version` (3.8+; no extra packages needed)
   - `agy --help`, or `~/.local/bin/agy`. If missing, the user must install Google Antigravity and its CLI themselves and sign in. Do not try to download it yourself.
3. **Check agy is signed in and the models exist:**
   `agy -p "reply with just: ok" --model "Gemini 4 Hydrogen (High)" --output-format json`
   It should print JSON with `"status":"SUCCESS"`. If it lists available models instead, the model names differ on this account: update `ALIASES` in `mcp/agy_bridge.py` and `COMMANDS` in `mods/agy-commands/hooks/register.ts` to match, then continue. If it asks for sign-in, have the user run `agy` once interactively.
4. **Run the installer** from this folder: `./install.sh` (add `--no-reverse` to skip registering Claude Code inside agy). It is safe to re-run. If agy is not on PATH, run `AGY_BIN=/full/path/to/agy ./install.sh`.
5. **Read the smoke-test output** at the end. Success looks like:
   `agy-commands: pong` followed by `— Gemini 4 Hydrogen (High) · thread … · SUCCESS`.
6. **Tell the user to restart Claude Code** (terminal sessions and the desktop app's Code tab). After restarting, `claude mcp get agy` should show `✔ Connected`, and typing `/` should list `/neon`, `/hydrogen`, `/gemini`.

## Notes for troubleshooting

- All calls use agy's `--mode auto`: commands run without approval but are sandboxed to the working directory. If Gemini says a file outside the project "does not exist", that is the sandbox, not a bug. Do not switch the bridge to `--dangerously-skip-permissions`.
- An empty Gemini reply with `status: SUCCESS` means agy denied a step it could not ask approval for (only possible when a call overrides the mode to `accept-edits`/`plan`). The `gemini` tool lists the denied step.

- `settings.json` is merged, not overwritten: the installer only adds the mod's folder to `env.CLAUDE_CODE_PLUGIN_DIRS`.
- The installer writes the agy path into the installed copy of `register.ts` (replacing `__AGY_BIN__`). Do not edit the placeholder in this folder.
- `/neon` must have the prompt on the same line: `/neon <question>`. Pressing Enter on the autocomplete menu runs it with no prompt.
- Uninstall: `claude mcp remove agy -s user`, `agy mcp remove claude-code`, delete `~/.claude/mcp/agy_bridge.py`, `~/.claude/agents/gemini-*.md`, `~/.claude/mods/agy-commands`, and remove that path from `env.CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json`.
- The regular Claude desktop chat (not the Code tab) has no slash commands or subagents; only the MCP tool could be added there, via the desktop app's MCP config.

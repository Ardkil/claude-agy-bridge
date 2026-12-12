# claude-agy-bridge

Use Google Antigravity's Gemini models (Neon, Hydrogen, Carbon, Orchestrator) from Claude Code, and Claude Code's tools from agy.

## Use

- `/neon <prompt>`, `/hydrogen <prompt>`, `/gemini "Gemini 4 Neon (XHigh)" <prompt>`: ask Gemini directly. Uses **no Claude tokens**. Follow-ups continue the same Gemini thread; start with `--new` for a fresh one. Start with `--share` to let Claude see the answer (that costs Claude tokens on your next message). Flags only count at the start, e.g. `/neon --new --share <prompt>`.
- Ask Claude to "use gemini-neon / gemini-hydrogen" to have Claude start Gemini subagents and coordinate them (uses some Claude tokens). When Claude asks Gemini to generate images, Claude gets the images back and can see them; the slash commands return text only.
- Inside agy, Gemini can use Claude Code's tools through the `claude-code` MCP server.

## How it behaves (worth knowing)

- **Auto mode, always.** Every call runs agy with `--mode auto`: Gemini runs commands and edits files without asking, but **sandboxed to the current folder**. It cannot see anything outside it (`cat ~/.bashrc` → "No such file"). Run Claude Code (or point the tool's `cwd`) at the folder Gemini should work in. Claude can still pass `mode: "accept-edits"` or `"plan"` to the `gemini` tool for a single call.
- **Why not agy's default mode:** the default (`accept-edits`) approves edits but asks before most terminal commands. The bridge runs agy in print mode, where nobody can answer, so commands like `find` were silently denied and the run ended with an empty reply marked `SUCCESS`. Only commands in agy's `permissions.allow` list (`~/.gemini/antigravity-cli/settings.json`) ran.
- **Empty replies / denied steps** are now reported: the `gemini` tool lists any step that failed or was denied and marks the call as an error.
- **Images from Gemini:** agy saves generated images in `~/.gemini/antigravity-cli/brain/<conversation_id>/`, not in your folder. The `gemini` tool picks up new ones (up to 4 per call, 4 MB each) and returns them as images Claude can see, plus their paths.
- **Images to Gemini:** give it a file path (`/neon describe ~/Pictures/x.png`); in auto mode the file must be inside the current folder. An image pasted into the Claude chat is not a file Gemini can open: save it first.
- **Conversations:** each slash command keeps its own Gemini thread per model until Claude Code restarts; `--new` starts over. The `gemini` tool returns a `conversation_id` that Claude passes back to continue.
- **Code review by Gemini:** ask Claude to "have Neon review X". Claude filters Gemini's findings before acting on them: in our runs about half were real and the rest were overstated or, once tested, wrong.

## Install on another device

Requirements: Claude Code, Python 3, and the Antigravity CLI (`agy`), signed in.

1. Copy this folder to the device (git, USB, cloud drive…).
2. Either run `./install.sh` yourself, or open Claude Code in this folder and say:
   **"Set up this bridge on this device."** Claude reads `CLAUDE.md`, which has the step-by-step instructions.
3. Restart Claude Code.

Works on Linux and macOS, and on Windows inside WSL. See `CLAUDE.md` for troubleshooting and how to uninstall.

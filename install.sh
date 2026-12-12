#!/usr/bin/env bash
# Installs the Claude Code <-> Antigravity (agy) bridge for the current user.
# Safe to re-run: every step overwrites its own previous install.
# Usage: ./install.sh [--no-reverse]   (--no-reverse skips registering Claude Code inside agy)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
CLAUDE_DIR="$HOME/.claude"
REVERSE=1

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

for arg in "$@"; do
  case "$arg" in
    --no-reverse) REVERSE=0 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) die "Unknown option: $arg (see --help)" ;;
  esac
done

say "Checking prerequisites"
AGY_BIN="${AGY_BIN:-$(command -v agy || true)}"
[[ -z "$AGY_BIN" && -x "$HOME/.local/bin/agy" ]] && AGY_BIN="$HOME/.local/bin/agy"
[[ -n "$AGY_BIN" && -f "$AGY_BIN" && -x "$AGY_BIN" ]] || die "agy not found. Install Google Antigravity and its CLI, sign in, then re-run (or set AGY_BIN=/path/to/agy)."
AGY_BIN="$(cd "$(dirname "$AGY_BIN")" && pwd)/$(basename "$AGY_BIN")"   # absolute path
command -v claude >/dev/null || die "claude (Claude Code CLI) not found on PATH."
# The bridge needs only the standard library, so use a system python3, never an active virtualenv's
# (deleting the venv later would break the bridge).
PY=""
for cand in /usr/bin/python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
  [[ -x "$cand" ]] && { PY="$cand"; break; }
done
if [[ -z "$PY" ]]; then
  PY="$(command -v python3 || true)"
  [[ -n "$PY" ]] || die "python3 not found."
  [[ -n "${VIRTUAL_ENV:-}" && "$PY" == "$VIRTUAL_ENV"* ]] && die "Only a virtualenv python3 was found. Deactivate the venv or install a system python3."
fi
echo "agy:     $AGY_BIN"
echo "claude:  $(claude --version)"
echo "python3: $PY"

say "Installing MCP server (gemini tool) -> $CLAUDE_DIR/mcp/agy_bridge.py"
mkdir -p "$CLAUDE_DIR/mcp"
cp "$HERE/mcp/agy_bridge.py" "$CLAUDE_DIR/mcp/agy_bridge.py"
chmod +x "$CLAUDE_DIR/mcp/agy_bridge.py"
claude mcp remove agy -s user >/dev/null 2>&1 || true
claude mcp add agy --scope user --env "AGY_BIN=$AGY_BIN" -- "$PY" "$CLAUDE_DIR/mcp/agy_bridge.py"

say "Installing subagents -> $CLAUDE_DIR/agents"
mkdir -p "$CLAUDE_DIR/agents"
cp "$HERE"/agents/gemini-*.md "$CLAUDE_DIR/agents/"

say "Installing slash commands mod -> $CLAUDE_DIR/mods/agy-commands"
MOD="$CLAUDE_DIR/mods/agy-commands"
rm -rf "$MOD"
mkdir -p "$CLAUDE_DIR/mods"
cp -r "$HERE/mods/agy-commands" "$MOD"
rm -rf "$MOD/.claude-plugin/types"
"$PY" - "$MOD/hooks/register.ts" "$AGY_BIN" <<'EOF'
import json, sys
p, agy = sys.argv[1], sys.argv[2]
# json.dumps gives a correctly quoted/escaped JS string literal for any path
s = open(p).read()
assert "'__AGY_BIN__'" in s, "placeholder missing"
s = s.replace("'__AGY_BIN__'", json.dumps(agy))
open(p, "w").write(s)
EOF

say "Registering the mod in $CLAUDE_DIR/settings.json (env.CLAUDE_CODE_PLUGIN_DIRS)"
"$PY" - "$CLAUDE_DIR/settings.json" "$MOD" <<'EOF'
import json, os, sys, tempfile
p, mod = sys.argv[1], sys.argv[2]
s = {}
if os.path.exists(p):
    with open(p) as f:
        raw = f.read()
    if raw.strip():
        s = json.loads(raw)
if not isinstance(s, dict):
    sys.exit(f"{p} is not a JSON object; not touching it")
env = s.setdefault("env", {})
if not isinstance(env, dict):
    sys.exit(f'"env" in {p} is not an object; not touching it')
dirs = [d for d in env.get("CLAUDE_CODE_PLUGIN_DIRS", "").split(os.pathsep) if d]
if mod not in dirs:
    dirs.append(mod)
env["CLAUDE_CODE_PLUGIN_DIRS"] = os.pathsep.join(dirs)
# write to a temp file and swap it in, so an interruption can never leave settings.json half-written
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p) or ".", prefix=".settings.", suffix=".json")
with os.fdopen(fd, "w") as f:
    json.dump(s, f, indent=2)
    f.flush()
    os.fsync(f.fileno())
if os.path.exists(p):
    os.chmod(tmp, os.stat(p).st_mode & 0o777)
os.replace(tmp, p)
print("CLAUDE_CODE_PLUGIN_DIRS =", env["CLAUDE_CODE_PLUGIN_DIRS"])
EOF

if [[ $REVERSE == 1 ]]; then
  say "Registering Claude Code as an MCP server inside agy (so Gemini can use Claude Code's tools)"
  "$AGY_BIN" mcp remove claude-code >/dev/null 2>&1 || true
  "$AGY_BIN" mcp add claude-code "$(command -v claude)" mcp serve
fi

say "Smoke test: /hydrogen through a fresh Claude Code session (uses no Claude tokens)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
TO=""; command -v timeout >/dev/null && TO="timeout 180"
out="$(cd "$TMP" && CLAUDE_CODE_PLUGIN_DIRS="$MOD" $TO claude -p "/hydrogen reply with just: pong" 2>&1)" || true
echo "$out" | tail -4
if grep -qi "pong" <<<"$out" && grep -q "SUCCESS" <<<"$out"; then
  say "Smoke test passed. Restart Claude Code (and the desktop app's Code tab) to pick everything up."
else
  die "Smoke test failed: /hydrogen did not answer. Check that agy works on its own: agy -p hi --model \"Gemini 4 Hydrogen (High)\""
fi

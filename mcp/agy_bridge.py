#!/usr/bin/env python3
"""Minimal stdio MCP server that exposes Google Antigravity (agy) Gemini models to Claude Code.

Tools:
  gemini     - run a prompt on a Gemini model through `agy -p`, optionally continuing a conversation
  gemini_models - list the model names agy accepts
Shared context: agy runs in the same working directory Claude is in (or `cwd`), so both see the same
files; pass `conversation_id` back to continue a Gemini thread; `context` lets Claude hand over notes.
"""
import base64, json, os, re, stat, subprocess, sys, time

AGY = os.path.expanduser(os.environ.get("AGY_BIN") or "~/.local/bin/agy")
ALIASES = {
    "neon": "Gemini 4 Neon (High)",
    "hydrogen": "Gemini 4 Hydrogen (High)",
    "carbon": "Gemini 4 Carbon (High)",
    "orchestrator": "Orchestrator (Neon)",
}

TOOLS = [
    {
        "name": "gemini",
        "description": (
            "Ask a Gemini model via the Antigravity CLI (agy). Runs as an agent in the given working "
            "directory (sandboxed to it in the default 'auto' mode: set cwd to the folder Gemini needs), so it can read/edit the same files as Claude. Returns its reply and a "
            "conversation_id; pass that back to continue the same Gemini thread. "
            "If Gemini generates images (e.g. 'generate an image of ...'), they are returned as images with their file paths."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Task or question for Gemini."},
                "model": {
                    "type": "string",
                    "description": "neon | hydrogen | carbon | orchestrator, or an exact agy model name like 'Gemini 4 Neon (XHigh)'. Default neon.",
                },
                "context": {"type": "string", "description": "Optional shared context/notes from Claude, prepended to the prompt."},
                "conversation_id": {"type": "string", "description": "Continue an earlier Gemini conversation."},
                "cwd": {"type": "string", "description": "Working directory (default: Claude Code's current directory)."},
                "mode": {"type": "string", "enum": ["plan", "accept-edits", "auto"], "description": "agy execution mode. Default 'auto': Gemini runs commands and edits without asking, sandboxed to the working directory (it cannot see files outside cwd). 'accept-edits' = agy's own default: edits allowed, most commands denied in this non-interactive mode. 'plan' = writes a plan and stops."},
                "timeout_seconds": {"type": "integer", "description": "Default 900."},
                "return_images": {"type": "boolean", "description": "Attach images Gemini generates (default true). Up to 4 per call, each under 4 MB."},
                "image_wait_seconds": {"type": "integer", "description": "How long to wait for an image generator to finish its file. Default 180."},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "gemini_models",
        "description": "List the model names agy accepts and the short aliases.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


BRAIN = os.path.expanduser(os.environ.get("AGY_BRAIN_DIR") or "~/.gemini/antigravity-cli/brain")
IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 4 * 1024 * 1024


CONV_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")


def valid_conv_id(conv_id):
    return bool(conv_id) and CONV_ID_RE.fullmatch(conv_id) is not None


def images_in(conv_id):
    """Image files Gemini produced in its conversation folder: {path: (mtime, size)}."""
    found = {}
    if not valid_conv_id(conv_id):
        return found
    root = os.path.join(BRAIN, conv_id)
    if not os.path.isdir(root):
        return found
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith(".")]  # skip .system_generated, .user_uploaded
        for f in files:
            if os.path.splitext(f)[1].lower() in IMAGE_EXT:
                fp = os.path.join(d, f)
                try:
                    st = os.lstat(fp)
                except OSError:
                    continue  # vanished mid-walk
                if stat.S_ISREG(st.st_mode) and st.st_size > 0:  # no symlinks, no empty placeholders
                    found[fp] = (st.st_mtime, st.st_size)
    return found


def wait_for_images(conv_id, before, expect, wait_s):
    """Return new image paths. If an image subagent ran, wait (up to wait_s) for files to appear and settle."""
    if not valid_conv_id(conv_id):
        return []
    deadline = time.monotonic() + (wait_s if expect else 0)
    last = None
    while True:
        now = {k: v for k, v in images_in(conv_id).items() if before.get(k) != v}
        if now and now == last:
            return sorted(now, key=lambda k: now[k][0])
        if time.monotonic() >= deadline:
            return sorted(now, key=lambda k: now[k][0])
        last = now
        time.sleep(2)


def is_image_step(su):
    """True when a step is agy's image generator (subagent type or tool name), not a mere mention of images."""
    for sub in (su.get("subagent_info") or {}).get("subagents") or []:
        if "image" in str(sub.get("type_name", "")).lower():
            return True
    tool = str(su.get("tool_name", "")).lower()
    return "generate_image" in tool or "image_gen" in tool


def describe_failed_step(su):
    info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {}
    err = su.get("error") or info.get("error") or ""
    if isinstance(err, dict):
        err = err.get("message") or json.dumps(err)
    err = str(err).split("\n")[0]  # first line is the useful part
    params = info.get("parameters") if isinstance(info.get("parameters"), dict) else {}
    what = params.get("CommandLine") or su.get("tool_name") or su.get("step_type") or "a step"
    return f"{str(what)[:200]}" + (f" ({str(err)[:300]})" if err else "")


def run_gemini(a):
    """Returns (content blocks, is_error)."""
    model = a.get("model") or "neon"
    model = ALIASES.get(model.lower().strip(), model)
    prompt = a["prompt"]
    if a.get("context"):
        prompt = f"Shared context from Claude (the orchestrating agent):\n{a['context']}\n\nTask:\n{prompt}"
    cmd = [AGY, "-p", prompt, "--model", model, "--output-format", "stream-json"]
    mode = a.get("mode") or "auto"
    if mode not in ("auto", "accept-edits", "plan"):
        return [{"type": "text", "text": f"Invalid mode: {mode!r} (use auto, accept-edits or plan)"}], True
    cmd += ["--mode", mode]
    conv = a.get("conversation_id")
    if conv:
        if not valid_conv_id(conv):
            return [{"type": "text", "text": f"Invalid conversation_id: {conv!r}"}], True
        cmd += ["--conversation", conv]
    before = images_in(conv)
    cwd = a.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    if not os.path.isdir(cwd):
        return [{"type": "text", "text": f"Working directory does not exist: {cwd}"}], True
    timeout = a.get("timeout_seconds")
    timeout = 900 if timeout is None else max(1, int(timeout))
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return [{"type": "text", "text": f"agy timed out after {timeout}s"}], True
    except OSError as e:
        return [{"type": "text", "text": f"Could not run agy ({AGY}): {e}"}], True

    result, expect_images, failed_steps = None, False, []
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("event") == "init":
            conv = ev.get("conversation_id") or conv
        elif ev.get("event") == "result":
            result = ev.get("result") or {}
        su = ev.get("step_update") or {}
        if not isinstance(su, dict):
            continue
        if is_image_step(su):
            expect_images = True
        if su.get("state") == "ERROR":
            failed_steps.append(describe_failed_step(su))
    if result is None:
        raw = (p.stdout[-3000:] + "\n" + p.stderr[-3000:]).strip()
        return [{"type": "text", "text": f"agy exited {p.returncode} without a result.\n{raw}"}], True
    conv = result.get("conversation_id") or conv

    content = []
    imgs = []
    if a.get("return_images", True):
        wait_s = a.get("image_wait_seconds")
        wait_s = 180 if wait_s is None else max(0, int(wait_s))
        imgs = wait_for_images(conv, before, expect_images, wait_s)
    sendable = []
    for fp in imgs:
        try:
            if os.path.getsize(fp) <= MAX_IMAGE_BYTES:
                sendable.append(fp)
        except OSError:
            pass
    sent = []
    for fp in sendable[-MAX_IMAGES:]:
        try:
            with open(fp, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        content.append({"type": "image", "data": base64.b64encode(data).decode(),
                        "mimeType": IMAGE_EXT[os.path.splitext(fp)[1].lower()]})
        sent.append(fp)
    text = str(result.get("response") or "").strip()
    if result.get("error"):
        text += f"\n\nagy error: {result.get('error')}"
    denied = result.get("denied_actions") if isinstance(result.get("denied_actions"), list) else []
    if denied and not failed_steps:
        failed_steps = ["denied: " + ", ".join(str(d.get("display_name") or d.get("action")) for d in denied if isinstance(d, dict))]
    if failed_steps:
        text += ("\n\nSteps that failed (in print mode agy cannot ask for permission, so commands that "
                 "need approval are denied and the run can end early):\n- " + "\n- ".join(failed_steps[:10]))
    if not text.strip() and not imgs:
        text = ("(Gemini returned an empty reply. Usually it tried to run a command that needed approval, "
                "which print mode cannot give. Ask again and tell it not to run shell commands, or to put "
                "the answer in its reply text.)")
    if imgs:
        text += "\n\nImages Gemini produced (attached: %d):\n" % len(sent) + "\n".join(imgs)
    elif expect_images:
        text += "\n\n(An image generator ran, but no image file appeared within the wait time.)"
    text += f"\n\n[model: {model} | conversation_id: {conv} | status: {result.get('status')}]"
    content.insert(0, {"type": "text", "text": text})
    is_err = result.get("status") != "SUCCESS" or (not str(result.get("response") or "").strip() and not imgs)
    return content, is_err


def list_models():
    try:
        p = subprocess.run([AGY, "-p", "x", "--model", "__list__"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"Could not list models: {e}", True
    return (p.stdout + p.stderr).strip() + "\n\nAliases: " + json.dumps(ALIASES), False


def handle(msg):
    m, mid = msg.get("method"), msg.get("id")
    if m == "initialize":
        return {"protocolVersion": msg["params"].get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agy-bridge", "version": "1.0.0"}}
    if m == "tools/list":
        return {"tools": TOOLS}
    if m == "tools/call":
        name, args = msg["params"]["name"], msg["params"].get("arguments") or {}
        if name == "gemini":
            content, err = run_gemini(args)
        elif name == "gemini_models":
            text, err = list_models()
            content = [{"type": "text", "text": text}]
        else:
            content, err = [{"type": "text", "text": f"Unknown tool: {name}"}], True
        return {"content": content, "isError": err}
    if m == "ping":
        return {}
    if mid is not None:
        raise ValueError(f"unknown method {m}")


import threading
_lock = threading.Lock()


def respond(msg):
    try:
        resp = {"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)}
    except Exception as e:
        resp = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": str(e)}}
    with _lock:
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    if "id" not in msg:
        continue  # notification
    if msg.get("method") == "tools/call":
        threading.Thread(target=respond, args=(msg,), daemon=True).start()
    else:
        respond(msg)

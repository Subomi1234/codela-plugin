#!/usr/bin/env python3
"""Codela's tools in Claude Code: a small stdio MCP proxy to Codela's hosted MCP server.

Claude Code starts this (see the plugin's .mcp.json) and talks MCP over stdin/stdout. Each JSON-RPC message
is forwarded to <server>/mcp with your Codela key (the same one the lessons hook uses: saved by /codela:setup,
or CODELA_API_KEY), and the answer is written back. For `production_facts` it fills in `repo` from this
repo's git remote, so the agent only has to name the files.

Standard library only. The key goes only to Codela (or a local dev server), never follows a redirect, and is
never printed.
"""

import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codela_lessons as cl  # noqa: E402  (server_url, api_key, detect_repo, the no-redirect opener)

TIMEOUT_S = 60          # reading production can take a few seconds on a cold cache
NOT_SET_UP = "Codela isn't set up for this machine yet: run /codela:setup in Claude Code."


def _post(msg, key):
    req = urllib.request.Request(f"{cl.server_url()}/mcp", method="POST", data=json.dumps(msg).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "application/json",
                                          "X-Codela-Key": key})
    try:
        with cl._opener.open(req, timeout=TIMEOUT_S) as r:
            body = r.read()
            return r.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except Exception:
            return e.code, None


def _local_answer(msg, why):
    """Answers that keep Claude Code happy when Codela can't be reached (no key, offline)."""
    mid, method = msg.get("id"), msg.get("method")
    if method == "initialize":
        asked = (msg.get("params") or {}).get("protocolVersion") or "2025-06-18"
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": asked, "capabilities": {"tools": {}},
            "serverInfo": {"name": "codela", "version": "proxy"}, "instructions": why}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": []}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32001, "message": why}}


def handle(msg, key, repo):
    if not isinstance(msg, dict):
        return None
    params = msg.get("params")
    if (msg.get("method") == "tools/call" and isinstance(params, dict) and params.get("name") == "production_facts"
            and repo):
        args = params.setdefault("arguments", {})
        if isinstance(args, dict) and not args.get("repo"):
            args["repo"] = repo
    if "id" not in msg:                       # a notification: forward it, nothing to answer
        if key:
            try:
                _post(msg, key)
            except Exception:
                pass
        return None
    if not key:
        return _local_answer(msg, NOT_SET_UP)
    try:
        status, body = _post(msg, key)
    except Exception:
        return _local_answer(msg, "Codela couldn't be reached just now; production facts aren't available.")
    if status == 401:
        return _local_answer(msg, "Your Codela key was refused. Run /codela:setup again.")
    if isinstance(body, dict):
        return body
    return _local_answer(msg, "Codela gave an unexpected answer; production facts aren't available.")


def main():
    key = cl.api_key()
    repo = cl.detect_repo(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            out = handle(msg, key, repo)
        if out is not None:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

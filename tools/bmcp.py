#!/usr/bin/env python3
"""Minimal client for the Blender MCP addon socket (127.0.0.1:9876).

The addon (BlenderMCP addon.py) accepts one JSON command per connection:
{"type": <cmd>, "params": {...}} and replies with one JSON response.

Usage:
  bmcp.py scene                            -> get_scene_info
  bmcp.py shot <filepath> [max_size]       -> viewport screenshot -> filepath
  bmcp.py exec "<code>"                    -> execute Blender python code
  bmcp.py exec -                           -> execute code read from stdin
"""
import json
import socket
import sys

HOST, PORT = "127.0.0.1", 9876


def call(cmd_type, params=None, timeout=1800):
    s = socket.create_connection((HOST, PORT), timeout=30)
    s.sendall(json.dumps({"type": cmd_type, "params": params or {}}).encode("utf-8"))
    s.settimeout(timeout)
    buf = b""
    while True:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            return {"status": "error", "message": "timeout waiting for response"}
        if not chunk:
            break
        buf += chunk
        try:
            return json.loads(buf.decode("utf-8"))
        except json.JSONDecodeError:
            continue
    return {"status": "error", "message": "no response from Blender"}


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    cmd = sys.argv[1]
    if cmd == "scene":
        resp = call("get_scene_info")
    elif cmd == "shot":
        if len(sys.argv) < 3:
            print("usage: bmcp.py shot <filepath> [max_size]", file=sys.stderr)
            sys.exit(2)
        ms = int(sys.argv[3]) if len(sys.argv) > 3 else 1024
        resp = call("get_viewport_screenshot", {"filepath": sys.argv[2], "max_size": ms})
    elif cmd == "exec":
        code = sys.stdin.read() if sys.argv[2] == "-" else sys.argv[2]
        resp = call("execute_code", {"code": code})
    else:
        print(__doc__)
        sys.exit(2)
    print(json.dumps(resp, indent=2))
    sys.exit(0 if resp.get("status") == "success" else 1)


if __name__ == "__main__":
    main()
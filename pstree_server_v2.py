#!/usr/bin/env python3
"""
pstree backend server
Reads /proc on Linux and serves the process tree as JSON over HTTP.

Usage:
    python3 pstree_server.py              # serves on http://localhost:7878
    python3 pstree_server.py --port 9000  # custom port
    python3 pstree_server.py --host 0.0.0.0  # expose on network (careful!)

Endpoints:
    GET /api/tree          → full process tree as JSON
    GET /api/tree?pid=N    → subtree rooted at PID N
    GET /                  → serves pstree_stable.html from same directory
    GET /health            → {"ok": true}
"""

import os
import sys
import json
import time
import argparse
import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs


# ─────────────────────────────────────────────────────────────────────────────
# /proc reading
# ─────────────────────────────────────────────────────────────────────────────

# Cache uid→username to avoid re-reading /etc/passwd every refresh
_uid_cache: dict[str, str] = {}
_boot_time: float = 0.0

def _get_boot_time() -> float:
    global _boot_time
    if _boot_time:
        return _boot_time
    try:
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("btime"):
                    _boot_time = float(line.split()[1])
                    return _boot_time
    except OSError:
        pass
    _boot_time = time.time()
    return _boot_time


def _uid_to_user(uid: str) -> str:
    if uid in _uid_cache:
        return _uid_cache[uid]
    try:
        with open("/etc/passwd") as f:
            for line in f:
                parts = line.strip().split(":")
                if len(parts) >= 3 and parts[2] == uid:
                    _uid_cache[uid] = parts[0]
                    return parts[0]
    except OSError:
        pass
    _uid_cache[uid] = uid
    return uid


def _read_status(pid_dir: str) -> dict:
    info = {}
    try:
        with open(os.path.join(pid_dir, "status")) as f:
            for line in f:
                k, _, v = line.partition(":")
                info[k.strip()] = v.strip()
    except OSError:
        pass
    return info


def _read_cmdline(pid_dir: str) -> str:
    try:
        with open(os.path.join(pid_dir, "cmdline"), "rb") as f:
            raw = f.read(512)
        decoded = raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
        return decoded[:256]  # cap length
    except OSError:
        return ""


def _read_stat(pid_dir: str) -> dict:
    """
    Parse /proc/<pid>/stat for:
      - process state (R/S/D/Z/T/I)
      - start time (ticks since boot → real datetime)
    """
    result = {"state": "S", "start": None}
    try:
        with open(os.path.join(pid_dir, "stat")) as f:
            raw = f.read()

        # Name is in parens and may contain spaces/parens itself
        # Format: pid (name) state ppid ...
        rp = raw.rfind(")")
        if rp == -1:
            return result
        after = raw[rp + 2:].split()
        result["state"] = after[0] if after else "S"

        # Field 22 (0-indexed after name) = starttime in clock ticks
        # after[0]=state, after[1]=ppid, ... after[19]=starttime
        if len(after) > 19:
            ticks_per_sec = os.sysconf("SC_CLK_TCK")
            starttime_ticks = int(after[19])
            boot = _get_boot_time()
            start_epoch = boot + (starttime_ticks / ticks_per_sec)
            dt = datetime.datetime.fromtimestamp(start_epoch)
            result["start"] = dt.strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, ValueError, IndexError):
        pass
    return result


def read_processes() -> dict:
    """
    Read all processes from /proc.
    Returns dict: {pid_int: {...process fields...}}
    """
    procs = {}

    try:
        entries = list(os.scandir("/proc"))
    except OSError as e:
        print(f"[ERROR] Cannot read /proc: {e}", file=sys.stderr)
        return procs

    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        pid_dir = entry.path

        status = _read_status(pid_dir)
        if not status:
            continue  # process died mid-scan

        name    = status.get("Name", f"pid{pid}")
        ppid    = int(status.get("PPid", 0))
        uid_raw = status.get("Uid", "0").split()[0]
        user    = _uid_to_user(uid_raw)

        cmdline = _read_cmdline(pid_dir)
        # Kernel threads have empty cmdline — wrap name in brackets
        if not cmdline:
            display_name = f"[{name}]"
        else:
            display_name = name

        stat_info = _read_stat(pid_dir)

        procs[pid] = {
            "pid":      pid,
            "ppid":     ppid,
            "name":     display_name,
            "user":     user,
            "cmd":      cmdline or f"[{name}]",
            "state":    stat_info["state"],
            "start":    stat_info["start"] or "",
            "children": []   # filled in next pass
        }

    # Wire parent→child links
    orphans = []
    for pid, proc in procs.items():
        ppid = proc["ppid"]
        if ppid in procs and ppid != pid:
            procs[ppid]["children"].append(proc)
        elif pid != 1 and ppid not in procs:
            orphans.append(proc)

    # Sort children by PID for stable output
    def sort_children(node):
        node["children"].sort(key=lambda p: p["pid"])
        for child in node["children"]:
            sort_children(child)

    for proc in procs.values():
        proc["children"].sort(key=lambda p: p["pid"])

    # Attach orphaned processes under PID 1 if it exists
    if orphans and 1 in procs:
        procs[1]["children"].extend(orphans)
        procs[1]["children"].sort(key=lambda p: p["pid"])

    return procs


def build_tree(root_pid: int = 1) -> dict | None:
    procs = read_processes()
    if root_pid not in procs:
        return None
    return procs[root_pid]


# ─────────────────────────────────────────────────────────────────────────────
# HTTP server
# ─────────────────────────────────────────────────────────────────────────────

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        # Quiet logging — only show errors
        if args and str(args[1]) not in ("200", "304"):
            super().log_message(fmt, *args)

    def _send_json(self, data: dict | list, status: int = 200):
        body = json.dumps(data, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type",  "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: str):
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            self.send_error(404, "File not found")
            return
        ext = os.path.splitext(path)[1]
        mime = {".html": "text/html", ".js": "application/javascript",
                ".css": "text/css"}.get(ext, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type",   mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path   = parsed.path.rstrip("/") or "/"
        params = parse_qs(parsed.query)

        # ── /health ──────────────────────────────────────────────────────────
        if path == "/health":
            self._send_json({"ok": True, "ts": time.time()})

        # ── /api/tree ────────────────────────────────────────────────────────
        elif path == "/api/tree":
            root_pid = int(params.get("pid", ["1"])[0])
            t0   = time.perf_counter()
            tree = build_tree(root_pid)
            elapsed = round((time.perf_counter() - t0) * 1000, 1)
            if tree is None:
                self._send_json({"error": f"PID {root_pid} not found"}, 404)
            else:
                self._send_json({"tree": tree, "elapsed_ms": elapsed,
                                 "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")})

        # ── /api/kill ────────────────────────────────────────────────────────
        elif path == "/api/kill":
            import signal as _signal
            pid = int(params.get("pid", ["0"])[0])
            sig = int(params.get("signal", ["15"])[0])   # default SIGTERM
            if pid <= 1:
                self._send_json({"error": "Cannot kill PID 1"}, 400)
            else:
                try:
                    os.kill(pid, sig)
                    self._send_json({"ok": True, "pid": pid, "signal": sig})
                except ProcessLookupError:
                    self._send_json({"error": f"PID {pid} not found"}, 404)
                except PermissionError:
                    self._send_json({"error": f"Permission denied to kill PID {pid}"}, 403)

        # ── / → serve the HTML UI ────────────────────────────────────────────
        elif path == "/":
            html_path = os.path.join(SCRIPT_DIR, "pstree_stable.html")
            self._send_file(html_path)

        else:
            self.send_error(404)

    def do_OPTIONS(self):
        # CORS preflight
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="pstree web server")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=7878,
                        help="Bind port (default: 7878)")
    args = parser.parse_args()

    server = HTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}"
    print(f"pstree server running at  {url}")
    print(f"  UI   →  {url}/")
    print(f"  API  →  {url}/api/tree")
    print(f"  Press Ctrl+C to stop.\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()

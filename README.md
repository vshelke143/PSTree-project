# PSTree — Interactive Process Tree Visualizer for Linux

```
systemd [INIT]
   │
   ├── sshd [SYS]
   ├── nginx [SYS]
   └── [kworker] [KRN]
        │
        ├── bash [APP]
        └── worker [APP]
```

**Author:** Vishal Shelke — Master of Science in Computer Science
**Guide:** Nitin Patil Sir
**Date:** July 2026

---

## Table of Contents

1. [Introduction](#1-introduction)
   - [Motivation](#11-motivation)
   - [Objectives](#12-objectives)
2. [System Architecture](#2-system-architecture)
   - [Architecture Diagram](#21-architecture-diagram)
   - [Backend](#22-backend)
   - [Frontend](#23-frontend)
3. [Technology Stack](#3-technology-stack)
4. [Implementation](#4-implementation)
   - [Backend: Reading /proc](#41-backend-reading-proc)
   - [Tree Building Algorithm](#42-tree-building-algorithm)
   - [Frontend: Stable DOM Tree](#43-frontend-stable-dom-tree)
5. [Features](#5-features)
6. [Node Classification](#6-node-classification)
7. [API Reference](#7-api-reference)
8. [Challenges and Solutions](#8-challenges-and-solutions)
9. [Future Work](#9-future-work)
10. [Conclusion](#10-conclusion)
11. [References](#references)

---

## 1. Introduction

PSTree is a real-time, web-based process tree visualizer for Linux systems. It reads the `/proc` filesystem and renders the complete system process hierarchy as an interactive, color-coded tree using pure HTML and CSS.

Traditional Linux process monitoring tools such as `ps`, `pstree`, and `top` produce dense text output that is difficult to read and lacks interactivity. Existing visual tools rely on SVG or Canvas with zoom and pan controls, which create a clunky user experience.

PSTree solves these problems by using a **stable DOM-based layout** that requires no zoom, no pan, and no external dependencies.

### 1.1 Motivation

The four core problems with existing tools:

1. **Dense output** — Command-line tools produce flat, text-heavy output that is cognitively demanding.
2. **No visual hierarchy** — Parent-child relationships are buried in ASCII indentation.
3. **Zero interactivity** — No search, no filtering, no collapse/expand, no kill actions.
4. **Unstable visualizers** — Canvas-based tools with zoom/pan break reading flow.

### 1.2 Objectives

- Build a lightweight process tree viewer with zero dependencies.
- Render the tree using HTML/CSS instead of SVG/Canvas.
- Provide real-time search, filtering, and process termination.
- Color-code processes by type and state for instant recognition.
- Support both live server mode and offline demo mode.

---

## 2. System Architecture

PSTree follows a clean two-tier client-server architecture.

### 2.1 Architecture Diagram

```
┌─────────────────────────┐    HTTP/JSON    ┌──────────────────────────┐
│      Python Backend     │ ───────────────▶│      Web Frontend        │
│   pstree_server_v2.py   │                 │    pstree_stable.html    │
│  Reads /proc, serves    │ ◀───────────────│    Renders DOM tree      │
│         JSON            │                 │                          │
└─────────────────────────┘                 └──────────────────────────┘
```

### 2.2 Backend

The backend is a single Python file that:

- Iterates `/proc/[pid]` directories using `os.scandir`.
- Reads `status`, `stat`, and `cmdline` for each process.
- Builds a nested JSON tree with parent-child relationships.
- Serves the tree via HTTP using Python's `http.server`.

### 2.3 Frontend

The frontend is a single HTML file that:

- Fetches process data via the Fetch API.
- Renders the tree using DOM elements and CSS Flexbox.
- Handles all interactivity: search, collapse, hover, kill, theme toggle.
- Contains embedded demo data for offline operation.

---

## 3. Technology Stack

| Layer | Technology | Rationale |
|---|---|---|
| Backend | Python 3 (stdlib only) | `http.server`, `os`, `json` |
| Frontend | Vanilla JavaScript | No frameworks, direct DOM control |
| Styling | CSS3 (Flexbox, Variables) | No Bootstrap, instant theming |
| Data Source | Linux `/proc` filesystem | Native, zero overhead |

**Zero Dependencies Philosophy:**

- No `pip install` required.
- No `npm install` required.
- No build step or transpilation.
- Single-file deployment: copy and run.

---

## 4. Implementation

### 4.1 Backend: Reading /proc

The Linux kernel exposes process information through the virtual `/proc` filesystem. For each running process, there exists a directory named by its PID.

```python
def read_processes():
    procs = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        status = read_status(entry.path)
        stat = read_stat(entry.path)
        cmd = read_cmdline(entry.path)
        procs[pid] = {
            "pid": pid,
            "ppid": status.get("PPid", 0),
            "name": status.get("Name", "unknown"),
            "user": uid_to_user(status.get("Uid")),
            "state": stat["state"],
            "start": stat["start"],
            "children": []
        }
    # Wire parent-child links
    for pid, proc in procs.items():
        ppid = proc["ppid"]
        if ppid in procs and ppid != pid:
            procs[ppid]["children"].append(proc)
    return procs
```
*Listing 1: Core /proc scanning logic*

### 4.2 Tree Building Algorithm

The backend uses a two-pass algorithm:

1. **Pass 1:** Collect all processes into a flat dictionary keyed by PID.
2. **Pass 2:** Wire parent-child relationships using the PPID field.

**Orphan Handling:** Processes whose parent no longer exists are attached to PID 1 (systemd), ensuring the tree remains fully connected.

**Kernel Threads:** Processes with empty `cmdline` are kernel threads. Their `Name` is wrapped in brackets: `[kworker/0]`.

### 4.3 Frontend: Stable DOM Tree

**Key Innovation:** The tree is rendered using pure HTML and CSS instead of SVG or Canvas.

- Each node is a `<div>` styled with Flexbox.
- Children are arranged in a horizontal row.
- Connectors are `<div>` elements with `background-color`.
- Vertical connectors: `width: 1.5px`.
- Horizontal connectors: `height: 1.5px`.

**Advantages:**

- No zoom or pan required — tree scrolls naturally.
- No coordinate calculations or transform matrices.
- Responsive to any screen size.
- Accessible to screen readers.
- Easy to maintain and extend.

---

## 5. Features

### 5.1 Live Search
Filter processes by name or PID in real time. Matching nodes highlight; non-matching branches dim to 20% opacity. Auto-expands paths to deep matches.

### 5.2 Color Coding
Each node displays a type chip and state chip for instant visual recognition.

### 5.3 Hover Details
A side panel shows PID, PPID, user, state, start time, command line, and child count.

### 5.4 Process Termination
Send `SIGTERM` (graceful) or `SIGKILL` (force) directly from the UI. PID 1 is protected.

### 5.5 Theme Toggle
One-click switch between dark and light modes using CSS custom properties.

### 5.6 Auto-Refresh
Configurable intervals (3s, 10s, off). Falls back to embedded demo data when offline.

---

## 6. Node Classification

**Process Type**

| Type | Label | Color | Criteria | Examples |
|---|---|---|---|---|
| INIT | `INIT` | Purple | PID 1 or `systemd` | `systemd` |
| SYS | `SYS` | Green | Known daemon or root | `sshd`, `nginx`, `dockerd` |
| APP | `APP` | Blue | Regular user process | `vim`, `python3`, `node` |
| SVC | `SVC` | Magenta | Desktop service | `gnome-shell`, `pipewire` |
| KRN | `[KRN]` | Grey | Kernel thread | `[kworker/0]` |

**Process State**

| State | Label | Color | Meaning |
|---|---|---|---|
| R | `RUN` | Green | Running on CPU |
| S | `SLP` | Blue | Sleeping (interruptible) |
| D | `DSK` | Orange | Uninterruptible disk wait |
| Z | `ZMB` | Red | Zombie (defunct) |
| T | `STP` | Orange | Stopped by signal |
| I | `IDL` | Grey | Idle / kernel thread |

---

## 7. API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/` | GET | Serves the HTML UI |
| `/api/tree` | GET | Full process tree as JSON |
| `/api/tree?pid=N` | GET | Subtree rooted at PID N |
| `/api/kill?pid=N&signal=S` | GET | Send signal S to PID N |
| `/health` | GET | Health check |

**Sample API Response:**

```json
{
  "tree": {
    "pid": 1,
    "name": "systemd",
    "ppid": 0,
    "user": "root",
    "cmd": "systemd --system",
    "state": "S",
    "start": "2026-07-07 10:30:00",
    "children": [...]
  },
  "elapsed_ms": 12.3,
  "ts": "2026-07-10 14:00:00"
}
```

---

## 8. Challenges and Solutions

| Challenge | Problem | Solution |
|---|---|---|
| Canvas Complexity | SVG zoom/pan is clunky | HTML/CSS Flexbox tree |
| Orphan Processes | Parent died, PPID invalid | Attach to PID 1 |
| Kernel Threads | Empty cmdline | Wrap name in brackets |
| UID Resolution | Slow `/etc/passwd` reads | Cache dictionary |
| Boot Time | Ticks since boot | Read `btime` from `/proc/stat` |
| Offline UX | UI breaks without server | Embedded demo data |

---

## 9. Future Work

- **CPU/Memory Bars** — Show per-process resource usage inside nodes.
- **WebSocket Feed** — Push updates instead of polling.
- **Export/Snapshot** — Save tree as JSON, PNG, or SVG.
- **Authentication** — HTTP Basic Auth with user-scoped views.
- **Alerts** — Auto-highlight anomalies like zombies or high CPU.
- **Container Awareness** — Group processes by Docker container.

---

## 10. Conclusion

PSTree is a lightweight, zero-dependency, interactive process tree visualizer for Linux. By replacing SVG canvas with pure HTML and CSS, it delivers a stable, scrollable, zoom-free tree that feels natural to navigate.

**Key Achievements:**

- Two files, approximately 850 lines of code.
- Zero external dependencies.
- Works out of the box on any Linux machine with Python 3.
- Solves real usability problems with existing process monitoring tools.

---

## Quick Start

```bash
# Run the server
python3 pstree_server_v2.py

# Open in browser
http://127.0.0.1:7878
```

Or open `pstree_stable.html` directly in a browser for offline demo mode (no server required).

**Custom options:**

```bash
python3 pstree_server_v2.py --port 9000
python3 pstree_server_v2.py --host 0.0.0.0 --port 9000
```

---

## References

1. [Linux Kernel Documentation — /proc Filesystem](https://www.kernel.org/doc/html/latest/filesystems/proc.html)
2. [Python 3 Documentation — http.server Module](https://docs.python.org/3/library/http.server.html)
3. [MDN Web Docs — Fetch API](https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API)
4. [MDN Web Docs — CSS Flexbox](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_Flexible_Box_Layout)

---

**Vishal Shelke**
Master of Science in Computer Science
Guide: Nitin Patil Sir
July 2026

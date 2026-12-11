"""Talks to one running editor: finds it, runs helper calls, returns their results.

A call writes its request to a JSON file, sends the editor a short bootstrap command
(well below the editor's 8 KB receive buffer) that imports the editor-side helper from
this repository and runs the request, and reads the reply from another JSON file. Only
the bootstrap and a tiny status travel over the socket.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import uuid
from pathlib import Path

from .editor_launch import DEFAULT_STARTUP_TIMEOUT, find_project_file, launch_editor, running_editor_pid
from .machine_lock import LockTimeout, MachineLock
from .remote_exec import (MODE_EXEC_FILE, Broadcast, CommandChannel, ConnectFailed, RemoteExecutionError,
                          RemoteNode, Settings, new_node_id, normalize_dir)

HELPER_PACKAGE = "ue_mcp_editor"
EDITOR_SIDE_DIR = Path(__file__).resolve().parent / "editor_side"

BOOTSTRAP = """import sys
_d = r'{helper_dir}'
if _d not in sys.path:
    sys.path.insert(0, _d)
import {package} as _uem
_uem = _uem.ensure_current('{helper_hash}')
_uem.handle(r'{request}', r'{response}')
"""


class EditorUnavailable(Exception):
    """No editor of the configured project answers."""


class EditorStartupError(EditorUnavailable):
    """The editor could not be started or did not become reachable."""


class EditorCallError(Exception):
    """The editor ran the call and reported an error."""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.details = details or {}


def helper_hash() -> str:
    h = hashlib.sha1()
    root = EDITOR_SIDE_DIR / HELPER_PACKAGE
    for path in sorted(root.rglob("*.py")):
        h.update(path.relative_to(root).as_posix().encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


class EditorLink:
    def __init__(self, project_dir: str | Path, settings: Settings | None = None,
                 work_dir: str | Path | None = None, default_timeout: float = 60.0,
                 discover_timeout: float = 2.0, lock_timeout: float = 120.0, *,
                 editor_exe: str | Path | None = None, auto_start: bool = False,
                 startup_timeout: float = DEFAULT_STARTUP_TIMEOUT):
        project = Path(project_dir).resolve()
        self.project_file = project if project.suffix.casefold() == ".uproject" else None
        self.project_dir = project.parent if self.project_file else project
        self.settings = settings or Settings.from_project(self.project_dir)
        self.editor_exe = Path(editor_exe).resolve() if editor_exe else None
        self.auto_start = auto_start
        self.startup_timeout = startup_timeout
        self.node_id = new_node_id()
        base = Path(work_dir) if work_dir else Path(tempfile.gettempdir()) / "ue-mcp"
        self.work_dir = base / f"calls-{os.getpid()}"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.default_timeout = default_timeout
        self.discover_timeout = discover_timeout
        self.lock_timeout = lock_timeout
        self._seq = 0
        self.last_node: RemoteNode | None = None
        self._last_ok = 0.0
        self.node_cache_seconds = 120.0

    # ------------------------------------------------------------------ discovery
    def discover(self, timeout: float | None = None) -> list[RemoteNode]:
        with Broadcast(self.settings, self.node_id) as bc:
            return bc.discover(timeout or self.discover_timeout)

    def _matches_target(self, node: RemoteNode) -> bool:
        if not node.matches_project(self.project_dir):
            return False
        name = node.info.get("project_name") or ""
        return self.project_file is None or name.casefold() == self.project_file.stem.casefold()

    def _find_target(self, bc: Broadcast, start_if_needed: bool) -> RemoteNode:
        nodes = bc.discover(self.discover_timeout, want=self._matches_target)
        node = next((node for node in nodes if self._matches_target(node)), None)
        if node is None and start_if_needed:
            node = self._start_target(bc)
        if node is not None:
            self.last_node = node
            return node
        others = ", ".join(f"{n.info.get('project_name') or '(no project)'} at {n.project_root}" for n in nodes) or "none"
        hint = ""
        if self.settings.enabled is False:
            hint = " Remote execution is turned off in this project's settings."
        raise EditorUnavailable(
            f"no running editor has the project {normalize_dir(self.project_dir)} open "
            f"(editors that answered: {others}).{hint}")

    def _start_target(self, bc: Broadcast) -> RemoteNode:
        if self.settings.enabled is not True:
            raise EditorStartupError("Enable Python remote execution for the configured project before starting it through MCP.")
        project_key = hashlib.sha256(normalize_dir(self.project_dir).encode()).hexdigest()[:32]
        lock = MachineLock("ue-mcp-start-" + project_key)
        deadline = time.monotonic() + self.startup_timeout
        try:
            with lock.hold(self.startup_timeout):
                # Another MCP server may have opened the project while we were waiting for the lock.
                nodes = bc.discover(min(self.discover_timeout, deadline - time.monotonic()), want=self._matches_target)
                for node in nodes:
                    if self._matches_target(node):
                        return node
                project_file = self.project_file or find_project_file(self.project_dir)
                pid = running_editor_pid(project_file)
                if time.monotonic() >= deadline:
                    raise EditorStartupError("Timed out checking for an Unreal Editor process before startup.")
                process = None
                if pid is None:
                    process = launch_editor(self.editor_exe, project_file)
                    pid = process.pid
        except LockTimeout as e:
            raise EditorStartupError("Another MCP session is starting the configured Unreal project.") from e
        except (OSError, ValueError) as e:
            raise EditorStartupError(f"Unable to start Unreal Editor: {e}") from e

        log = self.project_dir / "Saved" / "Logs" / f"{project_file.stem}.log"
        while (remaining := deadline - time.monotonic()) > 0:
            if process is not None and (exit_code := process.poll()) is not None:
                raise EditorStartupError(f"Unreal Editor (PID {pid}) exited during startup ({exit_code}). See {log}.")
            for node in bc.discover(min(1.0, remaining), want=self._matches_target):
                if self._matches_target(node):
                    return node
        raise EditorStartupError(
            f"Unreal Editor (PID {pid}) did not answer for {project_file.name} within {self.startup_timeout:g}s. "
            f"Check the editor window or {log} before retrying.")

    # ------------------------------------------------------------------ calls
    def call(self, func: str, args: dict | None = None, timeout: float | None = None, *,
             start_if_needed: bool | None = None) -> dict:
        """Runs `func` in the editor-side helper. Returns the reply dict
        (`result`, plus `stdout`/`log` when the helper captured any)."""
        timeout = float(timeout or self.default_timeout)
        if start_if_needed is None:
            start_if_needed = self.auto_start
        with Broadcast(self.settings, self.node_id) as bc:
            # If a recently reached editor went away, the short connect fails and we look again.
            cached = self.last_node is not None and time.monotonic() - self._last_ok < self.node_cache_seconds
            node = self.last_node if cached else self._find_target(bc, start_if_needed)
            try:
                try:
                    return self._call_node(bc, node, func, args, timeout, 3.0 if cached else 10.0)
                except ConnectFailed:
                    if not cached:
                        raise
                    self.last_node = None
                    try:
                        node = self._find_target(bc, start_if_needed)
                    except EditorStartupError:
                        raise
                    except EditorUnavailable as e:
                        raise EditorCallError(
                            "the editor that answered a moment ago does not answer now: it is busy, showing "
                            f"a modal dialog, or was closed ({e})") from e
                    return self._call_node(bc, node, func, args, timeout, 10.0)
            except LockTimeout as e:
                raise EditorCallError(
                    f"another session kept the editor busy for over {self.lock_timeout:.0f} s; try again") from e
            except TimeoutError as e:
                raise EditorCallError(
                    f"{e}. The editor is busy (or a modal dialog is open). The request is dropped "
                    "if it had not started yet; if it had, it is still running.") from e
            except RemoteExecutionError as e:
                raise EditorCallError(str(e)) from e

    def _call_node(self, bc: Broadcast, node: RemoteNode, func: str, args: dict | None,
                   timeout: float, connect_timeout: float) -> dict:
        self._seq += 1
        stem = f"{self.node_id[:8]}-{self._seq}-{uuid.uuid4().hex[:8]}"
        req_path = self.work_dir / f"{stem}.req.json"
        resp_path = self.work_dir / f"{stem}.resp.json"
        request = {
            "id": stem,
            "func": func,
            "args": args or {},
            # Wall clock: the helper refuses to start a request that waited too long in the
            # editor's queue. Startup and discovery happen before this deadline is set.
            "deadline": time.time() + timeout,
            "work_dir": str(self.work_dir),
        }
        try:
            req_path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
            command = BOOTSTRAP.format(helper_dir=str(EDITOR_SIDE_DIR), package=HELPER_PACKAGE,
                                       helper_hash=helper_hash(), request=str(req_path), response=str(resp_path))
            raw = self._run(bc, node, command, timeout, connect_timeout)
            self._last_ok = time.monotonic()
            reply = _read_json(resp_path)
        finally:
            for p in (req_path, resp_path):
                try:
                    p.unlink()
                except OSError:
                    pass
        if reply is None:
            output = "\n".join(str(o.get("output", "")) for o in raw.get("output") or [])
            raise EditorCallError(
                "the editor did not run the helper: " + (raw.get("result") or output or "no reply file"),
                {"editor_result": raw.get("result"), "editor_output": output})
        if not reply.get("ok"):
            raise EditorCallError(reply.get("error") or "unknown editor-side error", reply)
        return reply

    def _run(self, bc: Broadcast, node: RemoteNode, command: str, timeout: float, connect_timeout: float) -> dict:
        lock = MachineLock("ue-mcp-" + node.node_id)
        with lock.hold(self.lock_timeout):
            with CommandChannel(bc, node.node_id, connect_timeout=connect_timeout) as channel:
                return channel.run(command, MODE_EXEC_FILE, unattended=True, timeout=timeout)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

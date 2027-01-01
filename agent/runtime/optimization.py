"""Approval-gated, Windows-only process optimizations.

Only two actions are available:
- request_close: sends WM_CLOSE to visible windows owned by a user process.
  It never force-terminates a process.
- lower_priority: changes NORMAL/ABOVE_NORMAL to BELOW_NORMAL. The previous
  priority is recorded and can be restored.

Every action is prepared as a short-lived proposal and requires an explicit
local approval request. No AI tool can call approve().
"""
from __future__ import annotations

import getpass
import json
import math
import os
import platform
import secrets
import sqlite3
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

import psutil

NORMAL_PRIORITY_CLASS = 0x00000020
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000

PROPOSAL_TTL_SECONDS = 120
VERIFICATION_DELAY_SECONDS = 15.0
MAX_HISTORY = 50
APPROVAL_HEADER_VALUE = "explicit-user-approval"
PROTECTED_PROCESS_NAMES = {
    "system", "system idle process", "registry", "memory compression", "memcompression", "memorycompression", "wmiprvse.exe",
    "smss.exe", "csrss.exe", "wininit.exe", "services.exe", "lsass.exe",
    "winlogon.exe", "svchost.exe", "fontdrvhost.exe", "dwm.exe",
    "explorer.exe", "electron.exe", "visyst.exe", "librehardwaremonitor.exe",
}


class OptimizationError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _user_leaf(value: Optional[str]) -> str:
    return str(value or "").replace("/", chr(92)).rsplit(chr(92), 1)[-1].casefold()


def _request_windows_close(pid: int) -> int:
    """Post WM_CLOSE to visible top-level windows for one PID; never force-kill."""
    if os.name != "nt":
        return 0

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    get_window_pid = user32.GetWindowThreadProcessId
    get_window_pid.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    get_window_pid.restype = wintypes.DWORD
    is_visible = user32.IsWindowVisible
    is_visible.argtypes = [wintypes.HWND]
    is_visible.restype = wintypes.BOOL
    post_message = user32.PostMessageW
    post_message.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    post_message.restype = wintypes.BOOL

    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    enum_windows = user32.EnumWindows
    enum_windows.argtypes = [enum_proc, wintypes.LPARAM]
    enum_windows.restype = wintypes.BOOL

    WM_CLOSE = 0x0010
    posted = 0

    @enum_proc
    def callback(hwnd, _lparam):
        nonlocal posted
        owner_pid = wintypes.DWORD()
        get_window_pid(hwnd, ctypes.byref(owner_pid))
        if owner_pid.value == pid and is_visible(hwnd):
            if post_message(hwnd, WM_CLOSE, 0, 0):
                posted += 1
        return True

    enum_windows(callback, 0)
    return posted


class OptimizationManager:
    """One-time approval manager with durable local history and post-action evidence."""

    def __init__(
        self,
        *,
        is_windows: Optional[bool] = None,
        process_factory: Optional[Callable[[int], Any]] = None,
        close_request: Optional[Callable[[int], int]] = None,
        current_pid: Optional[int] = None,
        current_user: Optional[str] = None,
        clock: Callable[[], float] = time.time,
        history_db_path: Optional[str] = None,
    ) -> None:
        self.is_windows = (platform.system() == "Windows") if is_windows is None else is_windows
        self.process_factory = process_factory or psutil.Process
        self.close_request = close_request or _request_windows_close
        self.current_pid = os.getpid() if current_pid is None else current_pid
        self.current_user = current_user or getpass.getuser()
        self.clock = clock
        self.pending: Dict[str, Dict[str, Any]] = {}
        self.history: List[Dict[str, Any]] = []
        self._lock = threading.RLock()
        self.history_db_path = history_db_path or self._default_history_db_path()
        if self.history_db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.history_db_path)), exist_ok=True)
        self._history_db = sqlite3.connect(self.history_db_path, check_same_thread=False)
        self._history_db.execute(
            "CREATE TABLE IF NOT EXISTS action_history ("
            "action_id TEXT PRIMARY KEY, created_at REAL NOT NULL, record_json TEXT NOT NULL)"
        )
        self._history_db.commit()
        stored = self._history_db.execute(
            "SELECT record_json FROM action_history ORDER BY created_at DESC LIMIT ?", (MAX_HISTORY,)
        ).fetchall()
        self.history = [json.loads(row[0]) for row in reversed(stored)]

    @staticmethod
    def _default_history_db_path() -> str:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
        return os.path.join(base, "Visyst", "action_history.sqlite3")

    @property
    def supported_actions(self) -> List[Dict[str, str]]:
        if not self.is_windows:
            return []
        return [
            {
                "id": "request_close",
                "label": "Ask app to close",
                "description": "Sends a normal Windows close request. Save prompts are respected; Visyst never force-closes it.",
                "risk": "Review and save unsaved work before approving.",
            },
            {
                "id": "lower_priority",
                "label": "Lower process priority",
                "description": "Moves a Normal/Above Normal process to Below Normal priority.",
                "risk": "The selected app may respond more slowly. Its previous priority can be restored.",
            },
        ]

    def _validate_target(self, pid: int, sampled_processes: List[Dict[str, Any]]):
        if not self.is_windows:
            raise OptimizationError("Process optimization is available only on Windows.", 501)
        if pid <= 0 or pid == self.current_pid:
            raise OptimizationError("Visyst's own monitoring process cannot be changed.")
        sampled = next(
            (item for item in sampled_processes
             if isinstance(item, dict) and item.get("pid") == pid),
            None,
        )
        if not sampled:
            raise OptimizationError("That process is no longer in the latest sampled process list. Refresh and try again.", 409)
        try:
            process = self.process_factory(pid)
            name = str(process.name() or "").strip()
            created = float(process.create_time())
            username = process.username()
            running = process.is_running()
        except psutil.NoSuchProcess as exc:
            raise OptimizationError("The selected process has already exited. Refresh the process list.", 409) from exc
        except (psutil.AccessDenied, psutil.ZombieProcess) as exc:
            raise OptimizationError("Windows did not allow Visyst to inspect this process. No change was made.", 403) from exc
        except Exception as exc:  # noqa: BLE001
            raise OptimizationError("Visyst could not verify the selected process. No change was made.", 409) from exc

        if not running:
            raise OptimizationError("The selected process is no longer running.", 409)
        sampled_name = str(sampled.get("name") or "").strip()
        if not name or name.casefold() != sampled_name.casefold():
            raise OptimizationError("The process identity changed since sampling. Refresh before proposing an action.", 409)
        if name.casefold() in PROTECTED_PROCESS_NAMES:
            raise OptimizationError("This is a protected Windows, Visyst, or monitoring process and cannot be changed.", 403)
        owner = _user_leaf(username)
        if not owner or owner != _user_leaf(self.current_user):
            raise OptimizationError("Visyst can only change processes owned by your current Windows user.", 403)
        return process, name, created, username

    def create_proposal(
        self, *, pid: int, action: str, sampled_processes: List[Dict[str, Any]],
        baseline_metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            return self._create_proposal_unlocked(
                pid=pid, action=action, sampled_processes=sampled_processes,
                baseline_metrics=baseline_metrics,
            )

    def _create_proposal_unlocked(
        self,
        *,
        pid: int,
        action: str,
        sampled_processes: List[Dict[str, Any]],
        baseline_metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if action not in {"request_close", "lower_priority"}:
            raise OptimizationError("That optimization action is not supported.")
        process, name, created, username = self._validate_target(pid, sampled_processes)

        previous_priority = None
        if action == "lower_priority":
            try:
                previous_priority = int(process.nice())
            except (psutil.AccessDenied, psutil.NoSuchProcess) as exc:
                raise OptimizationError("Windows did not allow Visyst to read this process priority.", 403) from exc
            allowed = {NORMAL_PRIORITY_CLASS, ABOVE_NORMAL_PRIORITY_CLASS}
            if previous_priority not in allowed:
                raise OptimizationError("Only Normal or Above Normal priority can be lowered by Visyst.", 409)

        now = self.clock()
        proposal_id = secrets.token_urlsafe(24)
        proposal = {
            "proposal_id": proposal_id,
            "action": action,
            "pid": pid,
            "process_name": name,
            "created_at": now,
            "expires_at": now + PROPOSAL_TTL_SECONDS,
            "process_create_time": created,
            "process_username": username,
            "previous_priority": previous_priority,
            "baseline_metrics": self._sanitize_metrics(baseline_metrics or {}),
            "status": "pending_approval",
            "title": "Ask " + name + " to close" if action == "request_close" else "Lower " + name + " priority",
            "description": (
                "Visyst will send WM_CLOSE to the app's visible windows. The app can show its own save prompt. "
                "Visyst will not terminate it if it remains open."
                if action == "request_close"
                else "Visyst will change this process from Normal/Above Normal to Below Normal. The previous priority is saved for restoration."
            ),
            "risk": (
                "Review and save any unsaved work. Visyst will not force-close the app."
                if action == "request_close"
                else "The app may become less responsive while Below Normal. You can restore its previous priority from action history."
            ),
        }
        self.pending[proposal_id] = proposal
        return self._public_proposal(proposal)

    @staticmethod
    def _public_proposal(proposal: Dict[str, Any]) -> Dict[str, Any]:
        return {key: proposal[key] for key in (
            "proposal_id", "action", "pid", "process_name", "expires_at",
            "status", "title", "description", "risk",
        )}

    def list_pending(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._list_pending_unlocked()

    def _list_pending_unlocked(self) -> List[Dict[str, Any]]:
        now = self.clock()
        result = []
        for proposal in list(self.pending.values()):
            if proposal["status"] == "pending_approval" and now > proposal["expires_at"]:
                proposal["status"] = "expired"
            if proposal["status"] == "pending_approval":
                result.append(self._public_proposal(proposal))
        return result

    def cancel(self, proposal_id: str) -> Dict[str, Any]:
        with self._lock:
            return self._cancel_unlocked(proposal_id)

    def _cancel_unlocked(self, proposal_id: str) -> Dict[str, Any]:
        proposal = self.pending.get(proposal_id)
        if not proposal or proposal["status"] != "pending_approval":
            raise OptimizationError("This proposal is no longer pending.", 409)
        proposal["status"] = "cancelled"
        return {"proposal_id": proposal_id, "status": "cancelled"}

    def _revalidate_proposal(self, proposal: Dict[str, Any]):
        process, name, created, username = self._validate_target(
            int(proposal["pid"]),
            [{"pid": proposal["pid"], "name": proposal["process_name"]}],
        )
        if abs(created - float(proposal["process_create_time"])) > 0.01:
            raise OptimizationError("Windows reused this PID for a different process. No action was taken.", 409)
        if _user_leaf(username) != _user_leaf(proposal["process_username"]):
            raise OptimizationError("The process owner changed. No action was taken.", 409)
        return process

    def approve(self, proposal_id: str) -> Dict[str, Any]:
        with self._lock:
            return self._approve_unlocked(proposal_id)

    def _approve_unlocked(self, proposal_id: str) -> Dict[str, Any]:
        proposal = self.pending.get(proposal_id)
        if not proposal or proposal["status"] != "pending_approval":
            raise OptimizationError("This proposal is no longer pending or has already been used.", 409)
        if self.clock() > float(proposal["expires_at"]):
            proposal["status"] = "expired"
            raise OptimizationError("This proposal expired. Prepare a new one from current telemetry.", 410)

        process = self._revalidate_proposal(proposal)
        record: Dict[str, Any] = {
            "action_id": str(uuid.uuid4()),
            "action": proposal["action"],
            "pid": proposal["pid"],
            "process_name": proposal["process_name"],
            "created_at": self.clock(),
            "status": "failed",
            "message": "",
            "restorable": False,
            "process_create_time": proposal["process_create_time"],
            "previous_priority": proposal["previous_priority"],
            "baseline_metrics": proposal.get("baseline_metrics") or None,
            "after_metrics": None,
            "metric_changes": None,
            "verification_status": "not_run",
            "verification_note": None,
        }
        try:
            if proposal["action"] == "lower_priority":
                process.nice(BELOW_NORMAL_PRIORITY_CLASS)
                actual = int(process.nice())
                if actual != BELOW_NORMAL_PRIORITY_CLASS:
                    raise OptimizationError("Windows did not confirm the requested Below Normal priority.", 502)
                record.update({
                    "status": "applied",
                    "message": "Priority changed to Below Normal. You can restore the previous priority from action history.",
                    "restorable": True,
                    "new_priority": actual,
                    "verification_status": "pending",
                    "verification_due_at": self.clock() + VERIFICATION_DELAY_SECONDS,
                })
            elif proposal["action"] == "request_close":
                posted = int(self.close_request(int(proposal["pid"])))
                if posted <= 0:
                    raise OptimizationError("No visible app window accepted a close request. No process was terminated.", 409)
                record.update({
                    "status": "close_requested",
                    "message": "Windows close request sent. Handle any save prompt in the app. Visyst will not force-close it.",
                    "restorable": False,
                    "verification_status": "pending",
                    "verification_due_at": self.clock() + VERIFICATION_DELAY_SECONDS,
                })
            else:
                raise OptimizationError("Unsupported action.", 400)
        except OptimizationError as exc:
            record["message"] = exc.message
            proposal["status"] = "failed"
            self._append_history(record)
            raise
        except (psutil.AccessDenied, psutil.NoSuchProcess) as exc:
            record["message"] = "Windows denied the change or the process exited. No forceful fallback was attempted."
            proposal["status"] = "failed"
            self._append_history(record)
            raise OptimizationError(record["message"], 409) from exc
        except Exception as exc:  # noqa: BLE001
            record["message"] = "The action failed. No forceful fallback was attempted."
            proposal["status"] = "failed"
            self._append_history(record)
            raise OptimizationError(record["message"], 502) from exc

        proposal["status"] = "applied"
        self._append_history(record)
        return self._public_record(record)

    def restore_priority(self, action_id: str) -> Dict[str, Any]:
        with self._lock:
            return self._restore_priority_unlocked(action_id)

    def _restore_priority_unlocked(self, action_id: str) -> Dict[str, Any]:
        record = next((item for item in self.history if item["action_id"] == action_id), None)
        if not record or record.get("action") != "lower_priority" or record.get("status") != "applied" or not record.get("restorable"):
            raise OptimizationError("This action has no available priority restoration.", 409)
        process, _, created, _ = self._validate_target(
            int(record["pid"]),
            [{"pid": record["pid"], "name": record["process_name"]}],
        )
        if abs(created - float(record["process_create_time"])) > 0.01:
            raise OptimizationError("The original process has exited or its PID was reused.", 409)
        try:
            if int(process.nice()) != BELOW_NORMAL_PRIORITY_CLASS:
                raise OptimizationError("The process priority changed outside Visyst. Refusing to overwrite that change.", 409)
            process.nice(int(record["previous_priority"]))
            restored = int(process.nice()) == int(record["previous_priority"])
            if not restored:
                raise OptimizationError("Windows did not confirm that the previous priority was restored.", 502)
            record["status"] = "restored"
            record["restored_at"] = self.clock()
            record["restorable"] = False
            record["message"] = "Previous process priority restored."
            self._persist_history_record(record)
            return self._public_record(record)
        except (psutil.AccessDenied, psutil.NoSuchProcess) as exc:
            raise OptimizationError("Windows denied priority restoration or the process has exited.", 409) from exc

    @staticmethod
    def _sanitize_metrics(metrics: Dict[str, Any]) -> Dict[str, Any]:
        allowed = ("cpu_pct", "ram_used_pct", "cpu_temp_c", "gpu_usage_pct")
        clean: Dict[str, Any] = {}
        for key in allowed:
            value = metrics.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
                clean[key] = round(float(value), 2)
        timestamp = metrics.get("timestamp")
        if isinstance(timestamp, str):
            clean["timestamp"] = timestamp[:64]
        return clean

    def _append_history(self, record: Dict[str, Any]) -> None:
        self.history.append(record)
        self.history[:] = self.history[-MAX_HISTORY:]
        self._history_db.execute(
            "INSERT OR REPLACE INTO action_history(action_id, created_at, record_json) VALUES (?, ?, ?)",
            (record["action_id"], float(record["created_at"]), json.dumps(record, allow_nan=False)),
        )
        self._history_db.execute(
            "DELETE FROM action_history WHERE action_id NOT IN "
            "(SELECT action_id FROM action_history ORDER BY created_at DESC LIMIT ?)", (MAX_HISTORY,)
        )
        self._history_db.commit()

    def _persist_history_record(self, record: Dict[str, Any]) -> None:
        self._history_db.execute(
            "UPDATE action_history SET record_json=? WHERE action_id=?",
            (json.dumps(record, allow_nan=False), record["action_id"]),
        )
        self._history_db.commit()

    def record_verification_sample(self, metrics: Dict[str, Any]) -> int:
        """Attach the first fresh telemetry sample after the verification delay."""
        with self._lock:
            now = self.clock()
            clean = self._sanitize_metrics(metrics)
            completed = 0
            for record in self.history:
                if record.get("verification_status") != "pending" or now < float(record.get("verification_due_at", float("inf"))):
                    continue
                baseline = record.get("baseline_metrics") or {}
                changes = {}
                for key in ("cpu_pct", "ram_used_pct", "cpu_temp_c", "gpu_usage_pct"):
                    before = baseline.get(key)
                    after = clean.get(key)
                    if isinstance(before, (int, float)) and isinstance(after, (int, float)):
                        changes[key] = round(float(after) - float(before), 2)
                record["after_metrics"] = clean or None
                record["metric_changes"] = changes or None
                record["verification_status"] = "complete" if clean and baseline else "unavailable"
                record["verification_note"] = (
                    "Observed before/after telemetry only; concurrent workload changes mean this is not proof "
                    "that the action caused the differences."
                    if record["verification_status"] == "complete"
                    else "A comparable before/after telemetry snapshot was not available."
                )
                record.pop("verification_due_at", None)
                self._persist_history_record(record)
                completed += 1
            return completed

    @staticmethod
    def _public_record(record: Dict[str, Any]) -> Dict[str, Any]:
        return {key: record.get(key) for key in (
            "action_id", "action", "pid", "process_name", "created_at",
            "status", "message", "restorable", "restored_at",
            "verification_status", "verification_note", "baseline_metrics",
            "after_metrics", "metric_changes",
        )}

    def list_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._list_history_unlocked()

    def _list_history_unlocked(self) -> List[Dict[str, Any]]:
        return [self._public_record(item) for item in reversed(self.history)]

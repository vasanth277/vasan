"""Approved tool registry, permission checks, execution, and result verification."""

from __future__ import annotations

import platform
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List

import psutil

from brain.config import BrainConfig
from brain.memory import MemoryStore
from desktop import automation
from shared.commands import ActionRiskLevel, ExecuteResponse
from shared.security import classify_tool_risk, is_path_approved, write_audit_log


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters_hint: str
    handler: Callable[[Dict[str, Any]], tuple[bool, Dict[str, Any], bool, str]]


class ToolExecutor:
    """Executes approved tools with confirmation gates, path sandboxing, and verification."""

    def __init__(self, config: BrainConfig, memory: MemoryStore) -> None:
        self.config = config
        self.memory = memory
        self._tools: Dict[str, ToolSpec] = {}
        self._register_builtin_tools()

    def _register_builtin_tools(self) -> None:
        specs = [
            ToolSpec(
                name="get_current_time",
                description="Get current local date and time.",
                parameters_hint="{}",
                handler=self._tool_get_current_time,
            ),
            ToolSpec(
                name="get_system_status",
                description="Get CPU, RAM, and disk usage of the Windows host.",
                parameters_hint="{}",
                handler=self._tool_get_system_status,
            ),
            ToolSpec(
                name="add_task",
                description="Create a task or reminder in NOVA memory.",
                parameters_hint='{"title": "string", "due_at": "optional ISO or text"}',
                handler=self._tool_add_task,
            ),
            ToolSpec(
                name="list_tasks",
                description="List stored tasks and reminders.",
                parameters_hint='{"status": "optional pending|completed"}',
                handler=self._tool_list_tasks,
            ),
            ToolSpec(
                name="complete_task",
                description="Mark a stored task as completed by task_id.",
                parameters_hint='{"task_id": 1}',
                handler=self._tool_complete_task,
            ),
            ToolSpec(
                name="remember_fact",
                description="Save a persistent user preference or fact across sessions.",
                parameters_hint='{"key": "string", "value": "string"}',
                handler=self._tool_remember_fact,
            ),
            ToolSpec(
                name="recall_facts",
                description="Recall all saved user preferences and persistent facts.",
                parameters_hint="{}",
                handler=self._tool_recall_facts,
            ),
            ToolSpec(
                name="search_memory",
                description="Search past conversation messages by keyword.",
                parameters_hint='{"query": "keyword"}',
                handler=self._tool_search_memory,
            ),
            ToolSpec(
                name="list_approved_files",
                description="List files inside an approved directory.",
                parameters_hint='{"directory": "path inside approved folders"}',
                handler=self._tool_list_approved_files,
            ),
            ToolSpec(
                name="open_application",
                description="Open an allowlisted Windows application (notepad, calculator, edge, chrome, vscode, explorer, settings, terminal).",
                parameters_hint='{"app_name": "notepad|calculator|edge|chrome|vscode|explorer|settings|terminal", "dry_run": false}',
                handler=self._tool_open_application,
            ),
            ToolSpec(
                name="open_website",
                description="Open a website URL or common site name (google, youtube, gmail, github, wikipedia) in the browser.",
                parameters_hint='{"target": "https://... or site name", "dry_run": false}',
                handler=self._tool_open_website,
            ),
            ToolSpec(
                name="search_files",
                description="Search files by filename inside approved Windows folders.",
                parameters_hint='{"query": "filename keyword", "directory": "optional approved folder"}',
                handler=self._tool_search_files,
            ),
            ToolSpec(
                name="read_document",
                description="Read text or PDF content from a document inside approved folders.",
                parameters_hint='{"path": "approved file path"}',
                handler=self._tool_read_document,
            ),
            ToolSpec(
                name="create_folder",
                description="Create a new folder inside approved Windows directories.",
                parameters_hint='{"path": "folder path inside approved folders"}',
                handler=self._tool_create_folder,
            ),
            ToolSpec(
                name="organize_files",
                description="Organize top-level files in an approved folder into Documents, Images, Audio, Video, Archives, Code.",
                parameters_hint='{"directory": "approved folder path", "dry_run": false}',
                handler=self._tool_organize_files,
            ),
            ToolSpec(
                name="copy_or_move_file",
                description="Copy or move a file between approved folders without overwriting existing files.",
                parameters_hint='{"source": "approved file path", "destination": "approved path", "move": false}',
                handler=self._tool_copy_or_move_file,
            ),
            ToolSpec(
                name="search_internet",
                description="Search the internet using DuckDuckGo for up-to-date information.",
                parameters_hint='{"query": "search query"}',
                handler=self._tool_search_internet,
            ),
            ToolSpec(
                name="get_battery_status",
                description="Get laptop battery percentage and charging status.",
                parameters_hint="{}",
                handler=self._tool_get_battery_status,
            ),
            ToolSpec(
                name="get_clipboard",
                description="Read current text from the Windows clipboard.",
                parameters_hint="{}",
                handler=self._tool_get_clipboard,
            ),
            ToolSpec(
                name="set_clipboard",
                description="Copy text to the Windows clipboard.",
                parameters_hint='{"text": "content to copy"}',
                handler=self._tool_set_clipboard,
            ),
            ToolSpec(
                name="take_screenshot",
                description="Capture a Windows desktop screenshot into NOVA screenshots folder.",
                parameters_hint="{}",
                handler=self._tool_take_screenshot,
            ),
            ToolSpec(
                name="list_running_apps",
                description="List top currently running apps and processes on the laptop.",
                parameters_hint="{}",
                handler=self._tool_list_running_apps,
            ),
            ToolSpec(
                name="control_volume",
                description="Adjust Windows master audio volume (up, down, mute, unmute).",
                parameters_hint='{"action": "up|down|mute|unmute", "steps": 3}',
                handler=self._tool_control_volume,
            ),
            ToolSpec(
                name="lock_screen",
                description="Lock the Windows laptop screen (requires explicit confirmation).",
                parameters_hint="{}",
                handler=self._tool_lock_screen,
            ),
            ToolSpec(
                name="delete_file",
                description="Delete a file inside an approved directory (ALWAYS requires explicit confirmation).",
                parameters_hint='{"path": "file path inside approved folders"}',
                handler=self._tool_delete_file,
            ),
            ToolSpec(
                name="install_software",
                description="Install a Windows package via winget (ALWAYS requires explicit confirmation).",
                parameters_hint='{"package_id": "winget package ID"}',
                handler=self._tool_install_software,
            ),
            ToolSpec(
                name="send_message",
                description="Send an external message (ALWAYS requires explicit confirmation).",
                parameters_hint='{"recipient": "name or contact", "body": "message text"}',
                handler=self._tool_send_message,
            ),
        ]
        for spec in specs:
            self._tools[spec.name] = spec

    def list_tool_descriptions(self) -> List[Dict[str, str]]:
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters_hint,
                "risk": classify_tool_risk(spec.name).value,
            }
            for spec in self._tools.values()
        ]

    def has_tool(self, tool_name: str) -> bool:
        return tool_name in self._tools

    def execute(
        self,
        *,
        tool_name: str,
        arguments: Dict[str, Any],
        session_id: str,
        confirmed: bool = False,
        pending_action_id: str | None = None,
    ) -> ExecuteResponse:
        if tool_name not in self._tools:
            msg = f"Tool '{tool_name}' is not registered or not approved."
            self.memory.log_action(
                session_id=session_id,
                tool_name=tool_name,
                status="failed",
                verified=False,
                details=msg,
            )
            return ExecuteResponse(
                status="failed",
                tool_name=tool_name,
                result={},
                verified=False,
                message=msg,
            )

        risk = classify_tool_risk(tool_name)
        if risk == ActionRiskLevel.CONFIRM_REQUIRED and not confirmed:
            action_id = pending_action_id or self.memory.create_pending_action(
                session_id=session_id,
                tool_name=tool_name,
                arguments=arguments,
                reason="Sensitive operation requires explicit user approval.",
            )
            msg = f"Confirmation required before executing sensitive tool '{tool_name}'."
            write_audit_log(
                self.config.audit_log_path,
                event="confirmation_requested",
                session_id=session_id,
                tool_name=tool_name,
                status_value="confirmation_required",
                verified=False,
                details={"pending_action_id": action_id, "arguments": arguments},
            )
            return ExecuteResponse(
                status="confirmation_required",
                tool_name=tool_name,
                result={"arguments": arguments},
                verified=False,
                requires_confirmation=True,
                pending_action_id=action_id,
                message=msg,
            )

        spec = self._tools[tool_name]
        try:
            success, result, verified, message = spec.handler(arguments)
        except Exception as exc:  # noqa: BLE001
            success, result, verified, message = False, {"error": str(exc)}, False, f"Tool execution error: {exc}"

        status_str = "success" if success else "failed"
        self.memory.log_action(
            session_id=session_id,
            tool_name=tool_name,
            status=status_str,
            verified=verified,
            details=message,
        )
        write_audit_log(
            self.config.audit_log_path,
            event="tool_executed",
            session_id=session_id,
            tool_name=tool_name,
            status_value=status_str,
            verified=verified,
            details={"message": message, "result": result},
        )
        return ExecuteResponse(
            status=status_str,
            tool_name=tool_name,
            result=result,
            verified=verified,
            requires_confirmation=False,
            pending_action_id=pending_action_id,
            message=message,
        )

    def _tool_get_current_time(self, _args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        now = datetime.now()
        payload = {
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "day": now.strftime("%A"),
            "iso": now.isoformat(),
        }
        return True, payload, True, f"Current local time is {payload['day']}, {payload['date']} {payload['time']}."

    def _tool_get_system_status(self, _args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        vm = psutil.virtual_memory()
        cpu_pct = psutil.cpu_percent(interval=0.1)
        disks = {}
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in part.opts.lower() or not part.fstype:
                continue
            try:
                usage = psutil.disk_usage(part.mountpoint)
                disks[part.device] = {
                    "total_gb": round(usage.total / (1024**3), 2),
                    "free_gb": round(usage.free / (1024**3), 2),
                    "percent_used": usage.percent,
                }
            except OSError:
                continue
        payload = {
            "os": f"{platform.system()} {platform.release()}",
            "cpu_percent": cpu_pct,
            "ram_total_gb": round(vm.total / (1024**3), 2),
            "ram_available_gb": round(vm.available / (1024**3), 2),
            "ram_percent_used": vm.percent,
            "disks": disks,
        }
        msg = (
            f"CPU usage is {cpu_pct}%. "
            f"Memory used is {vm.percent}% ({payload['ram_available_gb']} GB available of {payload['ram_total_gb']} GB)."
        )
        return True, payload, True, msg

    def _tool_add_task(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        title = str(args.get("title", "")).strip()
        if not title:
            return False, {}, False, "Cannot add task: 'title' is required."
        due_at = args.get("due_at")
        task = self.memory.add_task(title=title, due_at=str(due_at) if due_at else None)
        stored = [t for t in self.memory.list_tasks(limit=20) if t["id"] == task["id"]]
        verified = len(stored) == 1
        return True, {"task": task}, verified, f"Added task #{task['id']}: {title}."

    def _tool_list_tasks(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        status = args.get("status")
        tasks = self.memory.list_tasks(status=str(status) if status else None)
        return True, {"tasks": tasks, "count": len(tasks)}, True, f"Found {len(tasks)} task(s)."

    def _tool_complete_task(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        raw_id = args.get("task_id")
        try:
            task_id = int(raw_id)
        except (TypeError, ValueError):
            return False, {}, False, "Valid integer 'task_id' is required."
        ok = self.memory.complete_task(task_id)
        if not ok:
            return False, {"task_id": task_id}, True, f"Task #{task_id} was not found."
        return True, {"task_id": task_id, "status": "completed"}, True, f"Marked task #{task_id} as completed."

    def _tool_remember_fact(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        key = str(args.get("key", "")).strip()
        value = str(args.get("value", "")).strip()
        if not key or not value:
            return False, {}, False, "Both 'key' and 'value' are required to save a fact."
        self.memory.set_preference(key, value)
        verified = self.memory.get_preference(key) == value
        return verified, {"key": key, "value": value}, verified, f"Remembered {key}: {value}."

    def _tool_recall_facts(self, _args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        prefs = self.memory.list_preferences()
        if not prefs:
            return True, {"facts": {}}, True, "No persistent user facts are stored yet."
        summary = ", ".join(f"{k}={v}" for k, v in prefs.items())
        return True, {"facts": prefs}, True, f"Stored facts: {summary}."

    def _tool_search_memory(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        query = str(args.get("query", "")).strip()
        if not query:
            return False, {}, False, "Search 'query' is required."
        matches = self.memory.search_messages(query=query, limit=10)
        return True, {"query": query, "matches": matches, "count": len(matches)}, True, f"Found {len(matches)} memory match(es) for '{query}'."

    def _tool_list_approved_files(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        raw_dir = args.get("directory")
        if not raw_dir:
            target = self.config.approved_directories[0] if self.config.approved_directories else Path.home()
        else:
            target = Path(str(raw_dir))

        if not is_path_approved(target, self.config.approved_directories):
            return (
                False,
                {"approved_directories": [str(p) for p in self.config.approved_directories]},
                True,
                f"Access denied: '{target}' is outside approved directories.",
            )

        resolved = target.expanduser().resolve()
        if not resolved.exists() or not resolved.is_dir():
            return False, {"directory": str(resolved)}, True, f"Directory does not exist: {resolved}"

        entries = sorted(p.name for p in resolved.iterdir())[:50]
        return (
            True,
            {"directory": str(resolved), "entries": entries, "count": len(entries)},
            True,
            f"Listed {len(entries)} item(s) in {resolved}.",
        )

    def _tool_delete_file(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        raw_path = str(args.get("path", "")).strip()
        if not raw_path:
            return False, {}, False, "File 'path' is required."
        target = Path(raw_path)
        if not is_path_approved(target, self.config.approved_directories):
            return False, {"path": raw_path}, True, f"Access denied: '{raw_path}' is outside approved directories."

        resolved = target.expanduser().resolve()
        if not resolved.exists() or not resolved.is_file():
            return False, {"path": str(resolved)}, True, f"File does not exist: {resolved}"

        resolved.unlink()
        verified_deleted = not resolved.exists()
        if not verified_deleted:
            return False, {"path": str(resolved)}, False, f"Attempted deletion, but '{resolved}' still exists."
        return True, {"deleted_path": str(resolved)}, True, f"Deleted file '{resolved}' and verified removal."

    def _tool_open_application(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.open_application(
            str(args.get("app_name", "")),
            dry_run=bool(args.get("dry_run", False)),
        )

    def _tool_open_website(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.open_website(
            str(args.get("target", args.get("url", ""))),
            dry_run=bool(args.get("dry_run", False)),
        )

    def _tool_search_files(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        directory = args.get("directory")
        return automation.search_files(
            str(args.get("query", "")),
            self.config.approved_directories,
            directory=str(directory) if directory else None,
        )

    def _tool_read_document(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.read_document(str(args.get("path", "")), self.config.approved_directories)

    def _tool_create_folder(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.create_folder(str(args.get("path", "")), self.config.approved_directories)

    def _tool_organize_files(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.organize_files(
            str(args.get("directory", "")),
            self.config.approved_directories,
            dry_run=bool(args.get("dry_run", False)),
        )

    def _tool_copy_or_move_file(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.copy_or_move_file(
            str(args.get("source", "")),
            str(args.get("destination", "")),
            self.config.approved_directories,
            move=bool(args.get("move", False)),
        )

    def _tool_search_internet(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.search_internet(str(args.get("query", "")))

    def _tool_get_battery_status(self, _args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.get_battery_status()

    def _tool_get_clipboard(self, _args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.get_clipboard_text()

    def _tool_set_clipboard(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.set_clipboard_text(str(args.get("text", "")))

    def _tool_take_screenshot(self, _args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.take_screenshot(self.config.data_dir / "screenshots")

    def _tool_list_running_apps(self, _args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.list_running_apps()

    def _tool_control_volume(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.control_volume(str(args.get("action", "up")), steps=int(args.get("steps", 3)))

    def _tool_lock_screen(self, _args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        return automation.lock_screen()

    def _tool_install_software(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        pkg = str(args.get("package_id", "")).strip()
        if not pkg:
            return False, {}, False, "Valid 'package_id' is required."
        import subprocess

        if bool(args.get("dry_run", False)):
            return True, {"package_id": pkg, "dry_run": True}, True, f"Validated winget install request for '{pkg}'."

        proc = subprocess.run(  # noqa: S603
            [
                "winget",
                "install",
                "--id",
                pkg,
                "--exact",
                "--accept-package-agreements",
                "--accept-source-agreements",
                "--silent",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()[:300]
            return False, {"package_id": pkg, "returncode": proc.returncode}, True, f"Install failed for '{pkg}': {err}"
        return True, {"package_id": pkg, "installed": True}, True, f"Installed '{pkg}' via winget."

    def _tool_send_message(self, args: Dict[str, Any]) -> tuple[bool, Dict[str, Any], bool, str]:
        recipient = str(args.get("recipient", "")).strip()
        body = str(args.get("body", "")).strip()
        if not recipient or not body:
            return False, {}, False, "Both 'recipient' and 'body' are required."
        return (
            False,
            {"recipient": recipient, "body": body},
            True,
            "No external messaging provider is configured yet; message was not sent.",
        )

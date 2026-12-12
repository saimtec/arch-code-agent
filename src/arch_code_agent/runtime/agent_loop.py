from __future__ import annotations

import json
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from arch_code_agent.api.client import LLMClient
from arch_code_agent.api.cost_tracker import BudgetExceededError, CostTracker
from arch_code_agent.config import MAX_TURNS
from arch_code_agent.preprocessor.spec_builder import build_architecture_spec, save_spec_json
from arch_code_agent.runtime.permissions import WorkspaceGuard
from arch_code_agent.runtime.prompts import SYSTEM_PROMPT, build_initial_user_message
from arch_code_agent.tools.registry import ToolRegistry


@dataclass
class AgentEvent:

    kind: str
    message: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentRunResult:

    success: bool
    output_dir: Path
    entrypoint: str = "main.py"
    files_created: list[str] = field(default_factory=list)
    cost_summary: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    error: str = ""


class CodeAgent:

    def __init__(
        self,
        client: LLMClient,
        cost_tracker: CostTracker,
        max_turns: int = MAX_TURNS,
        event_callback: Callable[[AgentEvent], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> None:
        self.client = client
        self.cost_tracker = cost_tracker
        self.max_turns = max_turns
        self.event_callback = event_callback
        self.stop_event = stop_event

    def _emit(self, kind: str, message: str, **data: Any) -> None:
        if self.event_callback is not None:
            self.event_callback(AgentEvent(kind=kind, message=message, data=data))

    def _is_stopped(self) -> bool:
        return self.stop_event is not None and self.stop_event.is_set()

    @staticmethod
    def _has_tkinter_ui(out_root: Path, entrypoint: str) -> bool:
        if (out_root / "ui" / "app.py").is_file():
            return True
        ep = out_root / entrypoint
        if ep.is_file():
            return "tkinter" in ep.read_text(encoding="utf-8", errors="ignore")
        return False

    @staticmethod
    def _write_game_launcher(out_root: Path, entrypoint: str) -> str:
        launcher_name = "Launch_Space_Fractions.bat"
        launcher_path = out_root / launcher_name
        if getattr(sys, "frozen", False):
            exe_path = str(Path(sys.executable).resolve())
            lines = [
                "@echo off",
                'cd /d "%~dp0"',
                "where python >nul 2>&1",
                "if %errorlevel%==0 (",
                f'    python "{entrypoint}"',
                "    exit /b %errorlevel%",
                ")",
                f'if exist "{exe_path}" (',
                f'    "{exe_path}" --run-script "%~dp0." "{entrypoint}"',
                "    exit /b %errorlevel%",
                ")",
                "echo Python is not installed and ArchCodeAgent.exe was not found at:",
                f"echo   {exe_path}",
                "pause",
            ]
        else:
            py_exe = str(Path(sys.executable).resolve())
            lines = [
                "@echo off",
                'cd /d "%~dp0"',
                "where python >nul 2>&1",
                "if %errorlevel%==0 (",
                f'    python "{entrypoint}"',
                "    exit /b %errorlevel%",
                ")",
                f'"{py_exe}" "{entrypoint}"',
            ]
        launcher_path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
        return launcher_name

    def _finalize_success(
        self,
        out_root: Path,
        registry: ToolRegistry,
        entrypoint: str,
        summary: str,
    ) -> AgentRunResult:
        launcher = self._write_game_launcher(out_root, entrypoint)
        if launcher not in registry.file_tools.touched_files:
            registry.file_tools.touched_files.append(launcher)
        self._emit("file", f"Created {launcher}", path=launcher)
        self._emit("done", summary)
        return AgentRunResult(
            success=True,
            output_dir=out_root,
            entrypoint=entrypoint,
            files_created=list(registry.file_tools.touched_files),
            cost_summary=self.cost_tracker.summary_dict(),
            summary=summary,
        )

    def _run_verification_gate(
        self, out_root: Path, registry: ToolRegistry, entrypoint: str
    ) -> tuple[bool, list[str]]:
        failures: list[str] = []

        syntax_check = registry.exec_tools.verify_syntax(".")
        self._emit("info", f"Syntax verification: {syntax_check}")
        if not syntax_check.startswith("OK:"):
            failures.append(syntax_check)

        if (out_root / "tests").is_dir():
            test_check = registry.exec_tools.run_tests("tests")
            self._emit("info", f"Test verification: {test_check.splitlines()[0]}")
            if "Test Result: PASS" not in test_check:
                failures.append(test_check)

        if self._has_tkinter_ui(out_root, entrypoint):
            ui_check = registry.exec_tools.verify_ui(entrypoint)
            self._emit("info", f"UI verification: {ui_check.splitlines()[0]}")
            if "UI Verify: PASS" not in ui_check and "UI Verify: SKIP" not in ui_check:
                failures.append(ui_check)

        return (len(failures) == 0), failures

    def run(self, doc_path: Path, view_path: Path, output_dir: Path) -> AgentRunResult:
        out_root = Path(output_dir).resolve()
        out_root.mkdir(parents=True, exist_ok=True)

        self._emit("info", f"Preprocessing {doc_path.name} and {view_path.name}...")
        spec = build_architecture_spec(doc_path, view_path)
        spec_path = save_spec_json(spec, out_root / "docs" / "preprocessed_spec.json")
        self._emit("file", "Created docs/preprocessed_spec.json", path="docs/preprocessed_spec.json")
        self._emit(
            "info",
            f"Parsed {spec.get('diagram_count', 0)} PlantUML diagrams across {len(spec.get('views', {}))} views.",
        )

        guard = WorkspaceGuard(out_root)
        registry = ToolRegistry(guard)
        spec_json = json.dumps(spec, separators=(",", ":"), ensure_ascii=False)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_initial_user_message(spec_json)},
        ]
        tool_schemas = registry.tool_schemas()

        entrypoint = "main.py"
        nudged_without_tools = False

        try:
            for turn in range(1, self.max_turns + 1):
                if self._is_stopped():
                    return AgentRunResult(
                        success=False,
                        output_dir=out_root,
                        files_created=list(registry.file_tools.touched_files),
                        cost_summary=self.cost_tracker.summary_dict(),
                        error="Execution stopped by user.",
                    )

                self.cost_tracker.check_budget()
                self._emit("turn", f"--- Step {turn} ({self.client.model}) ---")

                response = self.client.create_completion(messages=messages, tools=tool_schemas)
                if self._is_stopped():
                    return AgentRunResult(
                        success=False,
                        output_dir=out_root,
                        files_created=list(registry.file_tools.touched_files),
                        cost_summary=self.cost_tracker.summary_dict(),
                        error="Execution stopped by user.",
                    )

                cost_summary = self.cost_tracker.record_usage(response.usage)
                self._emit("cost", self.cost_tracker.format_status(), **cost_summary)

                if response.content.strip():
                    preview = response.content.strip()
                    if len(preview) > 400:
                        preview = preview[:400] + "..."
                    self._emit("assistant", preview)

                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": response.content or "",
                }
                if response.reasoning_content is not None:
                    assistant_msg["reasoning_content"] = response.reasoning_content
                if response.tool_calls:
                    assistant_msg["tool_calls"] = response.tool_calls
                messages.append(assistant_msg)

                if response.tool_calls:
                    finished_summary: str | None = None
                    finish_msg_idx: int | None = None
                    for idx, tc in enumerate(response.tool_calls):
                        if self._is_stopped():
                            return AgentRunResult(
                                success=False,
                                output_dir=out_root,
                                files_created=list(registry.file_tools.touched_files),
                                cost_summary=self.cost_tracker.summary_dict(),
                                error="Execution stopped by user.",
                            )

                        fn = tc.get("function", {})
                        tool_name = fn.get("name", "")
                        raw_args = fn.get("arguments", "{}")

                        self._emit("tool_call", f"Calling {tool_name}...", tool=tool_name)
                        result_text, is_finish = registry.execute(tool_name, raw_args)

                        if tool_name in {"write_file", "edit_file"}:
                            try:
                                parsed_args = json.loads(raw_args)
                                rel = parsed_args.get("path", "")
                                if rel and not result_text.startswith(("Error", "PermissionError")):
                                    self._emit("file", f"{tool_name}: {rel}", path=rel)
                            except json.JSONDecodeError:
                                pass

                        short_res = result_text if len(result_text) <= 280 else result_text[:280] + "..."
                        self._emit("tool_result", f"[{tool_name}] {short_res}", tool=tool_name)

                        tool_msg_content = result_text
                        if (
                            not is_finish
                            and turn >= self.max_turns - 6
                            and idx == len(response.tool_calls) - 1
                        ):
                            tool_msg_content += (
                                f"\n[Notice: Turn {turn}/{self.max_turns} — finish verifying with "
                                "verify_syntax, run_tests, and verify_ui, then call finish_task.]"
                            )

                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": tool_msg_content,
                            }
                        )

                        if is_finish:
                            finish_msg_idx = len(messages) - 1
                            try:
                                finish_payload = json.loads(result_text)
                                finished_summary = finish_payload.get("summary", "Completed.")
                                entrypoint = finish_payload.get("entrypoint", "main.py")
                            except json.JSONDecodeError:
                                finished_summary = result_text

                    if finished_summary is not None:
                        all_ok, failures = self._run_verification_gate(out_root, registry, entrypoint)
                        if all_ok or turn >= self.max_turns:
                            if all_ok:
                                return self._finalize_success(
                                    out_root, registry, entrypoint, finished_summary
                                )
                            err_msg = "\n".join(failures)
                            self._emit("error", f"Verification failed at final turn:\n{err_msg}")
                            return AgentRunResult(
                                success=False,
                                output_dir=out_root,
                                entrypoint=entrypoint,
                                files_created=list(registry.file_tools.touched_files),
                                cost_summary=self.cost_tracker.summary_dict(),
                                error=err_msg,
                            )

                        rejection = (
                            "Cannot finish yet — automatic verification failed:\n"
                            + "\n".join(failures)
                            + "\nFix these errors and call finish_task again."
                        )
                        if finish_msg_idx is not None:
                            messages[finish_msg_idx]["content"] = rejection
                        self._emit("info", "finish_task deferred: verification found issues to fix.")
                    continue

                main_exists = (out_root / entrypoint).exists()
                if main_exists:
                    all_ok, _ = self._run_verification_gate(out_root, registry, entrypoint)
                    if all_ok:
                        summary = response.content.strip() or "Project generated and verified."
                        return self._finalize_success(out_root, registry, entrypoint, summary)

                if not nudged_without_tools:
                    nudged_without_tools = True
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Continue using tool calls (`write_file`, `verify_syntax`, `run_tests`, "
                                "`verify_ui`, and `finish_task`) to complete and verify the project."
                            ),
                        }
                    )
                else:
                    return AgentRunResult(
                        success=False,
                        output_dir=out_root,
                        files_created=list(registry.file_tools.touched_files),
                        cost_summary=self.cost_tracker.summary_dict(),
                        error="Model stopped calling tools before creating a verified project.",
                    )

            if (out_root / entrypoint).is_file():
                all_ok, _ = self._run_verification_gate(out_root, registry, entrypoint)
                if all_ok:
                    summary = (
                        f"Completed at turn limit ({self.max_turns}): syntax, tests, and UI "
                        "verification passed."
                    )
                    return self._finalize_success(out_root, registry, entrypoint, summary)

            return AgentRunResult(
                success=False,
                output_dir=out_root,
                files_created=list(registry.file_tools.touched_files),
                cost_summary=self.cost_tracker.summary_dict(),
                error=f"Reached maximum turns ({self.max_turns}) before finish_task.",
            )

        except BudgetExceededError as exc:
            self._emit("error", str(exc))
            return AgentRunResult(
                success=False,
                output_dir=out_root,
                files_created=list(registry.file_tools.touched_files),
                cost_summary=self.cost_tracker.summary_dict(),
                error=str(exc),
            )
        except Exception as exc:
            self._emit("error", f"Agent failed: {exc}")
            return AgentRunResult(
                success=False,
                output_dir=out_root,
                files_created=list(registry.file_tools.touched_files),
                cost_summary=self.cost_tracker.summary_dict(),
                error=str(exc),
            )

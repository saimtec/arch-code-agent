from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from arch_code_agent.api.client import LLMClient
from arch_code_agent.api.cost_tracker import CostTracker
from arch_code_agent.config import (
    APP_NAME,
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    MAX_BUDGET_USD,
    MAX_TURNS,
    SAFETY_STOP_USD,
    AgentConfig,
    load_user_settings,
    save_user_settings,
)
from arch_code_agent.gui.widgets import CostProgressBar, FileListPanel, LogConsole
from arch_code_agent.runtime.agent_loop import AgentEvent, AgentRunResult, CodeAgent


class ArchCodeAgentApp(ctk.CTk):

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(APP_NAME)
        self.geometry("1080x760")
        self.minsize(900, 640)

        self._settings = load_user_settings()
        self._event_queue: queue.Queue[tuple[str, int | None, object]] = queue.Queue()
        self._run_id: int = 0
        self._active_stop_event: threading.Event | None = None
        self._active_client: LLMClient | None = None
        self._active_output_dir: Path | None = None
        self._is_running: bool = False
        self._last_result: AgentRunResult | None = None
        self._show_key = False

        self._build_ui()
        self._prefill_defaults()
        self.output_dir_var.trace_add("write", lambda *_: self._sync_output_actions())
        self._sync_output_actions()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._poll_events)

    def _build_ui(self) -> None:
        cfg_card = ctk.CTkFrame(self, corner_radius=10)
        cfg_card.pack(fill="x", padx=14, pady=(12, 8))

        title_row = ctk.CTkFrame(cfg_card, fg_color="transparent")
        title_row.pack(fill="x", padx=12, pady=(10, 6))
        ctk.CTkLabel(
            title_row,
            text="ArchCodeAgent",
            font=ctk.CTkFont(size=17, weight="bold"),
        ).pack(side="left")
        ctk.CTkLabel(
            title_row,
            text=f"Architecture-to-Code Desktop Agent  |  {DEFAULT_MODEL} (api.deepseek.com)",
            font=ctk.CTkFont(size=12),
            text_color="#94A3B8",
        ).pack(side="left", padx=(10, 0), pady=(2, 0))

        paths_grid = ctk.CTkFrame(cfg_card, fg_color="transparent")
        paths_grid.pack(fill="x", padx=12, pady=(4, 10))
        paths_grid.columnconfigure(1, weight=1)

        ctk.CTkLabel(paths_grid, text="DeepSeek API Key:", width=155, anchor="w").grid(
            row=0, column=0, padx=(0, 6), pady=3, sticky="w"
        )
        key_frame = ctk.CTkFrame(paths_grid, fg_color="transparent")
        key_frame.grid(row=0, column=1, columnspan=2, pady=3, sticky="ew")
        key_frame.columnconfigure(0, weight=1)
        self.api_key_var = ctk.StringVar(value=os.environ.get("DEEPSEEK_API_KEY", ""))
        self.api_key_entry = ctk.CTkEntry(
            key_frame,
            textvariable=self.api_key_var,
            show="*",
            placeholder_text="Enter DeepSeek API Key (sk-...)",
        )
        self.api_key_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")
        self.toggle_key_btn = ctk.CTkButton(
            key_frame, text="Show", width=90, command=self._toggle_api_key
        )
        self.toggle_key_btn.grid(row=0, column=1)

        self.doc_path_var = ctk.StringVar(value=self._settings.last_doc_path)
        self.view_path_var = ctk.StringVar(value=self._settings.last_view_path)
        self.output_dir_var = ctk.StringVar(value=self._settings.last_output_dir)

        self._add_path_row(
            paths_grid, 1, "Architecture Doc (.md):", self.doc_path_var, self._browse_doc
        )
        self._add_path_row(
            paths_grid, 2, "Architecture View (.md):", self.view_path_var, self._browse_view
        )
        self._add_path_row(
            paths_grid, 3, "Output Directory:", self.output_dir_var, self._browse_output
        )

        ctrl_row = ctk.CTkFrame(self, fg_color="transparent")
        ctrl_row.pack(fill="x", padx=14, pady=(0, 8))

        self.run_btn = ctk.CTkButton(
            ctrl_row,
            text="Run Code Agent",
            width=160,
            height=38,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            command=self._start_agent,
        )
        self.run_btn.pack(side="left", padx=(0, 8))

        self.stop_btn = ctk.CTkButton(
            ctrl_row,
            text="Stop",
            width=90,
            height=38,
            fg_color="#991B1B",
            hover_color="#7F1D1D",
            state="disabled",
            command=self._stop_agent,
        )
        self.stop_btn.pack(side="left", padx=(0, 12))

        self.cost_bar = CostProgressBar(ctrl_row, budget_limit_usd=MAX_BUDGET_USD)
        self.cost_bar.pack(side="left", fill="x", expand=True)

        split = ctk.CTkFrame(self, fg_color="transparent")
        split.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        split.columnconfigure(0, weight=3)
        split.columnconfigure(1, weight=1)
        split.rowconfigure(0, weight=1)

        self.log_console = LogConsole(split)
        self.log_console.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self.file_panel = FileListPanel(split, on_select_file=self._preview_file)
        self.file_panel.grid(row=0, column=1, sticky="nsew")

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=14, pady=(0, 12))

        self.status_label = ctk.CTkLabel(
            footer, text="Ready.", anchor="w", font=ctk.CTkFont(size=12)
        )
        self.status_label.pack(side="left", fill="x", expand=True)

        self.open_dir_btn = ctk.CTkButton(
            footer,
            text="Open Output Folder",
            width=150,
            state="disabled",
            command=self._open_output_folder,
        )
        self.open_dir_btn.pack(side="right", padx=(6, 0))

        self.run_tests_btn = ctk.CTkButton(
            footer,
            text="Run Generated Tests",
            width=160,
            state="disabled",
            command=self._run_generated_tests,
        )
        self.run_tests_btn.pack(side="right", padx=(6, 0))

        self.launch_game_btn = ctk.CTkButton(
            footer,
            text="Launch Generated Game",
            width=180,
            fg_color="#059669",
            hover_color="#047857",
            state="disabled",
            command=self._launch_generated_game,
        )
        self.launch_game_btn.pack(side="right")

    @staticmethod
    def _add_path_row(
        parent: ctk.CTkFrame,
        row: int,
        label_text: str,
        var: ctk.StringVar,
        command,
    ) -> None:
        ctk.CTkLabel(parent, text=label_text, width=155, anchor="w").grid(
            row=row, column=0, padx=(0, 6), pady=3, sticky="w"
        )
        entry = ctk.CTkEntry(parent, textvariable=var)
        entry.grid(row=row, column=1, padx=(0, 6), pady=3, sticky="ew")
        ctk.CTkButton(parent, text="Browse...", width=90, command=command).grid(
            row=row, column=2, pady=3
        )

    def _prefill_defaults(self) -> None:
        cwd = Path.cwd()
        for candidate in (cwd / "Architecture_Documentation.md", cwd / "Task1" / "Architecture_Documentation.md"):
            if not self.doc_path_var.get() and candidate.is_file():
                self.doc_path_var.set(str(candidate))
                break
        for candidate in (cwd / "Architecture_View.md", cwd / "Task1" / "Architecture_View.md"):
            if not self.view_path_var.get() and candidate.is_file():
                self.view_path_var.set(str(candidate))
                break
        if not self.output_dir_var.get():
            self.output_dir_var.set(str(cwd / "output" / "space_fractions"))

    def _toggle_api_key(self) -> None:
        self._show_key = not self._show_key
        self.api_key_entry.configure(show="" if self._show_key else "*")
        self.toggle_key_btn.configure(text="Hide" if self._show_key else "Show")

    def _browse_doc(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Architecture_Documentation.md",
            filetypes=[("Markdown files", "*.md"), ("All files", "*.*")],
        )
        if path:
            self.doc_path_var.set(path)

    def _browse_view(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Architecture_View.md",
            filetypes=[("Markdown files", "*.md"), ("All files", "*.*")],
        )
        if path:
            self.view_path_var.set(path)

    def _browse_output(self) -> None:
        path = filedialog.askdirectory(title="Select Output Project Directory")
        if path:
            self.output_dir_var.set(path)
            self._last_result = None
            self._sync_output_actions()

    def _resolve_output_dir(self) -> Path | None:
        if self._last_result is not None:
            return self._last_result.output_dir
        raw = self.output_dir_var.get().strip()
        return Path(raw) if raw else None

    def _resolve_entrypoint(self) -> str:
        return self._last_result.entrypoint if self._last_result is not None else "main.py"

    def _sync_output_actions(self) -> None:
        if self._is_running:
            return
        out_dir = self._resolve_output_dir()
        entrypoint = self._resolve_entrypoint()
        dir_exists = out_dir is not None and out_dir.is_dir()
        self.open_dir_btn.configure(state="normal" if dir_exists else "disabled")
        self.run_tests_btn.configure(
            state="normal" if (dir_exists and (out_dir / "tests").is_dir()) else "disabled"
        )
        self.launch_game_btn.configure(
            state="normal" if (dir_exists and (out_dir / entrypoint).is_file()) else "disabled"
        )
        if dir_exists and self._last_result is None and out_dir is not None:
            self.file_panel.clear()
            self.file_panel.refresh_from_dir(out_dir)

    def _set_running_state(self, running: bool) -> None:
        self.run_btn.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(state="normal" if running else "disabled")
        if running:
            self.open_dir_btn.configure(state="disabled")
            self.run_tests_btn.configure(state="disabled")
            self.launch_game_btn.configure(state="disabled")

    def _start_agent(self) -> None:
        if self._is_running:
            return

        api_key = self.api_key_var.get().strip()
        base_url = DEFAULT_BASE_URL
        model = DEFAULT_MODEL
        doc_path = Path(self.doc_path_var.get().strip())
        view_path = Path(self.view_path_var.get().strip())
        output_dir = Path(self.output_dir_var.get().strip())

        if not api_key:
            messagebox.showerror("Missing API Key", "Please enter your DeepSeek API Key.")
            return
        if not doc_path.is_file():
            messagebox.showerror("Invalid File", f"Architecture Documentation not found:\n{doc_path}")
            return
        if not view_path.is_file():
            messagebox.showerror("Invalid File", f"Architecture View not found:\n{view_path}")
            return
        if not str(output_dir).strip():
            messagebox.showerror("Invalid Output Directory", "Please select an output directory.")
            return

        save_user_settings(
            AgentConfig(
                base_url=base_url,
                model=model,
                last_doc_path=str(doc_path),
                last_view_path=str(view_path),
                last_output_dir=str(output_dir),
            )
        )

        self.log_console.clear()
        self.file_panel.clear()
        self.cost_bar.reset()
        self._last_result = None

        self._run_id += 1
        run_id = self._run_id
        run_stop_event = threading.Event()
        self._active_stop_event = run_stop_event
        self._active_client = None
        self._active_output_dir = output_dir
        self._is_running = True

        self._set_running_state(True)
        self.status_label.configure(text=f"Running Code Agent with {model}...")

        def worker() -> None:
            try:
                client = LLMClient(
                    api_key=api_key,
                    base_url=base_url,
                    model=model,
                    stop_event=run_stop_event,
                )
                self._active_client = client
                tracker = CostTracker(
                    model=model,
                    budget_limit_usd=MAX_BUDGET_USD,
                    safety_stop_usd=SAFETY_STOP_USD,
                )
                agent = CodeAgent(
                    client=client,
                    cost_tracker=tracker,
                    max_turns=MAX_TURNS,
                    event_callback=lambda ev: self._event_queue.put(("event", run_id, ev)),
                    stop_event=run_stop_event,
                )
                result = agent.run(doc_path=doc_path, view_path=view_path, output_dir=output_dir)
                self._event_queue.put(("finished", run_id, result))
            except Exception as exc:
                self._event_queue.put(
                    (
                        "finished",
                        run_id,
                        AgentRunResult(
                            success=False,
                            output_dir=output_dir,
                            error=str(exc),
                        ),
                    )
                )

        threading.Thread(target=worker, daemon=True).start()

    def _stop_agent(self) -> None:
        if not self._is_running:
            return
        if self._active_stop_event is not None:
            self._active_stop_event.set()
        client_to_close = self._active_client
        self._active_client = None
        if client_to_close is not None:
            threading.Thread(target=client_to_close.close, daemon=True).start()

        self._run_id += 1
        self._is_running = False
        self._set_running_state(False)
        self.status_label.configure(text="Stopped by user — ready to run again.")
        self.log_console.append(
            "Stopped by user. You can adjust settings and click Run Code Agent again.",
            tag="error",
        )

        out_dir = self._active_output_dir
        if out_dir is not None and out_dir.exists():
            self._last_result = AgentRunResult(
                success=False,
                output_dir=out_dir,
                error="Stopped by user.",
            )
            self.file_panel.refresh_from_dir(out_dir)
            self.open_dir_btn.configure(state="normal")
            if (out_dir / "tests").is_dir():
                self.run_tests_btn.configure(state="normal")
            if (out_dir / "main.py").is_file():
                self.launch_game_btn.configure(state="normal")

    def _poll_events(self) -> None:
        while True:
            try:
                kind, rid, payload = self._event_queue.get_nowait()
            except queue.Empty:
                break

            if rid is not None and rid != self._run_id:
                continue

            if kind == "event" and isinstance(payload, AgentEvent):
                self._handle_agent_event(payload)
            elif kind == "finished" and isinstance(payload, AgentRunResult):
                self._handle_finished(payload)
            elif kind == "tests_done" and isinstance(payload, dict):
                self.run_tests_btn.configure(state="normal")
                self.log_console.append(
                    str(payload.get("output", "")),
                    tag=str(payload.get("tag", "info")),
                )

        self.after(80, self._poll_events)

    def _handle_agent_event(self, ev: AgentEvent) -> None:
        if ev.kind == "cost":
            self.cost_bar.update_cost(ev.data)
            return
        if ev.kind == "file":
            rel_path = ev.data.get("path", "")
            if rel_path:
                self.file_panel.add_file(rel_path)
        self.log_console.append(ev.message, tag=ev.kind)

    def _handle_finished(self, result: AgentRunResult) -> None:
        self._is_running = False
        self._active_client = None
        self._last_result = result
        self._set_running_state(False)
        self.file_panel.refresh_from_dir(result.output_dir)

        if result.cost_summary:
            self.cost_bar.update_cost(result.cost_summary)

        if result.output_dir.exists():
            self.open_dir_btn.configure(state="normal")
        if (result.output_dir / "tests").is_dir():
            self.run_tests_btn.configure(state="normal")
        if (result.output_dir / result.entrypoint).is_file():
            self.launch_game_btn.configure(state="normal")

        if result.success:
            self.status_label.configure(text=f"Completed! Output saved to {result.output_dir}")
            self.log_console.append(
                f"\n=== COMPLETED SUCCESSFULLY ===\nEntrypoint: {result.entrypoint}\n{result.summary}",
                tag="done",
            )
        else:
            self.status_label.configure(text=f"Stopped/Failed: {result.error}")
            self.log_console.append(f"\n=== FAILED / STOPPED ===\n{result.error}", tag="error")

    def _preview_file(self, rel_path: str) -> None:
        out_dir = (
            self._last_result.output_dir
            if self._last_result is not None
            else Path(self.output_dir_var.get().strip())
        )
        target = out_dir / rel_path
        if not target.is_file():
            return

        win = ctk.CTkToplevel(self)
        win.title(f"Preview — {rel_path}")
        win.geometry("760x540")
        box = ctk.CTkTextbox(win, font=ctk.CTkFont(family="Consolas", size=12), wrap="none")
        box.pack(fill="both", expand=True, padx=10, pady=10)
        box.insert("1.0", target.read_text(encoding="utf-8", errors="replace"))
        box.configure(state="disabled")

    def _open_output_folder(self) -> None:
        out_dir = self._resolve_output_dir()
        if out_dir is not None and out_dir.exists():
            os.startfile(str(out_dir))

    def _build_runner_cmd(self, flag: str, workdir: Path, target: str) -> tuple[list[str], dict[str, str]]:
        env = os.environ.copy()
        if getattr(sys, "frozen", False):
            return [sys.executable, flag, str(workdir), target], env
        src_dir = str(Path(__file__).resolve().parents[2])
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pp}" if existing_pp else src_dir
        return [sys.executable, "-m", "arch_code_agent.main", flag, str(workdir), target], env

    def _run_generated_tests(self) -> None:
        workdir = self._resolve_output_dir()
        if workdir is None or not (workdir / "tests").is_dir():
            return
        cmd, env = self._build_runner_cmd("--run-tests", workdir, "tests")
        self.run_tests_btn.configure(state="disabled")
        self.log_console.append("\nRunning generated unit tests...", tag="info")

        def _run() -> None:
            try:
                proc = subprocess.run(
                    cmd, cwd=str(workdir), env=env, capture_output=True, text=True, timeout=30
                )
                out = (proc.stdout + "\n" + proc.stderr).strip()
                tag = "done" if proc.returncode == 0 else "error"
            except subprocess.TimeoutExpired:
                out = "Test run timed out after 30s."
                tag = "error"
            except Exception as exc:
                out = f"Failed to run tests: {exc}"
                tag = "error"
            self._event_queue.put(("tests_done", None, {"output": out, "tag": tag}))

        threading.Thread(target=_run, daemon=True).start()

    def _launch_generated_game(self) -> None:
        workdir = self._resolve_output_dir()
        entrypoint = self._resolve_entrypoint()
        if workdir is None or not (workdir / entrypoint).is_file():
            return
        cmd, env = self._build_runner_cmd("--run-script", workdir, entrypoint)
        self.log_console.append(
            f"Launching generated desktop game: {entrypoint}", tag="done"
        )
        proc = subprocess.Popen(
            cmd,
            cwd=str(workdir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        def _watch_early_exit() -> None:
            try:
                _, err = proc.communicate(timeout=1.5)
            except subprocess.TimeoutExpired:
                return
            if proc.returncode and proc.returncode != 0:
                msg = (err or "").strip() or f"Game exited with code {proc.returncode}"
                self._event_queue.put(
                    ("event", None, AgentEvent(kind="error", message=f"Game launch error:\n{msg}"))
                )

        threading.Thread(target=_watch_early_exit, daemon=True).start()

    def _on_close(self) -> None:
        if self._is_running:
            self._stop_agent()
        self.destroy()


def main_gui() -> None:
    app = ArchCodeAgentApp()
    app.mainloop()

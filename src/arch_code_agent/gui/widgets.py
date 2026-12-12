from __future__ import annotations

from pathlib import Path
from typing import Callable

import customtkinter as ctk


class CostProgressBar(ctk.CTkFrame):

    def __init__(self, master: ctk.CTkBaseClass, budget_limit_usd: float = 1.00) -> None:
        super().__init__(master, fg_color=("gray90", "#161B2E"), corner_radius=8)
        self.budget_limit_usd = budget_limit_usd

        self.label = ctk.CTkLabel(
            self,
            text=f"Cost: $0.0000 / ${self.budget_limit_usd:.2f} (0.0%) | Tokens: 0 (Cache hit: 0%)",
            font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            anchor="w",
        )
        self.label.pack(fill="x", padx=12, pady=(8, 4))

        self.progress = ctk.CTkProgressBar(self, height=12, corner_radius=6)
        self.progress.set(0.0)
        self.progress.configure(progress_color="#2ECC71")
        self.progress.pack(fill="x", padx=12, pady=(0, 8))

    def reset(self) -> None:
        self.label.configure(
            text=f"Cost: $0.0000 / ${self.budget_limit_usd:.2f} (0.0%) | Tokens: 0 (Cache hit: 0%)"
        )
        self.progress.set(0.0)
        self.progress.configure(progress_color="#2ECC71")

    def update_cost(self, summary: dict) -> None:
        cost = float(summary.get("estimated_cost_usd", 0.0))
        limit = float(summary.get("budget_limit_usd", self.budget_limit_usd))
        total_tokens = int(summary.get("total_tokens", 0))
        cache_pct = float(summary.get("cache_hit_ratio", 0.0)) * 100.0
        ratio = min(1.0, cost / limit if limit > 0 else 0.0)

        if ratio >= 0.80:
            color = "#E74C3C"
        elif ratio >= 0.50:
            color = "#F39C12"
        else:
            color = "#2ECC71"

        self.progress.set(ratio)
        self.progress.configure(progress_color=color)
        self.label.configure(
            text=(
                f"Cost: ${cost:.4f} / ${limit:.2f} ({ratio * 100:.1f}%) | "
                f"Tokens: {total_tokens:,} (Cache hit: {cache_pct:.0f}%)"
            )
        )


class LogConsole(ctk.CTkFrame):

    def __init__(self, master: ctk.CTkBaseClass) -> None:
        super().__init__(master, corner_radius=8)
        header = ctk.CTkLabel(
            self,
            text="Agent Execution Log",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        )
        header.pack(fill="x", padx=10, pady=(8, 4))

        self.textbox = ctk.CTkTextbox(
            self,
            font=ctk.CTkFont(family="Consolas", size=12),
            wrap="word",
            activate_scrollbars=True,
        )
        self.textbox.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.textbox.configure(state="disabled")

        tb = self.textbox._textbox
        tb.tag_config("info", foreground="#93C5FD")
        tb.tag_config("turn", foreground="#FBBF24")
        tb.tag_config("assistant", foreground="#E5E7EB")
        tb.tag_config("tool_call", foreground="#38BDF8")
        tb.tag_config("tool_result", foreground="#A7F3D0")
        tb.tag_config("file", foreground="#C4B5FD")
        tb.tag_config("error", foreground="#FCA5A5")
        tb.tag_config("done", foreground="#34D399")

    def clear(self) -> None:
        self.textbox.configure(state="normal")
        self.textbox.delete("1.0", "end")
        self.textbox.configure(state="disabled")

    def append(self, message: str, tag: str = "info") -> None:
        self.textbox.configure(state="normal")
        self.textbox.insert("end", message + "\n", tag)
        self.textbox.see("end")
        self.textbox.configure(state="disabled")


class FileListPanel(ctk.CTkFrame):

    def __init__(self, master: ctk.CTkBaseClass, on_select_file: Callable[[str], None]) -> None:
        super().__init__(master, corner_radius=8, width=260)
        self._on_select_file = on_select_file
        self._files: list[str] = []

        header = ctk.CTkLabel(
            self,
            text="Generated Files (0)",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        )
        header.pack(fill="x", padx=10, pady=(8, 4))
        self.header = header

        self.scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scroll.pack(fill="both", expand=True, padx=6, pady=(0, 8))

    def clear(self) -> None:
        self._files.clear()
        for child in self.scroll.winfo_children():
            child.destroy()
        self.header.configure(text="Generated Files (0)")

    def add_file(self, rel_path: str) -> None:
        if rel_path in self._files:
            return
        self._files.append(rel_path)
        self.header.configure(text=f"Generated Files ({len(self._files)})")

        btn = ctk.CTkButton(
            self.scroll,
            text=rel_path,
            anchor="w",
            height=28,
            fg_color="#1E293B",
            hover_color="#334155",
            font=ctk.CTkFont(family="Consolas", size=11),
            command=lambda p=rel_path: self._on_select_file(p),
        )
        btn.pack(fill="x", pady=2)

    def refresh_from_dir(self, output_dir: Path) -> None:
        if not output_dir.exists():
            return
        for item in sorted(output_dir.rglob("*")):
            if item.is_file() and "__pycache__" not in item.parts:
                rel = item.relative_to(output_dir).as_posix()
                self.add_file(rel)

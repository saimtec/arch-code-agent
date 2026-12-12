from __future__ import annotations

import re
from pathlib import Path

from arch_code_agent.runtime.permissions import WorkspaceGuard

_FENCE_RE = re.compile(r"^\s*```[a-zA-Z0-9_-]*\r?\n(.*?)\r?\n```\s*$", re.DOTALL)


def _sanitize_written_content(rel_path: str, content: str) -> str:
    cleaned = content
    m = _FENCE_RE.match(cleaned)
    if m:
        cleaned = m.group(1) + ("\n" if content.endswith("\n") else "")

    lines = cleaned.splitlines(keepends=True)
    if len(lines) > 1:
        first = lines[0].strip()
        rel_posix = rel_path.replace("\\", "/").lstrip("./")
        candidates = {
            rel_posix,
            f"./{rel_posix}",
            rel_posix.replace("/", "\\"),
            Path(rel_posix).name,
        }
        if first in candidates:
            cleaned = "".join(lines[1:])
    return cleaned

_IGNORED_DIRS = {"__pycache__", ".git", ".venv", ".pytest_cache", "node_modules"}
_TEXT_EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".proto",
    ".sql",
    ".csv",
    ".toml",
    ".ini",
    ".cfg",
    ".sh",
    ".ps1",
    ".dockerfile",
}


class FileTools:

    def __init__(self, guard: WorkspaceGuard) -> None:
        self.guard = guard
        self.touched_files: list[str] = []

    def _record_touch(self, resolved: Path) -> None:
        rel = self.guard.relpath(resolved)
        if rel not in self.touched_files:
            self.touched_files.append(rel)

    def list_dir(self, path: str = ".") -> str:
        target = self.guard.resolve_safe_path(path)
        if not target.exists():
            return f"Directory does not exist: {path}"
        if not target.is_dir():
            return f"Not a directory: {path}"

        entries: list[str] = []
        for item in sorted(target.rglob("*")):
            if any(part in _IGNORED_DIRS for part in item.relative_to(self.guard.root_dir).parts):
                continue
            rel = self.guard.relpath(item)
            suffix = "/" if item.is_dir() else f" ({item.stat().st_size} bytes)"
            entries.append(f"{rel}{suffix}")
            if len(entries) >= 200:
                entries.append("... (truncated at 200 entries)")
                break

        return "\n".join(entries) if entries else "(empty directory)"

    def read_file(self, path: str, start_line: int = 1, end_line: int = 200) -> str:
        target = self.guard.resolve_safe_path(path)
        if not target.exists() or not target.is_file():
            return f"Error: File not found: {path}"

        start = max(1, int(start_line))
        end = max(start, int(end_line))
        if end - start + 1 > 250:
            end = start + 249

        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        if total == 0:
            return f"{path} is empty (0 lines)."

        slice_lines = lines[start - 1 : end]
        numbered = [f"{idx}: {line}" for idx, line in enumerate(slice_lines, start=start)]
        header = f"File: {self.guard.relpath(target)} (lines {start}-{min(end, total)} of {total})"
        return header + "\n" + "\n".join(numbered)

    def write_file(self, path: str, content: str) -> str:
        target = self.guard.resolve_safe_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        rel = self.guard.relpath(target)
        clean_content = _sanitize_written_content(rel, content)
        existed = target.exists()
        target.write_text(clean_content, encoding="utf-8")
        self._record_touch(target)
        line_count = len(clean_content.splitlines())
        action = "Updated" if existed else "Created"
        return f"{action} {rel} ({line_count} lines, {len(clean_content)} chars)."

    def edit_file(self, path: str, old_text: str, new_text: str) -> str:
        target = self.guard.resolve_safe_path(path)
        if not target.exists() or not target.is_file():
            return f"Error: File not found: {path}"
        if not old_text:
            return "Error: old_text must not be empty."

        original = target.read_text(encoding="utf-8")
        count = original.count(old_text)
        if count == 0:
            return f"Error: old_text not found in {self.guard.relpath(target)}."
        if count > 1:
            return (
                f"Error: old_text matched {count} times in {self.guard.relpath(target)}. "
                "Provide more surrounding context so it matches uniquely."
            )

        updated = original.replace(old_text, new_text, 1)
        target.write_text(updated, encoding="utf-8")
        self._record_touch(target)
        return f"Edited {self.guard.relpath(target)} successfully."

    def search_files(self, query: str, path: str = ".") -> str:
        if not query:
            return "Error: query must not be empty."
        target = self.guard.resolve_safe_path(path)
        if not target.exists():
            return f"Error: Path not found: {path}"

        needle = query.lower()
        matches: list[str] = []
        candidates = [target] if target.is_file() else sorted(target.rglob("*"))

        for file_path in candidates:
            if not file_path.is_file():
                continue
            rel_parts = file_path.relative_to(self.guard.root_dir).parts
            if any(part in _IGNORED_DIRS for part in rel_parts):
                continue
            if file_path.suffix.lower() not in _TEXT_EXTENSIONS and file_path.name != "Dockerfile":
                continue

            text = file_path.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), start=1):
                if needle in line.lower():
                    matches.append(f"{self.guard.relpath(file_path)}:{lineno}: {line.strip()}")
                    if len(matches) >= 50:
                        matches.append("... (truncated at 50 matches)")
                        return "\n".join(matches)

        return "\n".join(matches) if matches else f"No matches found for '{query}'."

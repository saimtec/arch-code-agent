from __future__ import annotations

from pathlib import Path


class WorkspaceGuard:

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def resolve_safe_path(self, target_path: str) -> Path:
        raw = (target_path or ".").strip()
        candidate = Path(raw)
        resolved = candidate.resolve() if candidate.is_absolute() else (self.root_dir / candidate).resolve()
        if not resolved.is_relative_to(self.root_dir):
            raise PermissionError(
                f"Access denied: '{target_path}' resolves outside output workspace '{self.root_dir}'."
            )
        return resolved

    def relpath(self, resolved_path: Path) -> str:
        return resolved_path.resolve().relative_to(self.root_dir).as_posix()

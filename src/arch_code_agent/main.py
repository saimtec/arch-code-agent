from __future__ import annotations

import ast
import importlib
import importlib.util
import inspect
import multiprocessing
import os
import runpy
import sqlite3
import sys
import traceback
import unittest
from pathlib import Path


def _ensure_std_streams() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _run_tests_cli(workdir: str, test_dir: str) -> int:
    root = Path(workdir).resolve()
    tests_path = (root / test_dir).resolve()
    os.chdir(root)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    loader = unittest.TestLoader()
    top_dir = root if (tests_path / "__init__.py").is_file() else tests_path
    suite = loader.discover(start_dir=str(tests_path), top_level_dir=str(top_dir))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


def _run_script_cli(workdir: str, script_relpath: str) -> int:
    root = Path(workdir).resolve()
    script_path = (root / script_relpath).resolve()
    os.chdir(root)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    runpy.run_path(str(script_path), run_name="__main__")
    return 0


def _find_dead_buttons(file_label: str, source: str) -> list[str]:
    issues: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return issues

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        callee = node.func
        func_name = callee.id if isinstance(callee, ast.Name) else (
            callee.attr if isinstance(callee, ast.Attribute) else ""
        )
        if func_name != "Button":
            continue
        has_command = any(kw.arg == "command" or kw.arg is None for kw in node.keywords)
        if not has_command:
            issues.append(
                f"[completeness] Dead Button without command= callback in {file_label}:{node.lineno} — "
                "wire every button to a real working action."
            )
    return issues


def _check_ui_completeness(root_dir: Path, entrypoint: str) -> list[str]:
    ui_dir = root_dir / "ui"
    file_sources: list[tuple[str, str]] = []
    if ui_dir.is_dir():
        for py_file in sorted(ui_dir.glob("*.py")):
            if py_file.name != "__init__.py":
                file_sources.append((f"ui/{py_file.name}", py_file.read_text(encoding="utf-8", errors="ignore")))
    if not file_sources:
        ep_path = root_dir / entrypoint
        if ep_path.is_file():
            file_sources.append((entrypoint, ep_path.read_text(encoding="utf-8", errors="ignore")))

    combined = "\n".join(src for _, src in file_sources)
    if not combined.strip():
        return ["[completeness] UI source files are empty."]

    issues: list[str] = []
    lower = combined.lower()

    for label, src in file_sources:
        issues.extend(_find_dead_buttons(label, src))

    for marker in ("placeholder", "not implemented", "# todo"):
        if marker in lower:
            issues.append(f"[completeness] Found incomplete stub marker '{marker}' in UI code.")

    non_empty_lines = [ln for ln in combined.splitlines() if ln.strip()]
    if len(non_empty_lines) < 95:
        issues.append(
            f"[completeness] UI implementation is too small ({len(non_empty_lines)} non-empty lines); "
            "implement all 7 screens completely without stubs."
        )

    game_sources = ""
    game_dir = root_dir / "game"
    if game_dir.is_dir():
        game_sources = "\n".join(
            p.read_text(encoding="utf-8", errors="ignore")
            for p in sorted(game_dir.glob("*.py"))
            if p.name != "__init__.py"
        )
    all_app_lower = (combined + "\n" + game_sources).lower()

    if not any(
        tok in all_app_lower
        for tok in ("save_score(", "save_high_score(", "record_score(", "add_score(", "insert into scores", "insert into high_scores")
    ):
        issues.append(
            "[completeness] Final score is never saved to SQLite — call save_score(...) on Ending/Game Over so High Scores works."
        )

    if not any(
        tok in lower
        for tok in ("add_question(", "save_question(", "update_questions(", "updatequestions(", "delete_question(")
    ):
        issues.append(
            "[completeness] Admin Panel buttons are not wired to SQLite/Admin persistence methods (add/save/update/delete)."
        )

    if "correct index" in lower:
        issues.append(
            "[completeness] Admin Add Question dialog asks for a raw 'Correct Index' instead of plain 'Correct Answer' text; accept the answer text matching one of the options and validate it."
        )

    for db_file in sorted(root_dir.glob("*.db")):
        try:
            conn = sqlite3.connect(str(db_file))
            try:
                tables = [
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND lower(name) LIKE '%question%'"
                    ).fetchall()
                ]
                for tbl in tables:
                    count = conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]
                    if count < 5:
                        issues.append(
                            f"[completeness] SQLite table '{tbl}' in {db_file.name} has only {count} question(s); "
                            "auto-seed at least 6 sixth-grade fraction questions in game/storage.py."
                        )
            finally:
                conn.close()
        except sqlite3.Error:
            pass

    checks = [
        (
            "submit" in lower or "answer" in lower or "check_answer" in lower,
            "Gameplay answer submission & fraction question loop",
        ),
        ("pause" in lower and "resume" in lower, "Pause and Resume state handling"),
        (
            ("high" in lower and "score" in lower) or "leaderboard" in lower,
            "High Scores screen",
        ),
        ("help" in lower or "how to play" in lower or "how_to_play" in lower, "How to Play / Help screen"),
        (
            "admin" in lower and ("add" in lower or "delete" in lower or "update" in lower),
            "Admin Panel question management (Add/Delete/Update)",
        ),
        (
            "ending" in lower
            or "game_over" in lower
            or "gameover" in lower
            or "game over" in lower
            or "mission complete" in lower,
            "Ending / Game Over summary scene",
        ),
        (
            "canvas" in lower or "create_arc" in lower or "create_rectangle" in lower,
            "Canvas space background / fraction visual diagrams",
        ),
    ]
    for ok, desc in checks:
        if not ok:
            issues.append(f"[completeness] Missing required UI feature: {desc}.")

    return issues


def _find_tk_app_class(module, tk_mod):
    if hasattr(module, "SpaceFractionsApp"):
        cls = module.SpaceFractionsApp
        return cls, issubclass(cls, tk_mod.Tk)

    for _, obj in inspect.getmembers(module, inspect.isclass):
        if obj.__module__ != module.__name__:
            continue
        if issubclass(obj, tk_mod.Tk):
            return obj, True

    for _, obj in inspect.getmembers(module, inspect.isclass):
        if obj.__module__ != module.__name__:
            continue
        try:
            sig = inspect.signature(obj.__init__)
        except (ValueError, TypeError):
            continue
        params = [
            p
            for name, p in sig.parameters.items()
            if name != "self" and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
        if len(params) == 1 or (params and params[0].default is inspect._empty):
            return obj, False
    return None, False


def _verify_ui_cli(workdir: str, entrypoint: str) -> int:
    import tkinter as tk
    from tkinter import messagebox, simpledialog

    root_dir = Path(workdir).resolve()
    os.chdir(root_dir)
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))

    for fn_name in ("showinfo", "showerror", "showwarning"):
        setattr(messagebox, fn_name, lambda *a, **kw: "ok")
    for fn_name in ("askyesno", "askokcancel"):
        setattr(messagebox, fn_name, lambda *a, **kw: True)
    setattr(messagebox, "askquestion", lambda *a, **kw: "yes")
    setattr(simpledialog, "askstring", lambda *a, **kw: "TestCadet")
    setattr(simpledialog, "askinteger", lambda *a, **kw: 1)
    setattr(simpledialog, "askfloat", lambda *a, **kw: 1.0)

    tk_root = None
    orig_destroy = None
    errors: list[str] = []
    checked = 0
    existing_dbs = set(root_dir.glob("*.db"))

    try:
        try:
            mod = importlib.import_module("ui.app")
        except ModuleNotFoundError:
            ep_path = (root_dir / entrypoint).resolve()
            spec = importlib.util.spec_from_file_location("generated_entry", ep_path)
            if spec is None or spec.loader is None:
                print(f"UI Verify: SKIP (cannot load {entrypoint})")
                return 0
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

        app_cls, is_tk_subclass = _find_tk_app_class(mod, tk)
        if app_cls is None:
            print("UI Verify: SKIP (no standard Tkinter app class detected; verify manually)")
            return 0

        if is_tk_subclass:
            app = app_cls()
            tk_root = app
        else:
            tk_root = tk.Tk()
            app = app_cls(tk_root)

        tk_root.withdraw()
        setattr(tk_root, "quit", lambda: None)
        orig_destroy = tk_root.destroy
        setattr(tk_root, "destroy", lambda: None)
        tk_root.update_idletasks()
        checked += 1

        if hasattr(app, "frames") and isinstance(app.frames, dict) and hasattr(app, "show_scene"):
            for scene_name in list(app.frames.keys()):
                try:
                    app.show_scene(scene_name)
                    tk_root.update_idletasks()
                    checked += 1
                except Exception:
                    errors.append(f"[show_scene({scene_name})]\n{traceback.format_exc()}")

        screen_methods = (
            "show_intro",
            "show_intro_scene",
            "show_menu",
            "show_main_menu",
            "start_game",
            "start_gameplay",
            "start_game_flow",
            "show_gameplay",
            "show_gameplay_screen",
            "toggle_pause",
            "show_pause_overlay",
            "show_high_scores",
            "show_help",
            "show_help_screen",
            "show_how_to_play",
            "show_admin_panel",
            "show_ending",
            "show_ending_scene",
            "show_game_over",
        )
        for method_name in screen_methods:
            fn = getattr(app, method_name, None)
            if callable(fn):
                try:
                    fn()
                    tk_root.update_idletasks()
                    checked += 1
                except Exception:
                    errors.append(f"[{method_name}()]\n{traceback.format_exc()}")

        if (root_dir / "docs" / "preprocessed_spec.json").is_file():
            errors.extend(_check_ui_completeness(root_dir, entrypoint))
    except Exception:
        errors.append(f"[startup]\n{traceback.format_exc()}")
    finally:
        try:
            if orig_destroy is not None:
                orig_destroy()
            elif tk_root is not None:
                tk_root.destroy()
        except Exception:
            pass
        for db_file in root_dir.glob("*.db"):
            if db_file not in existing_dbs:
                try:
                    db_file.unlink()
                except OSError:
                    pass

    if errors:
        print(f"UI Verify: FAIL ({len(errors)} error(s) across {checked} checks)")
        print("\n".join(errors))
        return 1

    print(f"UI Verify: PASS (checked {checked} screens/actions, 0 errors)")
    return 0


def _write_crash_log(exc: BaseException) -> Path:
    log_dir = Path.home() / ".arch_code_agent"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "crash.log"
    log_path.write_text(traceback.format_exc(), encoding="utf-8")
    return log_path


def main() -> int:
    multiprocessing.freeze_support()
    _ensure_std_streams()

    args = sys.argv[1:]
    if len(args) >= 3 and args[0] == "--run-tests":
        return _run_tests_cli(args[1], args[2])
    if len(args) >= 3 and args[0] == "--run-script":
        return _run_script_cli(args[1], args[2])
    if len(args) >= 3 and args[0] == "--verify-ui":
        return _verify_ui_cli(args[1], args[2])
    if len(args) >= 1 and args[0] == "--self-test-gui":
        from arch_code_agent.gui.app import ArchCodeAgentApp

        app = ArchCodeAgentApp()
        app.after(600, app.destroy)
        app.mainloop()
        print("FROZEN_GUI_OK")
        return 0

    try:
        from arch_code_agent.gui.app import main_gui

        main_gui()
    except Exception as exc:
        log_path = _write_crash_log(exc)
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "ArchCodeAgent Startup Error",
                f"Failed to start ArchCodeAgent:\n{exc}\n\nDetails saved to:\n{log_path}",
            )
            root.destroy()
        except Exception:
            pass
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import json
from pathlib import Path

import pytest

from arch_code_agent.runtime.permissions import WorkspaceGuard
from arch_code_agent.tools.registry import ToolRegistry


def test_workspace_guard_blocks_escape(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path / "workspace")
    safe = guard.resolve_safe_path("game/main.py")
    assert safe.is_relative_to(guard.root_dir)

    with pytest.raises(PermissionError):
        guard.resolve_safe_path("../outside.txt")

    with pytest.raises(PermissionError):
        guard.resolve_safe_path(str((tmp_path / "other.txt").resolve()))


def test_file_tools_crud_and_search(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path)
    registry = ToolRegistry(guard)

    res, done = registry.execute(
        "write_file",
        '{"path": "pkg/hello.py", "content": "def greet():\\n    return \\"hi\\"\\n"}',
    )
    assert not done
    assert "Created pkg/hello.py" in res

    res, _ = registry.execute("read_file", '{"path": "pkg/hello.py"}')
    assert "1: def greet():" in res

    res, _ = registry.execute(
        "edit_file",
        '{"path": "pkg/hello.py", "old_text": "\\"hi\\"", "new_text": "\\"space\\""}',
    )
    assert "Edited pkg/hello.py" in res

    res, _ = registry.execute("search_files", '{"query": "space"}')
    assert "pkg/hello.py:2:" in res

    res, _ = registry.execute("list_dir", "{}")
    assert "pkg/hello.py" in res


def test_exec_tools_syntax_and_unittest_runner(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path)
    registry = ToolRegistry(guard)

    registry.execute(
        "write_file",
        '{"path": "calc.py", "content": "def add(a, b):\\n    return a + b\\n"}',
    )
    registry.execute(
        "write_file",
        '{"path": "tests/test_calc.py", "content": "import unittest\\nfrom calc import add\\n\\nclass T(unittest.TestCase):\\n    def test_add(self):\\n        self.assertEqual(add(2, 3), 5)\\n"}',
    )

    syn_ok, _ = registry.execute("verify_syntax", "{}")
    assert syn_ok.startswith("OK:")

    test_res, _ = registry.execute("run_tests", '{"test_dir": "tests"}')
    assert "Test Result: PASS" in test_res

    registry.execute("write_file", '{"path": "broken.py", "content": "def oops(:\\n"}')
    syn_bad, _ = registry.execute("verify_syntax", "{}")
    assert "Syntax errors found" in syn_bad


def test_verify_ui_catches_tkinter_bugs_and_passes_clean_app(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path)
    registry = ToolRegistry(guard)

    registry.execute("write_file", '{"path": "main.py", "content": "from ui.app import SpaceFractionsApp\\n"}')
    registry.execute("write_file", '{"path": "ui/__init__.py", "content": ""}')
    registry.execute(
        "write_file",
        '{"path": "ui/app.py", "content": "import tkinter as tk\\nclass SpaceFractionsApp:\\n    def __init__(self, root):\\n        self.root = root\\n    def show_gameplay(self):\\n        f = tk.Frame(self.root)\\n        f.pack(souvent=20)\\n"}',
    )

    ui_fail, _ = registry.execute("verify_ui", '{"entrypoint": "main.py"}')
    assert "UI Verify: FAIL" in ui_fail
    assert "souvent" in ui_fail

    registry.execute(
        "write_file",
        '{"path": "ui/app.py", "content": "import tkinter as tk\\nclass SpaceFractionsApp:\\n    def __init__(self, root):\\n        self.root = root\\n    def show_gameplay(self):\\n        f = tk.Frame(self.root)\\n        f.pack(pady=20)\\n"}',
    )

    ui_pass, _ = registry.execute("verify_ui", '{"entrypoint": "main.py"}')
    assert "UI Verify: PASS" in ui_pass


def test_write_file_strips_accidental_filename_header_and_fences(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path)
    registry = ToolRegistry(guard)

    registry.execute(
        "write_file",
        json.dumps({"path": "game/game.py", "content": "game/game.py\nx = 1\n"}),
    )
    assert (tmp_path / "game" / "game.py").read_text(encoding="utf-8") == "x = 1\n"

    registry.execute(
        "write_file",
        json.dumps({"path": "main.py", "content": "```python\ny = 2\n```\n"}),
    )
    assert (tmp_path / "main.py").read_text(encoding="utf-8") == "y = 2\n"


def test_verify_ui_rejects_stub_placeholder_ui_when_spec_present(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path)
    registry = ToolRegistry(guard)

    registry.execute("write_file", '{"path": "docs/preprocessed_spec.json", "content": "{}"}')
    registry.execute("write_file", '{"path": "main.py", "content": "from ui.app import App\\n"}')
    registry.execute("write_file", '{"path": "ui/__init__.py", "content": ""}')
    stub_app = (
        "import tkinter as tk\n"
        "class App(tk.Tk):\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
        "    def show_menu(self):\n"
        "        tk.Button(self, text='Play Game', command=self.start_game).pack()\n"
        "    def start_game(self):\n"
        "        # Placeholder for game logic\n"
        "        tk.Label(self, text='GAMEPLAY').pack()\n"
    )
    registry.execute("write_file", json.dumps({"path": "ui/app.py", "content": stub_app}))

    ui_fail, _ = registry.execute("verify_ui", '{"entrypoint": "main.py"}')
    assert "UI Verify: FAIL" in ui_fail
    assert "placeholder" in ui_fail.lower()
    assert "Admin Panel" in ui_fail


def test_verify_ui_rejects_dead_buttons_and_unwired_storage(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path)
    registry = ToolRegistry(guard)

    registry.execute("write_file", '{"path": "docs/preprocessed_spec.json", "content": "{}"}')
    registry.execute("write_file", '{"path": "main.py", "content": "from ui.app import App\\n"}')
    registry.execute("write_file", '{"path": "ui/__init__.py", "content": ""}')
    unwired_ui = "\n".join(
        [
            "import tkinter as tk",
            "class App(tk.Tk):",
            "    def __init__(self):",
            "        super().__init__()",
            "        self.canvas = tk.Canvas(self, width=200, height=100)",
            "        self.canvas.create_arc(10, 10, 90, 90, start=0, extent=180)",
            "    def show_gameplay(self):",
            "        tk.Button(self, text='Submit', command=self.submit_answer).pack()",
            "    def submit_answer(self): pass",
            "    def pause(self): pass",
            "    def resume(self): pass",
            "    def show_high_scores(self): tk.Label(self, text='High Scores').pack()",
            "    def show_help(self): tk.Label(self, text='Help').pack()",
            "    def show_admin_panel(self):",
            "        tk.Button(self, text='Add Question').pack()",
            "    def show_ending(self):",
            "        tk.Label(self, text='Game Over').pack()",
        ]
        + ["    # filler line" for _ in range(85)]
    ) + "\n"
    registry.execute("write_file", json.dumps({"path": "ui/app.py", "content": unwired_ui}))

    ui_fail, _ = registry.execute("verify_ui", '{"entrypoint": "main.py"}')
    assert "UI Verify: FAIL" in ui_fail
    assert "Dead Button without command=" in ui_fail
    assert "save_score" in ui_fail
    assert "Admin Panel buttons are not wired" in ui_fail


def test_verify_ui_supports_tk_subclass_zero_arg(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path)
    registry = ToolRegistry(guard)

    registry.execute("write_file", '{"path": "main.py", "content": "from ui.app import App\\n"}')
    registry.execute("write_file", '{"path": "ui/__init__.py", "content": ""}')
    registry.execute(
        "write_file",
        '{"path": "ui/app.py", "content": "import tkinter as tk\\nclass App(tk.Tk):\\n    def __init__(self):\\n        super().__init__()\\n    def show_intro(self):\\n        tk.Label(self, text=\\"Intro\\").pack()\\n"}',
    )

    ui_pass, _ = registry.execute("verify_ui", '{"entrypoint": "main.py"}')
    assert "UI Verify: PASS" in ui_pass


def test_verify_ui_rejects_correct_index_and_cleans_temp_db(tmp_path: Path) -> None:
    guard = WorkspaceGuard(tmp_path)
    registry = ToolRegistry(guard)

    registry.execute("write_file", '{"path": "docs/preprocessed_spec.json", "content": "{}"}')
    registry.execute("write_file", '{"path": "main.py", "content": "from ui.app import App\\n"}')
    registry.execute("write_file", '{"path": "ui/__init__.py", "content": ""}')
    how_to_play_ui = "\n".join(
        [
            "import sqlite3",
            "import tkinter as tk",
            "class App(tk.Tk):",
            "    def __init__(self):",
            "        super().__init__()",
            "        conn = sqlite3.connect('smoke_temp.db')",
            "        conn.execute('CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY)')",
            "        for i in range(6):",
            "            conn.execute('INSERT INTO questions (id) VALUES (?)', (i + 1,))",
            "        conn.commit()",
            "        conn.close()",
            "        self.canvas = tk.Canvas(self, width=200, height=100)",
            "        self.canvas.create_arc(10, 10, 90, 90, start=0, extent=180)",
            "    def submit_answer(self): pass",
            "    def pause(self): pass",
            "    def resume(self): pass",
            "    def show_high_scores(self): tk.Label(self, text='High Scores').pack()",
            "    def show_how_to_play(self): tk.Label(self, text='How to Play').pack()",
            "    def show_admin_panel(self):",
            "        tk.Button(self, text='Add', command=self.add_question).pack()",
            "    def add_question(self): pass",
            "    def save_score(self): pass",
            "    def show_ending(self):",
            "        self.save_score()",
            "        tk.Label(self, text='Game Over').pack()",
        ]
        + ["    # filler line" for _ in range(78)]
    ) + "\n"
    registry.execute("write_file", json.dumps({"path": "ui/app.py", "content": how_to_play_ui}))

    ui_pass, _ = registry.execute("verify_ui", '{"entrypoint": "main.py"}')
    assert "UI Verify: PASS" in ui_pass
    assert not (tmp_path / "smoke_temp.db").exists()

    bad_admin_ui = how_to_play_ui + '    # label: "Correct Index (0-3)"\n'
    registry.execute("write_file", json.dumps({"path": "ui/app.py", "content": bad_admin_ui}))
    ui_fail, _ = registry.execute("verify_ui", '{"entrypoint": "main.py"}')
    assert "UI Verify: FAIL" in ui_fail
    assert "Correct Index" in ui_fail

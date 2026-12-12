from __future__ import annotations

import json
import threading
from pathlib import Path

from arch_code_agent.api.client import LLMResponse
from arch_code_agent.api.cost_tracker import CostTracker
from arch_code_agent.runtime.agent_loop import AgentEvent, CodeAgent


class FakeLLMClient:

    def __init__(self) -> None:
        self.model = "deepseek-v4-pro"
        self.turn = 0

    def create_completion(self, messages, tools=None, temperature=0.2, max_tokens=8192) -> LLMResponse:
        self.turn += 1
        if self.turn == 1:
            return LLMResponse(
                content="Writing Space Fractions core and tests.",
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": json.dumps(
                                {
                                    "path": "main.py",
                                    "content": "def score_add(x, y):\n    return x + y\n",
                                }
                            ),
                        },
                    },
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": json.dumps(
                                {
                                    "path": "tests/test_main.py",
                                    "content": (
                                        "import unittest\n"
                                        "from main import score_add\n\n"
                                        "class TestMain(unittest.TestCase):\n"
                                        "    def test_score(self):\n"
                                        "        self.assertEqual(score_add(1, 2), 3)\n"
                                    ),
                                }
                            ),
                        },
                    },
                ],
                usage={"prompt_tokens": 1000, "completion_tokens": 120, "total_tokens": 1120},
            )
        if self.turn == 2:
            return LLMResponse(
                content="Verifying syntax and running tests.",
                tool_calls=[
                    {
                        "id": "call_3",
                        "type": "function",
                        "function": {"name": "verify_syntax", "arguments": "{}"},
                    },
                    {
                        "id": "call_4",
                        "type": "function",
                        "function": {"name": "run_tests", "arguments": '{"test_dir": "tests"}'},
                    },
                ],
                usage={
                    "prompt_tokens": 1200,
                    "prompt_cache_hit_tokens": 1000,
                    "prompt_cache_miss_tokens": 200,
                    "completion_tokens": 50,
                    "total_tokens": 1250,
                },
            )
        return LLMResponse(
            content="All checks passed.",
            tool_calls=[
                {
                    "id": "call_5",
                    "type": "function",
                    "function": {
                        "name": "finish_task",
                        "arguments": json.dumps(
                            {"summary": "Generated Space Fractions and verified tests.", "entrypoint": "main.py"}
                        ),
                    },
                }
            ],
            usage={"prompt_tokens": 1300, "completion_tokens": 40, "total_tokens": 1340},
        )


def test_code_agent_end_to_end_with_fake_llm(tmp_path: Path) -> None:
    doc = tmp_path / "Architecture_Documentation.md"
    view = tmp_path / "Architecture_View.md"
    doc.write_text("# A. Executive Summary\nSpace Fractions game.\n", encoding="utf-8")
    view.write_text(
        "## LogicView\n```plantuml\n@startuml ClassDiagram\nclass Game {\n+ play(): void\n}\n@enduml\n```",
        encoding="utf-8",
    )

    out_dir = tmp_path / "generated"
    events: list[AgentEvent] = []
    agent = CodeAgent(
        client=FakeLLMClient(),
        cost_tracker=CostTracker(model="deepseek-v4-pro"),
        max_turns=6,
        event_callback=events.append,
    )

    result = agent.run(doc_path=doc, view_path=view, output_dir=out_dir)

    assert result.success is True
    assert result.entrypoint == "main.py"
    assert (out_dir / "docs" / "preprocessed_spec.json").is_file()
    assert (out_dir / "main.py").is_file()
    assert (out_dir / "tests" / "test_main.py").is_file()
    launcher = out_dir / "Launch_Space_Fractions.bat"
    assert launcher.is_file()
    assert "main.py" in launcher.read_text(encoding="utf-8")
    assert result.cost_summary["api_calls"] == 3
    assert result.cost_summary["estimated_cost_usd"] < 1.00
    assert any(ev.kind == "done" for ev in events)


def test_stop_event_cancels_cleanly_and_allows_immediate_rerun(tmp_path: Path) -> None:
    doc = tmp_path / "Architecture_Documentation.md"
    view = tmp_path / "Architecture_View.md"
    doc.write_text("# A. Executive Summary\nSpace Fractions.\n", encoding="utf-8")
    view.write_text("## LogicView\n```plantuml\n@startuml ClassDiagram\nclass Game\n@enduml\n```", encoding="utf-8")

    stop_ev = threading.Event()
    stop_ev.set()

    stopped_agent = CodeAgent(
        client=FakeLLMClient(),
        cost_tracker=CostTracker(model="deepseek-v4-pro"),
        max_turns=6,
        stop_event=stop_ev,
    )
    res1 = stopped_agent.run(doc_path=doc, view_path=view, output_dir=tmp_path / "out1")
    assert res1.success is False
    assert "stopped by user" in res1.error.lower()

    fresh_agent = CodeAgent(
        client=FakeLLMClient(),
        cost_tracker=CostTracker(model="deepseek-v4-pro"),
        max_turns=6,
        stop_event=threading.Event(),
    )
    res2 = fresh_agent.run(doc_path=doc, view_path=view, output_dir=tmp_path / "out2")
    assert res2.success is True


class BrokenThenFixedUIClient:

    def __init__(self) -> None:
        self.model = "deepseek-v4-pro"
        self.turn = 0
        self.last_tool_feedback = ""

    def create_completion(self, messages, tools=None, temperature=0.2, max_tokens=8192) -> LLMResponse:
        self.turn += 1
        if self.turn == 1:
            return LLMResponse(
                tool_calls=[
                    {
                        "id": "u1",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": json.dumps(
                                {"path": "main.py", "content": "from ui.app import SpaceFractionsApp\n"}
                            ),
                        },
                    },
                    {
                        "id": "u2",
                        "type": "function",
                        "function": {"name": "write_file", "arguments": json.dumps({"path": "ui/__init__.py", "content": ""})},
                    },
                    {
                        "id": "u3",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": json.dumps(
                                {
                                    "path": "ui/app.py",
                                    "content": (
                                        "import tkinter as tk\n"
                                        "class SpaceFractionsApp:\n"
                                        "    def __init__(self, root):\n"
                                        "        self.root = root\n"
                                        "    def show_gameplay(self):\n"
                                        "        tk.Frame(self.root).pack(souvent=20)\n"
                                    ),
                                }
                            ),
                        },
                    },
                    {
                        "id": "u4",
                        "type": "function",
                        "function": {
                            "name": "finish_task",
                            "arguments": json.dumps({"summary": "Premature finish", "entrypoint": "main.py"}),
                        },
                    },
                ],
                usage={"prompt_tokens": 500, "completion_tokens": 100, "total_tokens": 600},
            )

        self.last_tool_feedback = messages[-1]["content"]
        complete_ui = "\n".join(
            [
                "import tkinter as tk",
                "class SpaceFractionsApp:",
                "    def __init__(self, root):",
                "        self.root = root",
                "        self.canvas = tk.Canvas(self.root, width=200, height=100)",
                "        self.canvas.create_arc(10, 10, 90, 90, start=0, extent=180)",
                "    def show_intro(self):",
                "        tk.Frame(self.root).pack(pady=10)",
                "    def show_main_menu(self):",
                "        tk.Label(self.root, text='Main Menu').pack(pady=5)",
                "    def show_gameplay(self):",
                "        tk.Frame(self.root).pack(pady=20)",
                "    def submit_answer(self):",
                "        pass",
                "    def pause(self):",
                "        pass",
                "    def resume(self):",
                "        pass",
                "    def show_high_scores(self):",
                "        tk.Label(self.root, text='High Scores').pack()",
                "    def show_help(self):",
                "        tk.Label(self.root, text='Help').pack()",
                "    def show_admin_panel(self):",
                "        tk.Button(self.root, text='Add', command=lambda: self.add_question()).pack()",
                "    def add_question(self):",
                "        pass",
                "    def save_score(self):",
                "        pass",
                "    def show_ending(self):",
                "        self.save_score()",
                "        tk.Label(self.root, text='Game Over Mission Complete').pack()",
            ]
            + ["    # screen layout helper line" for _ in range(75)]
        ) + "\n"
        return LLMResponse(
            tool_calls=[
                {
                    "id": "u5",
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"path": "ui/app.py", "content": complete_ui}),
                    },
                },
                {
                    "id": "u6",
                    "type": "function",
                    "function": {
                        "name": "finish_task",
                        "arguments": json.dumps({"summary": "Fixed UI and verified.", "entrypoint": "main.py"}),
                    },
                },
            ],
            usage={"prompt_tokens": 700, "completion_tokens": 80, "total_tokens": 780},
        )


def test_finish_task_gate_rejects_broken_tk_ui_until_fixed(tmp_path: Path) -> None:
    doc = tmp_path / "Architecture_Documentation.md"
    view = tmp_path / "Architecture_View.md"
    doc.write_text("# A. Executive Summary\nSpace Fractions.\n", encoding="utf-8")
    view.write_text("## LogicView\n```plantuml\n@startuml ClassDiagram\nclass Game\n@enduml\n```", encoding="utf-8")

    client = BrokenThenFixedUIClient()
    agent = CodeAgent(
        client=client,
        cost_tracker=CostTracker(model="deepseek-v4-pro"),
        max_turns=5,
    )
    res = agent.run(doc_path=doc, view_path=view, output_dir=tmp_path / "ui_out")
    assert res.success is True
    assert client.turn == 2
    assert "souvent" in client.last_tool_feedback


def test_deepseek_v4_pro_client_passes_low_reasoning_and_extracts_model_extra() -> None:
    from types import SimpleNamespace
    from arch_code_agent.api.client import LLMClient

    captured_kwargs: dict[str, object] = {}

    def fake_create(**kwargs):
        captured_kwargs.update(kwargs)
        msg = SimpleNamespace(
            content="Done.",
            tool_calls=None,
            model_extra={"reasoning_content": "thought trace"},
        )
        choice = SimpleNamespace(message=msg, finish_reason="stop")
        return SimpleNamespace(choices=[choice], usage={"prompt_tokens": 10, "completion_tokens": 5})

    client = LLMClient(api_key="sk-test", model="deepseek-v4-pro")
    setattr(client._client.chat.completions, "create", fake_create)

    resp = client.create_completion(messages=[{"role": "user", "content": "hi"}])
    assert captured_kwargs["model"] == "deepseek-v4-pro"
    assert captured_kwargs["reasoning_effort"] == "low"
    assert captured_kwargs["extra_body"] == {"thinking": {"type": "enabled"}}
    assert captured_kwargs["max_tokens"] == 24576
    assert resp.reasoning_content == "thought trace"

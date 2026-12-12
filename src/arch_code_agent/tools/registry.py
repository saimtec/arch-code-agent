from __future__ import annotations

import json
from typing import Any

from arch_code_agent.runtime.permissions import WorkspaceGuard
from .exec_tools import ExecTools
from .file_tools import FileTools


class ToolRegistry:

    def __init__(self, guard: WorkspaceGuard) -> None:
        self.guard = guard
        self.file_tools = FileTools(guard)
        self.exec_tools = ExecTools(guard)

    @staticmethod
    def tool_schemas() -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_dir",
                    "description": "List files and directories inside the output project workspace.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": "Relative directory path (default '.').",
                            }
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Read a range of lines from a file in the output workspace.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Relative file path."},
                            "start_line": {"type": "integer", "description": "1-based start line."},
                            "end_line": {"type": "integer", "description": "1-based end line."},
                        },
                        "required": ["path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "write_file",
                    "description": "Create or overwrite a file in the output workspace.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Relative file path."},
                            "content": {"type": "string", "description": "Complete file contents."},
                        },
                        "required": ["path", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "edit_file",
                    "description": "Replace an exact unique substring in an existing file.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Relative file path."},
                            "old_text": {"type": "string", "description": "Exact existing text to replace."},
                            "new_text": {"type": "string", "description": "Replacement text."},
                        },
                        "required": ["path", "old_text", "new_text"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_files",
                    "description": "Search for a text substring across files in the output workspace.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Case-insensitive search text."},
                            "path": {"type": "string", "description": "Relative directory or file path."},
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "verify_syntax",
                    "description": "Check Python AST syntax for all .py files in the output workspace.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Relative directory or file (default '.')."}
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_tests",
                    "description": "Run Python unittest discovery on the generated project's test directory.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "test_dir": {"type": "string", "description": "Relative test folder (default 'tests')."},
                            "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 30)."},
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "verify_ui",
                    "description": "Smoke-test the generated Tkinter desktop UI screens and buttons to catch TclError or runtime UI bugs.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "entrypoint": {"type": "string", "description": "Relative entrypoint path (default 'main.py')."},
                            "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 20)."},
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "finish_task",
                    "description": "Signal that all project files, docs, and passing tests are complete.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "summary": {
                                "type": "string",
                                "description": "Concise summary of the generated project and test results.",
                            },
                            "entrypoint": {
                                "type": "string",
                                "description": "Relative path to the main desktop GUI script (default 'main.py').",
                            },
                        },
                        "required": ["summary"],
                    },
                },
            },
        ]

    def execute(self, name: str, arguments_json: str) -> tuple[str, bool]:
        try:
            args = json.loads(arguments_json) if arguments_json else {}
            if not isinstance(args, dict):
                return "Error: Tool arguments must be a JSON object.", False
        except json.JSONDecodeError as exc:
            return f"Error: Invalid JSON arguments for '{name}': {exc}", False

        try:
            if name == "list_dir":
                return self.file_tools.list_dir(args.get("path", ".")), False
            if name == "read_file":
                return (
                    self.file_tools.read_file(
                        args["path"],
                        start_line=args.get("start_line", 1),
                        end_line=args.get("end_line", 200),
                    ),
                    False,
                )
            if name == "write_file":
                return self.file_tools.write_file(args["path"], args["content"]), False
            if name == "edit_file":
                return (
                    self.file_tools.edit_file(
                        args["path"], args["old_text"], args["new_text"]
                    ),
                    False,
                )
            if name == "search_files":
                return (
                    self.file_tools.search_files(args["query"], args.get("path", ".")),
                    False,
                )
            if name == "verify_syntax":
                return self.exec_tools.verify_syntax(args.get("path", ".")), False
            if name == "run_tests":
                return (
                    self.exec_tools.run_tests(
                        test_dir=args.get("test_dir", "tests"),
                        timeout_sec=args.get("timeout_sec", 30),
                    ),
                    False,
                )
            if name == "verify_ui":
                return (
                    self.exec_tools.verify_ui(
                        entrypoint=args.get("entrypoint", "main.py"),
                        timeout_sec=args.get("timeout_sec", 20),
                    ),
                    False,
                )
            if name == "finish_task":
                summary = args.get("summary", "Project generation complete.")
                entrypoint = args.get("entrypoint", "main.py")
                return json.dumps({"summary": summary, "entrypoint": entrypoint}), True
            return f"Error: Unknown tool '{name}'.", False
        except KeyError as exc:
            return f"Error: Missing required argument {exc} for tool '{name}'.", False
        except PermissionError as exc:
            return f"PermissionError: {exc}", False
        except Exception as exc:
            return f"Error executing '{name}': {exc}", False

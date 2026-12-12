from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .doc_parser import parse_architecture_doc
from .plantuml_parser import parse_architecture_views


def build_architecture_spec(doc_path: Path, view_path: Path) -> dict[str, Any]:
    doc_text = Path(doc_path).read_text(encoding="utf-8")
    view_text = Path(view_path).read_text(encoding="utf-8")

    parsed_doc = parse_architecture_doc(doc_text)
    parsed_views = parse_architecture_views(view_text)

    domain_classes: list[dict[str, Any]] = []
    state_machine: dict[str, Any] = {}
    for diag in parsed_views.get("diagrams", []):
        if diag["kind"] == "class":
            domain_classes.extend(diag["parsed"].get("classes", []))
        elif diag["kind"] == "state" and not state_machine:
            state_machine = diag["parsed"]

    return {
        "schema_version": "1.0",
        "source_files": {
            "documentation": Path(doc_path).name,
            "views": Path(view_path).name,
        },
        "system_overview": {
            "name": "Space Fractions",
            "summary": parsed_doc.get("summary", ""),
            "architectural_style": parsed_doc.get("architectural_style", ""),
            "deployment_topology": parsed_doc.get("deployment_topology", ""),
            "risks": parsed_doc.get("risks", []),
            "qa_mapping": parsed_doc.get("qa_mapping", []),
        },
        "requirements_traceability": parsed_doc.get("traceability_matrix", []),
        "components": parsed_doc.get("components", []),
        "domain_classes": domain_classes,
        "state_machine": state_machine,
        "views": parsed_views.get("views", {}),
        "diagram_count": parsed_views.get("diagram_count", 0),
        "contracts_and_schemas": parsed_doc.get("contracts_and_schemas", {}),
        "assumptions": parsed_doc.get("assumptions", []),
        "open_questions": parsed_doc.get("open_questions", []),
        "target_constraints": {
            "runtime": "Python 3.11+ standard library only (tkinter, sqlite3, fractions, json, unittest)",
            "application_type": "Windows Desktop GUI Application (not web-based)",
            "entrypoint": "main.py",
            "required_deliverables": [
                "Modular source code (game/, users/, ui/, main.py)",
                "Automated unittest suite under tests/ (headless, no GUI window spawned)",
                "requirements.txt",
                "Dockerfile (optional)",
                "README.md",
                "docs/ artifacts (openapi.yaml, internal.proto, schema.sql, traceability_matrix.csv)",
            ],
        },
    }


def save_spec_json(spec: dict[str, Any], output_path: Path) -> Path:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
    return target

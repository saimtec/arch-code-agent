from __future__ import annotations

import re
from typing import Any

_VIEW_RE = re.compile(r"^##\s+(.+)$", re.MULTILINE)
_ITEM_RE = re.compile(r"^(\d+)\.\s+(.+)$")
_PLANTUML_BLOCK_RE = re.compile(r"```plantuml\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_STARTUML_RE = re.compile(r"@startuml\s+([^\s\n]+)", re.IGNORECASE)


def _parse_class_diagram(lines: list[str]) -> dict[str, Any]:
    classes: list[dict[str, Any]] = []
    relationships: list[str] = []
    current_class: dict[str, Any] | None = None

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("@"):
            continue
        if current_class is not None:
            if line == "}":
                classes.append(current_class)
                current_class = None
            elif "(" in line and ")" in line:
                current_class["methods"].append(line.lstrip("+-# "))
            else:
                current_class["fields"].append(line.lstrip("+-# "))
            continue

        m_cls = re.match(r"^class\s+([A-Za-z0-9_]+)\s*\{?", line)
        if m_cls:
            current_class = {"name": m_cls.group(1), "fields": [], "methods": []}
            if not line.endswith("{"):
                classes.append(current_class)
                current_class = None
        elif "--" in line or "-->" in line or "<--" in line:
            relationships.append(line)

    return {"classes": classes, "relationships": relationships}


def _parse_usecase_diagram(lines: list[str]) -> dict[str, Any]:
    actors: list[str] = []
    usecases: list[str] = []
    links: list[str] = []
    for raw_line in lines:
        line = raw_line.strip()
        if line.startswith("actor "):
            actors.append(line[6:].strip())
        elif line.startswith("usecase "):
            usecases.append(line[8:].strip())
        elif "--" in line:
            links.append(line)
    return {"actors": actors, "usecases": usecases, "links": links}


def _parse_state_diagram(lines: list[str]) -> dict[str, Any]:
    states: list[str] = []
    transitions: list[str] = []
    for raw_line in lines:
        line = raw_line.strip()
        if line.startswith("state "):
            states.append(line[6:].strip())
        elif "-->" in line:
            transitions.append(line)
    return {"states": states, "transitions": transitions}


def _parse_interactions(lines: list[str]) -> dict[str, Any]:
    participants: list[str] = []
    messages: list[str] = []
    for raw_line in lines:
        line = raw_line.strip()
        if line.startswith("participant "):
            participants.append(line[12:].strip())
        elif "->>" in line or "-->" in line or "->" in line:
            messages.append(line)
    return {"participants": participants, "messages": messages}


def _parse_package_diagram(lines: list[str]) -> dict[str, Any]:
    packages: list[dict[str, Any]] = []
    connections: list[str] = []
    current_pkg: dict[str, Any] | None = None
    for raw_line in lines:
        line = raw_line.strip()
        if current_pkg is not None:
            if line == "}":
                packages.append(current_pkg)
                current_pkg = None
            elif line.startswith("class "):
                current_pkg["classes"].append(line[6:].strip())
            continue
        m_pkg = re.match(r"^package\s+([A-Za-z0-9_]+)\s*\{?", line)
        if m_pkg:
            current_pkg = {"name": m_pkg.group(1), "classes": []}
        elif "--" in line:
            connections.append(line)
    return {"packages": packages, "connections": connections}


def _parse_structural_nodes(lines: list[str]) -> dict[str, Any]:
    elements: list[str] = []
    connections: list[str] = []
    for raw_line in lines:
        line = raw_line.strip()
        if line.startswith(("artifact ", "node ", "component ")):
            elements.append(line)
        elif "--" in line:
            connections.append(line)
    return {"elements": elements, "connections": connections}


def _parse_activity_diagram(lines: list[str]) -> dict[str, Any]:
    steps: list[str] = []
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("@"):
            continue
        steps.append(line)
    return {"steps": steps}


def _infer_diagram_kind(name: str, body: str) -> str:
    lower = name.lower()
    if "usecase" in lower:
        return "usecase"
    if "class" in lower:
        return "class"
    if "object" in lower:
        return "object"
    if "state" in lower:
        return "state"
    if "activity" in lower:
        return "activity"
    if "sequence" in lower:
        return "sequence"
    if "collaboration" in lower:
        return "collaboration"
    if "package" in lower:
        return "package"
    if "component" in lower:
        return "component"
    if "deployment" in lower:
        return "deployment"
    if "container" in lower:
        return "container"
    if "class " in body:
        return "class"
    return "generic"


def _parse_single_diagram(raw_block: str, view_name: str, label: str) -> dict[str, Any]:
    compact_lines = [ln.strip() for ln in raw_block.splitlines() if ln.strip()]
    m_name = _STARTUML_RE.search(raw_block)
    diagram_name = m_name.group(1).strip() if m_name else (label or "Diagram")
    kind = _infer_diagram_kind(diagram_name, raw_block)

    if kind == "usecase":
        parsed = _parse_usecase_diagram(compact_lines)
    elif kind == "class":
        parsed = _parse_class_diagram(compact_lines)
    elif kind == "state":
        parsed = _parse_state_diagram(compact_lines)
    elif kind in {"sequence", "collaboration", "object"}:
        parsed = _parse_interactions(compact_lines)
    elif kind == "package":
        parsed = _parse_package_diagram(compact_lines)
    elif kind in {"component", "deployment", "container"}:
        parsed = _parse_structural_nodes(compact_lines)
    elif kind == "activity":
        parsed = _parse_activity_diagram(compact_lines)
    else:
        parsed = {"lines": compact_lines}

    return {
        "name": diagram_name,
        "kind": kind,
        "view": view_name,
        "label": label,
        "parsed": parsed,
        "raw": "\n".join(compact_lines),
    }


def parse_architecture_views(markdown_text: str) -> dict[str, Any]:
    normalized = markdown_text.replace("\r\n", "\n").replace("\r", "\n")
    view_matches = list(_VIEW_RE.finditer(normalized))

    views: dict[str, list[dict[str, Any]]] = {}
    all_diagrams: list[dict[str, Any]] = []

    if not view_matches:
        for idx, block in enumerate(_PLANTUML_BLOCK_RE.finditer(normalized), start=1):
            diag = _parse_single_diagram(block.group(1), "DefaultView", f"Diagram {idx}")
            views.setdefault("DefaultView", []).append(diag)
            all_diagrams.append(diag)
        return {"views": views, "diagram_count": len(all_diagrams), "diagrams": all_diagrams}

    for idx, vm in enumerate(view_matches):
        view_name = vm.group(1).strip()
        start = vm.end()
        end = view_matches[idx + 1].start() if idx + 1 < len(view_matches) else len(normalized)
        body = normalized[start:end]

        current_label = view_name
        cursor = 0
        for line in body.splitlines(keepends=True):
            m_item = _ITEM_RE.match(line.strip())
            if m_item:
                current_label = m_item.group(2).strip()
            cursor += len(line)

        view_diagrams: list[dict[str, Any]] = []
        for bm in _PLANTUML_BLOCK_RE.finditer(body):
            prefix = body[: bm.start()]
            nearest_label = view_name
            for pline in reversed(prefix.splitlines()):
                m_item = _ITEM_RE.match(pline.strip())
                if m_item:
                    nearest_label = m_item.group(2).strip()
                    break
            diag = _parse_single_diagram(bm.group(1), view_name, nearest_label)
            view_diagrams.append(diag)
            all_diagrams.append(diag)

        views[view_name] = view_diagrams

    return {
        "views": views,
        "diagram_count": len(all_diagrams),
        "diagrams": all_diagrams,
    }

from __future__ import annotations

import re
from typing import Any

_HEADING_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
_SUBHEADING_RE = re.compile(r"^##\s+(.+)$", re.MULTILINE)
_FENCED_BLOCK_RE = re.compile(r"```([a-zA-Z0-9_-]*)\s*\n(.*?)```", re.DOTALL)
_KV_LINE_RE = re.compile(r"^([A-Za-z0-9 _/-]+):\s*(.+)$")
_BULLET_KV_RE = re.compile(r"^\*\s+([A-Za-z0-9_]+):\s*(.+)$")


def _extract_tables(text: str) -> list[list[dict[str, str]]]:
    lines = text.splitlines()
    tables: list[list[dict[str, str]]] = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("|") and line.endswith("|") and i + 1 < len(lines):
            sep = lines[i + 1].strip()
            if sep.startswith("|") and "-" in sep:
                headers = [cell.strip() for cell in line.strip("|").split("|")]
                rows: list[dict[str, str]] = []
                i += 2
                while i < len(lines):
                    row_line = lines[i].strip()
                    if not (row_line.startswith("|") and row_line.endswith("|")):
                        break
                    cells = [cell.strip() for cell in row_line.strip("|").split("|")]
                    if len(cells) < len(headers):
                        cells.extend([""] * (len(headers) - len(cells)))
                    row_dict = {headers[idx]: cells[idx] for idx in range(len(headers))}
                    rows.append(row_dict)
                    i += 1
                tables.append(rows)
                continue
        i += 1
    return tables


def _extract_code_blocks(text: str) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    blocks: list[dict[str, str]] = []
    for match in _FENCED_BLOCK_RE.finditer(text):
        lang = (match.group(1) or "text").strip().lower()
        content = match.group(2).strip()
        key = (lang, content)
        if content and key not in seen:
            seen.add(key)
            blocks.append({"language": lang, "content": content})
    return blocks


def _split_top_sections(markdown_text: str) -> dict[str, str]:
    matches = list(_HEADING_RE.finditer(markdown_text))
    sections: dict[str, str] = {}
    if matches and matches[0].start() > 0:
        preamble = markdown_text[: matches[0].start()].strip()
        if preamble:
            sections["Preamble"] = preamble
    for idx, match in enumerate(matches):
        title = match.group(1).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown_text)
        sections[title] = markdown_text[start:end].strip()
    return sections


def _find_section(sections: dict[str, str], keyword: str) -> str:
    kw = keyword.lower()
    for title, body in sections.items():
        if kw in title.lower():
            return body
    return ""


def parse_architecture_doc(markdown_text: str) -> dict[str, Any]:
    normalized = markdown_text.replace("\r\n", "\n").replace("\r", "\n")
    sections = _split_top_sections(normalized)

    exec_body = _find_section(sections, "executive summary")
    summary_lines: list[str] = []
    metadata: dict[str, str] = {}
    for line in exec_body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("|"):
            continue
        kv = _KV_LINE_RE.match(stripped)
        if kv and kv.group(1).lower() in {"chosen architectural style", "deployment topology"}:
            metadata[kv.group(1)] = kv.group(2)
        elif not summary_lines and not stripped.startswith("*"):
            summary_lines.append(stripped)

    overview_body = _find_section(sections, "architecture overview")
    components: list[dict[str, str]] = []
    for line in overview_body.splitlines():
        m = _BULLET_KV_RE.match(line.strip())
        if m:
            components.append({"name": m.group(1), "responsibility": m.group(2)})

    traceability_body = _find_section(sections, "traceability")
    traceability_tables = _extract_tables(traceability_body)
    traceability = traceability_tables[0] if traceability_tables else []

    risks_tables = _extract_tables(exec_body)
    risks = risks_tables[0] if len(risks_tables) >= 1 else []
    qa_mapping = risks_tables[1] if len(risks_tables) >= 2 else []

    assumptions_body = _find_section(sections, "open questions")
    assumptions: list[str] = []
    open_questions: list[str] = []
    for line in assumptions_body.splitlines():
        s = line.strip()
        if re.match(r"^A\d+:", s):
            assumptions.append(s)
        elif s.startswith("* "):
            open_questions.append(s[2:].strip())

    all_blocks = _extract_code_blocks(normalized)
    contracts: dict[str, list[str]] = {"openapi": [], "proto": [], "sql": [], "k8s": [], "csv": []}
    for block in all_blocks:
        lang = block["language"]
        content = block["content"]
        if lang in {"yml", "yaml"}:
            if "openapi:" in content:
                contracts["openapi"].append(content)
            elif "apiVersion:" in content:
                contracts["k8s"].append(content)
        elif lang == "proto":
            contracts["proto"].append(content)
        elif lang == "sql":
            contracts["sql"].append(content)
        elif lang == "csv":
            contracts["csv"].append(content)

    detailed_body = _find_section(sections, "detailed technical design")
    sub_components = [m.group(1).strip() for m in _SUBHEADING_RE.finditer(detailed_body)]

    return {
        "summary": " ".join(summary_lines),
        "architectural_style": metadata.get("Chosen architectural style", ""),
        "deployment_topology": metadata.get("Deployment topology", ""),
        "components": components,
        "detailed_components": sub_components,
        "risks": risks,
        "qa_mapping": qa_mapping,
        "traceability_matrix": traceability,
        "assumptions": assumptions,
        "open_questions": open_questions,
        "contracts_and_schemas": contracts,
        "section_titles": list(sections.keys()),
    }

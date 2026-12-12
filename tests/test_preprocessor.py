from __future__ import annotations

from pathlib import Path

import pytest

from arch_code_agent.preprocessor import (
    build_architecture_spec,
    parse_architecture_doc,
    parse_architecture_views,
    save_spec_json,
)

SAMPLE_DOC = """\
# A. Executive Summary
The Space Fractions system is an interactive sixth-grade fraction learning game.

Chosen architectural style: Microservices
Deployment topology: Desktop / Local

| Risk | Mitigation |
| --- | --- |
| 1. Data loss | Use SQLite persistence |

| ASR/NFR ID | Test Type |
| --- | --- |
| ASR-1 (data durability) | Unit testing |

# B. Traceability & Rationale
| Requirement ID | Short Text | Diagram(s) | Component(s) | Artifact filename(s) | Rationale |
| --- | --- | --- | --- | --- | --- |
| FR-1 | Play game | UseCaseDiagram | GameComponent | openapi.yaml | Allows users to play |

# C. Architecture Overview
* GameComponent: responsible for game logic and user interaction
* QuestionComponent: responsible for question management

# D. Detailed Technical Design
## GameComponent
```yml
openapi: 3.0.0
info:
  title: Space Fractions API
  version: 1.0.0
paths: {}
```
```proto
syntax = "proto3";
package spacefractions;
```
```sql
CREATE TABLE games (id INTEGER PRIMARY KEY);
```

# K. Open Questions & Assumptions
## Assumptions
A1: Single-player desktop session
* What difficulty levels are needed?
"""

SAMPLE_VIEWS = """\
## ScenarioView
1. UseCase — Scenario View: Use Case Diagram
```plantuml
@startuml UseCaseDiagram
actor EndUser as "End User"
usecase "Play Game" as (PlayGame)
EndUser -- (PlayGame)
@enduml
```

## LogicView
2. Class — Logic View: Class Diagram
```plantuml
@startuml ClassDiagram
class Game {
  - id: string
  - score: int
  + play(): void
}
class Question {
  - id: string
  + getPrompt(): string
}
Game --* Question
@enduml
```
4. State — Logic View: State Diagram
```plantuml
@startuml StateDiagram
state Playing
state Paused
state GameOver
[*] --> Playing
Playing --> Paused : pause()
Paused --> Playing : resume()
Playing --> GameOver : gameOver()
@enduml
```

## DevelopmentView
8. Package — Development View: Package Diagram
```plantuml
@startuml PackageDiagram
package Game {
  class Game
  class Question
}
@enduml
```
"""


def test_parse_architecture_doc_extracts_sections_and_dedups() -> None:
    parsed = parse_architecture_doc(SAMPLE_DOC)
    assert "Space Fractions" in parsed["summary"]
    assert parsed["architectural_style"] == "Microservices"
    assert len(parsed["components"]) == 2
    assert parsed["components"][0]["name"] == "GameComponent"
    assert len(parsed["traceability_matrix"]) == 1
    assert parsed["traceability_matrix"][0]["Requirement ID"] == "FR-1"
    assert len(parsed["contracts_and_schemas"]["openapi"]) == 1
    assert len(parsed["contracts_and_schemas"]["proto"]) == 1
    assert len(parsed["contracts_and_schemas"]["sql"]) == 1
    assert parsed["assumptions"] == ["A1: Single-player desktop session"]


def test_parse_architecture_views_parses_multiple_diagrams() -> None:
    parsed = parse_architecture_views(SAMPLE_VIEWS)
    assert parsed["diagram_count"] == 4
    assert "ScenarioView" in parsed["views"]
    assert "LogicView" in parsed["views"]
    class_diag = next(d for d in parsed["diagrams"] if d["kind"] == "class")
    class_names = [c["name"] for c in class_diag["parsed"]["classes"]]
    assert class_names == ["Game", "Question"]
    state_diag = next(d for d in parsed["diagrams"] if d["kind"] == "state")
    assert "Playing" in state_diag["parsed"]["states"]
    assert len(state_diag["parsed"]["transitions"]) == 4


def test_build_and_save_architecture_spec(tmp_path: Path) -> None:
    doc_file = tmp_path / "Architecture_Documentation.md"
    view_file = tmp_path / "Architecture_View.md"
    doc_file.write_text(SAMPLE_DOC, encoding="utf-8")
    view_file.write_text(SAMPLE_VIEWS, encoding="utf-8")

    spec = build_architecture_spec(doc_file, view_file)
    assert spec["system_overview"]["name"] == "Space Fractions"
    assert spec["diagram_count"] == 4
    assert len(spec["domain_classes"]) == 2
    assert "Playing" in spec["state_machine"]["states"]

    out_json = save_spec_json(spec, tmp_path / "out" / "spec.json")
    assert out_json.is_file()
    assert '"Space Fractions"' in out_json.read_text(encoding="utf-8")


@pytest.mark.skipif(
    not (Path("Task1/Architecture_Documentation.md").is_file() and Path("Task1/Architecture_View.md").is_file()),
    reason="Optional local Task1 files not present",
)
def test_optional_real_task1_files() -> None:
    spec = build_architecture_spec(
        Path("Task1/Architecture_Documentation.md"),
        Path("Task1/Architecture_View.md"),
    )
    assert spec["diagram_count"] == 13
    assert len(spec["domain_classes"]) == 4
    assert len(spec["contracts_and_schemas"]["openapi"]) == 1

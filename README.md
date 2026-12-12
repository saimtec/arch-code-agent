# ArchCodeAgent

ArchCodeAgent is a Windows desktop code agent built for `deepseek-v4-pro`. Given `Architecture_Documentation.md` and `Architecture_View.md`, it parses the architecture descriptions and PlantUML diagrams into a structured JSON spec, then drives a tool-calling loop to generate, syntax-check, unit-test, and UI-verify the **Space Fractions** desktop application under a `$1.00` token cap.

Demo Video: _(Add Unlisted YouTube link before final submission)_

## How It Works

The agent follows a straightforward Claude-Code-style read-reason-act loop (`ultraworkers/claw-code`, `Windy3f3f3f3f/how-claude-code-works`, `anthropics/claude-code`):

1. **Preprocessing (`src/arch_code_agent/preprocessor/`)**: Extracts system context, traceability tables, schemas, and all PlantUML diagrams into `docs/preprocessed_spec.json`.
2. **DeepSeek Client & Budget Guard (`src/arch_code_agent/api/`)**: Targets `https://api.deepseek.com` with `deepseek-v4-pro`, preserves `reasoning_content` across multi-turn tool calls, tracks cache-hit vs. cache-miss usage, and stops cleanly before total spend hits `$1.00`.
3. **Workspace-Scoped Tools (`src/arch_code_agent/tools/`)**: Exposes file tools (`list_dir`, `read_file`, `write_file`, `edit_file`, `search_files`) locked to the selected output directory, along with AST syntax verification, headless `unittest` execution, and Tkinter smoke/completeness verification (`verify_ui`).
4. **Agent Loop (`src/arch_code_agent/runtime/`)**: Keeps the system prompt and preprocessed specification fixed across turns so DeepSeek KV prefix caching kicks in automatically after turn 1.
5. **Desktop GUI (`src/arch_code_agent/gui/`)**: Built with CustomTkinter so users can enter a DeepSeek API key, choose the two `.md` files and output folder, watch live progress and spend, preview created files, run the generated tests, and launch the generated game directly.

## Project Structure

```text
src/arch_code_agent/
  config.py          DeepSeek defaults, pricing table, local UI preferences
  main.py            Desktop entrypoint and isolated test/script/UI runners
  preprocessor/      Markdown and PlantUML diagram parsers
  api/               DeepSeek API client and USD cost tracker
  tools/             Sandboxed file, AST syntax, unittest, and UI check tools
  runtime/           Path guard, system prompt, and main agent loop
  gui/               CustomTkinter window and live output widgets
scripts/
  build_exe.ps1      Packages standalone dist/ArchCodeAgent.exe
tests/               Unit tests for preprocessing, costing, tools, and agent loop
```

## Running the Standalone Executable (No Python Required)

1. Download `ArchCodeAgent.exe` from the repository's **Releases** page.
2. Double-click `ArchCodeAgent.exe`.
3. Paste your DeepSeek API key.
4. Select `Architecture_Documentation.md`, `Architecture_View.md`, and an empty output folder.
5. Click **Run Code Agent**. When it finishes, use **Run Generated Tests** or **Launch Generated Game** (or double-click `Launch_Space_Fractions.bat` inside your output folder).

## Building and Testing from Source

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

pytest -v

$env:PYTHONPATH = "src"
python -m arch_code_agent.main

.\scripts\build_exe.ps1
```

## Budget and Model Notes

- Model: `deepseek-v4-pro` (`https://api.deepseek.com`), configured with `reasoning_effort="low"` and `max_tokens=24576` so multi-file tool calls complete without truncation while keeping reasoning cost low.
- Typical end-to-end generation cost stays well under the `$1.00` limit (hard safety stop at `$0.95`).

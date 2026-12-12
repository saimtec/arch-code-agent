$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $ProjectRoot

try {
    $PyInstaller = Join-Path $ProjectRoot ".venv\Scripts\pyinstaller.exe"
    if (-not (Test-Path $PyInstaller)) {
        throw "PyInstaller not found at $PyInstaller. Install requirements first."
    }

    Write-Host "Building standalone ArchCodeAgent.exe..." -ForegroundColor Cyan

    & $PyInstaller `
        --noconfirm `
        --clean `
        --onefile `
        --windowed `
        --name "ArchCodeAgent" `
        --specpath "build" `
        --paths "src" `
        --collect-all "customtkinter" `
        --hidden-import "tkinter" `
        --hidden-import "tkinter.ttk" `
        --hidden-import "tkinter.messagebox" `
        --hidden-import "tkinter.filedialog" `
        --hidden-import "sqlite3" `
        --hidden-import "fractions" `
        --hidden-import "unittest" `
        --hidden-import "runpy" `
        "src\arch_code_agent\main.py"

    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }

    Write-Host "Build succeeded: dist\ArchCodeAgent.exe" -ForegroundColor Green
}
finally {
    Pop-Location
}

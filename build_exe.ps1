# Local OCR Studio の exe をビルドする (dist\LocalOCRStudio\LocalOCRStudio.exe)
# OCRモデル(OCRia-nano-1)は同梱しない。初回起動時にアプリから導入する。
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

& .\.venv\Scripts\pyinstaller.exe `
    --noconfirm --clean --onedir --windowed `
    --name LocalOCRStudio `
    --collect-binaries liteparse `
    --collect-submodules liteparse `
    --exclude-module onnxruntime `
    --exclude-module numpy `
    --exclude-module pymupdf `
    --exclude-module fitz `
    --exclude-module PIL `
    --exclude-module openpyxl `
    --exclude-module tkinter `
    --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtWebEngineWidgets `
    --distpath dist --workpath build --specpath build `
    local_ocr_studio\__main__.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$size = (Get-ChildItem -Recurse dist\LocalOCRStudio | Measure-Object Length -Sum).Sum / 1MB
"Built dist\LocalOCRStudio\LocalOCRStudio.exe ({0:N0} MB)" -f $size

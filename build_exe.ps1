# Local OCR Studio の exe をビルドする (dist\LocalOCRStudio\LocalOCRStudio.exe)
# OCRモデル(OCRia-nano-1)は同梱しない。初回起動時にアプリから導入する。
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# PyInstaller は進行状況を標準エラーに出すため、出力を拾うと Stop ではエラー扱いになる。成否は終了コードで見る
$ErrorActionPreference = "Continue"

& .\.venv\Scripts\pyinstaller.exe `
    --noconfirm --clean --onedir --windowed `
    --name LocalOCRStudio `
    --collect-binaries liteparse `
    --collect-submodules liteparse `
    --exclude-module pymupdf `
    --exclude-module fitz `
    --exclude-module tkinter `
    --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtWebEngineWidgets `
    --exclude-module PySide6.QtNetwork `
    --exclude-module PySide6.QtQml `
    --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.QtPdf `
    --exclude-module PySide6.QtOpenGL `
    --distpath dist --workpath build --specpath build `
    local_ocr_studio\__main__.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

# Qt プラグインが連れてくる、このアプリでは使わない部品を削る(約55MB)
$qt = "dist\LocalOCRStudio\_internal\PySide6"
$unused = @(
    "opengl32sw.dll",                     # ソフトウェア OpenGL(ウィジェットのみなので不要)
    "Qt6Quick.dll", "Qt6Qml.dll", "Qt6QmlModels.dll", "Qt6QmlMeta.dll", "Qt6QmlWorkerScript.dll",
    "Qt6VirtualKeyboard.dll", "Qt6Pdf.dll", "Qt6Network.dll", "Qt6OpenGL.dll",
    "plugins\platforminputcontexts", "plugins\tls", "plugins\networkinformation",
    "plugins\imageformats\qpdf.dll", "translations"
)
foreach ($u in $unused) {
    $p = Join-Path $qt $u
    if (Test-Path $p) { Remove-Item -Recurse -Force $p }
}

$size = (Get-ChildItem -Recurse dist\LocalOCRStudio | Measure-Object Length -Sum).Sum / 1MB
"Built dist\LocalOCRStudio\LocalOCRStudio.exe ({0:N0} MB)" -f $size

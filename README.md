# Local OCR Studio

OCRia-nano-1（LiteParse）を使い、PDF・画像・Office文書から文字と表を取り出すローカル専用のデスクトップアプリ。CPUだけで動き、ファイルを外部に送らない。

## 機能（Step 1）

- ドラッグ＆ドロップ（フォルダ可）またはファイル選択で追加、追加と同時に自動変換
- ページ画像のプレビュー（OCRしたページに印）
- 変換結果をプレビュー表示（表は表として表示）・Markdown編集
- Markdownコピー / テキストコピー（表はタブ区切りでExcelに貼れる）/ .md・.txt 保存
- 文字レイヤー付きPDFはOCRせず埋め込みテキストを使用
- パスワード付きPDF、Office文書（LibreOffice導入時）
- 初回起動時のOCRモデル導入（ライセンス要約の表示と同意、オフライン導入）

## 開発

```powershell
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.\.venv\Scripts\python.exe -m local_ocr_studio
.\.venv\Scripts\python.exe -m pytest
```

## exe ビルド

```powershell
.\build_exe.ps1
```

`dist\LocalOCRStudio\` フォルダごと配布する（約146MB、モデルは含まない）。

## 既知の制限

- 縦書きは読めない（Step 0 の検証で文字誤り率93%）
- 英語が多い行に混ざった日本語は崩れやすい
- `¥` を `4`/`羊` などに誤認識することがある、表の1桁の数字が抜けることがある

検証の詳細は [poc/RESULTS.md](poc/RESULTS.md)。

## ライセンス

OCRia-nano-1 モデルは OCRia-nano-1 Model License（改変版 Open RAIL-M）。個人利用・研究目的は無料。売上または資金調達が200万米ドルを超える組織での業務利用や、競合する文書解析サービスへの組み込みは不可。モデルの重みはこのリポジトリにもexeにも含めない。

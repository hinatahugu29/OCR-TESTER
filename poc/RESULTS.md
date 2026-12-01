# Step 0 検証結果（2026-12-01）

環境: Windows 11 / Python 3.12.10 (.venv) / liteparse 2.21.1 / ocria-nano 1.0.0（ONNX Runtime 1.31.1）

再現手順:

```powershell
.\.venv\Scripts\python.exe poc\make_samples.py   # テストPDF生成 → poc/samples/
.\.venv\Scripts\python.exe poc\evaluate.py       # 変換・CER計測 → output/poc/
```

## 1. 日本語精度（合成スキャンPDF、A4・200dpi、CER=文字誤り率）

| サンプル | CER | 時間/ページ | 所見 |
|---|---|---|---|
| 01 社内文書（明朝・横書き） | 1.5% | 0.29s | 「勤怠→勤意」、漢数字「一二」が消える |
| 02 請求書（表） | 6.0% | 0.31s | 表構造は完全に復元。`¥`が `4`/`羊`/`半` に化ける。数量列の1桁数字（3,2,5）が消える |
| 03 日英混在 | 18.6% | 0.29s | 英語が多い行は日本語部分が崩壊（ハングル等に化ける）。日本語主体の行は良好 |
| 04 縦書き | 93.3% | 0.64s | 実用不可 |
| 05 社内文書（強い劣化） | 2.7% | 0.49s | 劣化にはかなり強い |
| 06 文字レイヤー付きPDF | 0.0% | 0.13s | OCRを通らず埋め込みテキストを使用 |

- 出力に康熙部首（例: `⽤` U+2F64）が混じる → アプリ側で NFKC 正規化が必須。
- `is_complex()` は スキャン=`needs_ocr=True / reasons=['scanned']`、文字レイヤー付き=`False` を正しく判定。
- 初回のモデル読み込み込みで約1秒、以降1ページ0.3秒前後（CPU）。

## 2. exe 化（PyInstaller 6, --onedir）

```powershell
.\.venv\Scripts\pyinstaller.exe --noconfirm --onedir --name exe_smoke --collect-binaries liteparse --collect-submodules liteparse --distpath dist --workpath build --specpath build poc\exe_smoke.py
```

- **動作OK**。サイズ 約46MB（モデル別）。プロセスプール（`pool_size`）も動作。
- プールは `sys.executable -m liteparse._pool` で子プロセスを起動するため、exe では
  引数 `-m liteparse._pool` を受けたら worker として振る舞う分岐が必要（`exe_smoke.py` 参照）。
- exe では `PYTHONIOENCODING` が効かず cp932 で print が落ちる → `sys.stdout.reconfigure(encoding="utf-8")`。
- モデル未導入時は `ParseError: ocria-nano models not found ...`。`models.list()` が空なら初回ダウンロード画面を出す。

## 3. ライセンス（モデル同梱の LICENSE を確認）

- 個人利用・研究目的は無料。
- それ以外は「前年売上 $2M 超」または「資金調達 $2M 超」の組織では不可。
- 文書解析/OCR で LlamaParse 等と競合する製品・サービスへの組み込みは規模に関係なく不可（研究目的を除く）。
- 重みの再配布は可能だが、LICENSE の同梱・利用制限の継承・帰属表示が条件。
- → exe には重みを同梱せず、初回起動時に `models.pull()` で取得（その場でライセンス表示）する方針。

"""フォルダ内の文書をアプリと同じエンジンで変換し、統計と結果を output/<名前>/ に出す。

usage: python poc/analyze_folder.py <folder>
実データを扱うため、出力先は .gitignore 済みの output/ に限る。
"""
import sys
import time
from pathlib import Path

from liteparse import LiteParse

from local_ocr_studio.engine import ConvertOptions, Engine, is_supported

ROOT = Path(__file__).resolve().parent.parent


def main(folder: Path) -> None:
    out = ROOT / "output" / folder.name
    out.mkdir(parents=True, exist_ok=True)
    engine = Engine()
    probe = LiteParse(ocr_enabled=False, quiet=True)
    renderer = LiteParse(ocr_enabled=False, dpi=110, quiet=True)
    print(f"{'file':52} {'p':>3} {'ocr':>4} {'time':>6} {'tbl':>4} {'low':>4} {'fix':>4}  reasons")
    for f in sorted(p for p in folder.iterdir() if is_supported(p)):
        stats = probe.is_complex(str(f))
        t0 = time.perf_counter()
        r = engine.convert(f, ConvertOptions(keep_headers_footers=True))
        el = time.perf_counter() - t0
        low = sum(1 for p in r.pages for ln in p.low_confidence if not ln.resolved)
        reasons = sorted({x for s in stats for x in s.reasons})
        print(f"{f.name[:52]:52} {r.total_pages:3d} {len(r.ocr_pages):4d} {el:5.1f}s {len(r.tables):4d} "
              f"{low:4d} {len(r.corrections):4d}  {','.join(reasons)}")
        (out / f"{f.stem}.md").write_text(r.markdown, encoding="utf-8")
        for s in renderer.screenshot(str(f)):
            (out / f"{f.stem}_p{s.page_num}.png").write_bytes(s.image_bytes)
        no_ocr = LiteParse(ocr_enabled=False, output_format="markdown", keep_headers_footers=True, quiet=True)
        (out / f"{f.stem}.textlayer.md").write_text(no_ocr.parse(str(f)).text, encoding="utf-8")
    print(f"\noutput: {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

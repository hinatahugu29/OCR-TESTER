"""Step 0: PyInstaller で exe 化したときに LiteParse + OCRia-nano-1 が動くか確かめる。

usage: exe_smoke.exe <pdf> [--pool]
"""
import sys
import time


def _dispatch_pool_worker() -> bool:
    # LiteParse のプロセスプールは `sys.executable -m liteparse._pool` で子を起動する。
    # exe では sys.executable が自分自身になるので、その引数を受けたら worker として動く。
    if sys.argv[1:3] == ["-m", "liteparse._pool"]:
        import runpy

        sys.argv = [sys.argv[0]] + sys.argv[3:]
        runpy.run_module("liteparse._pool", run_name="__main__")
        return True
    return False


def main() -> None:
    from liteparse import LiteParse, models

    sys.stdout.reconfigure(encoding="utf-8")

    print("models:", [(m.name, m.version, m.complete) for m in models.list()])
    pdf = sys.argv[1]
    kwargs = dict(ocr_backend="ocria-nano", output_format="markdown", quiet=True)
    if "--pool" in sys.argv:
        kwargs.update(pool_size=2, parse_timeout=60)
    t0 = time.perf_counter()
    with LiteParse(**kwargs) as parser:
        text = parser.parse(pdf).text
    print(f"OK {time.perf_counter() - t0:.2f}s, {len(text)} chars")
    print(text[:300])


if __name__ == "__main__":
    if not _dispatch_pool_worker():
        main()

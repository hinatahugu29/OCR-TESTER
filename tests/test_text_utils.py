from local_ocr_studio.text_utils import markdown_to_plain, normalize_radicals


def test_normalize_radicals_only_touches_radicals():
    assert normalize_radicals("ご利⽤いただけません") == "ご利用いただけません"
    # 全角記号・全角英数は変えない(NFKC全体適用との違い)
    assert normalize_radicals("停止期間：（火）ＡＢＣ１") == "停止期間：（火）ＡＢＣ１"


def test_markdown_to_plain_table_and_heading():
    md = "# 御請求書\n\n| 品名 | 数量 |\n|---|---|\n| りんご | 3 |\n| a\\\\b |  |"
    assert markdown_to_plain(md) == "御請求書\n\n品名\t数量\nりんご\t3\na\\b\t"


def test_markdown_to_plain_keeps_normal_text():
    assert markdown_to_plain("本文です。\n- 箇条書き") == "本文です。\n- 箇条書き"

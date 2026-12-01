from pathlib import Path

import pytest

from local_ocr_studio.engine import model_installed

SAMPLES = Path(__file__).resolve().parent.parent / "poc" / "samples"

requires_model = pytest.mark.skipif(not model_installed(), reason="ocria-nano モデル未導入")


@pytest.fixture
def samples() -> Path:
    if not SAMPLES.exists():
        pytest.skip("poc/make_samples.py でサンプルを生成してください")
    return SAMPLES

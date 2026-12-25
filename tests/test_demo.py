"""The demo page: its numbers must come from the real engine, and it must not promise what it cannot show."""

import base64
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from random import Random

import numpy as np
import pytest

from trustnet.similarity import _keyword_matrix

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "demo"))
import build  # noqa: E402
import engine  # noqa: E402
import standins  # noqa: E402


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    return build.build(tmp_path_factory.mktemp("demo")).read_text(encoding="utf-8")


def _embedded(page, name):
    return re.search(rf'<script type="[^"]+" id="{name}">(.*?)</script>', page, re.DOTALL).group(1)


def test_small_word_comparison_equals_scikit_learn():
    rng = Random(5)
    words = ["a", "Fix", "fix", "typo", "README", "über", "naïve", "x1", "don't", "3.14", "link_to", "ファイル"]
    for _ in range(40):
        texts = [" ".join(rng.choices(words, k=rng.randint(0, 12))) for _ in range(rng.randint(2, 15))] + ["fix"]
        ours = standins.cosine_similarity(standins.TfidfVectorizer(r"(?u)\b\w+\b").fit_transform(texts))
        assert np.allclose(ours, _keyword_matrix(texts), atol=1e-12)


def test_no_words_at_all_is_reported_like_scikit_learn():
    with pytest.raises(ValueError, match="empty vocabulary"):
        standins.TfidfVectorizer(r"(?u)\b\w+\b").fit_transform(["", "..."])


def test_presets_show_wins_and_losses():
    results = {p["id"]: p["result"] for p in engine.everything()["presets"]}
    for name in ("burst", "hidden", "link"):
        assert results[name]["caught"] == results[name]["sent"] > 0 and not results[name]["missed"]
    for name in ("slow", "bought"):  # known weaknesses stay on the page
        assert results[name]["caught"] == 0 and results[name]["missed"]
    assert results["typos"]["caught"] == 0
    assert results["workshop"]["caught"] == 25  # a known mistake, shown as one
    assert all(r["wrong"] == 0 for r in results.values())


@pytest.mark.parametrize("change", [{"disguise": d} for d in ("same", "hidden", "letters", "noise", "link", "reworded", "unique")]
                         + [{"projects": 3}, {"accounts": 1, "each": 1}, {"accounts": 2, "each": 10, "hours": 240}, {"message": ""}])
def test_every_setting_gives_a_verdict_with_a_reason(change):
    r = engine.spam(change)
    assert 0 <= r["caught"] <= r["sent"] and r["wrong"] == 0
    assert r["evidence"] if r["caught"] == r["sent"] else r["missed"]
    assert all(0 <= pr["row"] < r["rows"] for pr in r["prs"]) and len(r["prs"]) == r["sent"] + r["others"]


def test_settings_from_the_page_are_kept_in_range():
    r = engine.spam({"accounts": 10**9, "each": -5, "projects": "7", "message": "x" * 10**6})
    assert r["sent"] == engine.LIMITS["accounts"][1]
    assert len({pr["project"] for pr in r["prs"] if pr["sent"]}) == 7


def test_trust_answers():
    assert [a["decision"] for a in engine.trust(["vouch", "denounce"])["answers"]] == ["ACCEPT", "HOLD", "PROVISIONAL"]
    # Ten made-up projects sway a vote count, but none of the three viewers, even with a way in through tiny-plugin.
    for claims, votes in ((["fake-vouch"], "ACCEPT"), (["fake-vouch", "infiltrate"], "ACCEPT"), (["fake-denounce"], "HOLD")):
        result = engine.trust(claims)
        assert result["votes"] == votes and {a["decision"] for a in result["answers"]} == {"PROVISIONAL"}


def test_page_holds_ready_results_for_every_combination(page):
    assert "__DATA__" not in page and "__CODE__" not in page
    data = json.loads(_embedded(page, "data"))
    assert data == json.loads(json.dumps(engine.everything()))
    assert len(data["trust"]) == 2 ** len(data["claims"])


def test_packed_code_runs_without_the_big_libraries(page, tmp_path):
    """What the browser does: unpack, install the stand-ins, ask. The answer equals the one from the full libraries."""
    zipfile.ZipFile(io.BytesIO(base64.b64decode(_embedded(page, "code")))).extractall(tmp_path)
    script = ("import sys; sys.path.insert(0, '.'); import standins; standins.install(); import engine; "
              "assert 'scipy' not in sys.modules; print(engine.answer(sys.argv[1]))")
    for request in ({"disguise": "hidden"}, {"hours": 48, "disguise": "link"}, {"old": True}):
        run = subprocess.run([sys.executable, "-c", script, json.dumps(request)], cwd=tmp_path, capture_output=True, text=True, check=True)
        assert json.loads(run.stdout) == json.loads(json.dumps(engine.spam(request)))

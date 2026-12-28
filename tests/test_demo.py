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


def test_story_shows_wins_and_losses():
    """The words around each step are fixed text in page.html, so the numbers behind them must not drift."""
    results = {p["id"]: p["result"] for p in engine.everything()["presets"]}
    for name in ("burst", "hidden", "link"):
        r = results[name]
        assert (r["caught"], r["sent"], r["hit"], r["accounts"], r["missed"]) == (40, 40, 25, 20, "")
    assert results["slow"]["caught"] == 0 and results["slow"]["missed"]  # a known weakness stays on the page
    assert results["workshop"]["caught"] == results["workshop"]["sent"] == 25  # a known mistake, shown as one
    assert all(r["wrong"] == 0 and len(r["examples"]) == 2 for r in results.values())
    assert len({x["body"] for x in results["link"]["examples"]}) == 2


@pytest.mark.parametrize("change", [{"disguise": d} for d in ("same", "hidden", "letters", "noise", "link", "reworded", "unique")]
                         + [{"projects": 3}, {"accounts": 1, "each": 1}, {"accounts": 2, "each": 10, "hours": 240}, {"message": ""}])
def test_every_setting_gives_a_verdict_with_a_reason(change):
    r = engine.spam(change)
    assert 0 <= r["caught"] <= r["sent"] and r["wrong"] == 0
    assert r["evidence"] if r["caught"] == r["sent"] else r["missed"]
    assert all(0 <= pr["row"] < len(r["projects"]) for pr in r["prs"]) and len(r["prs"]) == r["sent"] + r["others"]


def test_settings_from_the_page_are_kept_in_range():
    r = engine.spam({"accounts": 10**9, "each": -5, "projects": "7", "message": "x" * 10**6})
    assert r["sent"] == engine.LIMITS["accounts"][1]
    assert len({pr["row"] for pr in r["prs"] if pr["sent"]}) == r["hit"] == 7


def test_evidence_is_in_plain_words():
    for disguise in ("same", "link", "noise", "unique"):
        for line in engine.spam({"disguise": disguise, "accounts": 4, "each": 10})["evidence"]:
            assert not re.search(r"PRs|similarity|embedding|policy|>=", line), line


def test_trust_answers():
    start = engine.trust(["vouch", "denounce"])["answers"]
    assert start == {"web-framework": "ACCEPT", "image-tools": "HOLD", "new-project": "PROVISIONAL"}
    # The page says that the fake projects never change an answer, whatever the others say.
    for others in ([], ["vouch"], ["denounce"], ["vouch", "denounce"]):
        for fakes in ("fake-vouch", "fake-denounce"):
            assert engine.trust([*others, fakes])["answers"] == engine.trust(others)["answers"]
    assert engine.trust(["denounce", "fake-vouch"])["votes"] == "ACCEPT" and engine.trust(["vouch", "fake-denounce"])["votes"] == "HOLD"


def test_page_holds_ready_results_for_every_combination(page):
    assert "__DATA__" not in page and "__CODE__" not in page
    data = json.loads(_embedded(page, "data"))
    assert data == json.loads(json.dumps(engine.everything()))
    assert len(data["trust"]) == 2 ** len(engine.CLAIMS)


def test_packed_code_runs_without_the_big_libraries(page, tmp_path):
    """What the browser does: unpack, install the stand-ins, ask. The answer equals the one from the full libraries."""
    zipfile.ZipFile(io.BytesIO(base64.b64decode(_embedded(page, "code")))).extractall(tmp_path)
    script = ("import sys; sys.path.insert(0, '.'); import standins; standins.install(); import engine; "
              "assert 'scipy' not in sys.modules; print(engine.answer(sys.argv[1]))")
    for request in ({"disguise": "hidden"}, {"hours": 48, "disguise": "link"}, {"old": True}):
        run = subprocess.run([sys.executable, "-c", script, json.dumps(request)], cwd=tmp_path, capture_output=True, text=True, check=True)
        assert json.loads(run.stdout) == json.loads(json.dumps(engine.spam(request)))

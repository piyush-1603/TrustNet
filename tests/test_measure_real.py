"""The real-data script on a tiny made-up download: no internet, no real names."""
import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "measure_real.py"
spec = importlib.util.spec_from_file_location("measure_real", SCRIPT)
measure_real = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure_real)


def row(i, uid, assoc="NONE", utype="User"):
    return {"n": i, "repo": f"Org{i}/App", "login": f"Person{uid}", "uid": uid, "utype": utype, "assoc": assoc,
            "at": f"2026-10-03T0{i % 6}:00:00Z", "title": "Improve the documentation", "body": "Please merge this great change"}


def test_only_totals_are_printed_and_new_accounts_are_recognised(tmp_path, capsys):
    rows = [row(i, 2000 + i) for i in range(9)] + [row(20, 5), row(21, 2100, assoc="MEMBER"), row(22, 2101, utype="Bot")]
    (tmp_path / "prs.jsonl").write_text("\n".join(map(json.dumps, rows)))
    (tmp_path / "calib.json").write_text(json.dumps({"1": "2010-01-01T00:00:00Z", "1000": "2026-09-20T00:00:00Z", "3000": "2026-10-02T00:00:00Z"}))
    measure_real.measure(tmp_path)
    out = capsys.readouterr().out
    assert "read           12" in out and "insiders and apps       2" in out
    assert "flagged                      9 PRs in 1 campaigns (9 of 9 by new accounts)" in out
    assert "person" not in out.lower() and "org" not in out.lower()


def test_account_age_is_read_off_between_dated_accounts():
    estimate = measure_real.created_from_id({"100": "2026-01-01T00:00:00Z", "200": "2026-01-11T00:00:00Z"})
    assert str(estimate(150))[:10] == "2026-01-06" and str(estimate(210))[:10] == "2026-01-12"

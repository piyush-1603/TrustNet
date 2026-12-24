import json

import pytest
from trust_helpers import NOW, denounce, network, project as plain_project

from trustnet.advisory import FORMAT, build_advisory, load_advisory, new_key, sign, write_private_key
from trustnet.models import Campaign, PR
from trustnet.trust import evaluate_author, evaluate_pr


PRIVATE, PUBLIC = new_key()


def project(pid, **kwargs):
    """Every project here publishes the same public key, so a test can sign as any of them."""
    made = plain_project(pid, **kwargs)
    made.public_key = PUBLIC
    return made


def campaign(flagged=True, authors=("bot-1", "bot-2")):
    return Campaign(id="c-1", pr_ids=["pr-1", "pr-2"], projects=["P", "Q"], authors=list(authors), score=0.9,
                    flagged=flagged, evidence=["2 PRs"], embedding_used=True)


def advisory(issuer="ISSUER", authors=("bot-1",), issued_at="2026-10-31T11:00:00+00:00", key=PRIVATE):
    return sign({"format": FORMAT, "issuer": issuer, "issued_at": issued_at,
                 "campaigns": [{"id": "c-1", "authors": list(authors)}]}, key)


# --- the file ------------------------------------------------------------------------------------

def test_build_lists_only_flagged_campaigns_and_no_pr_text():
    adv = build_advisory("proj-01", [campaign(), campaign(flagged=False)], "abc123", now=NOW)
    assert adv["format"] == FORMAT and adv["issuer"] == "proj-01" and adv["policy_hash"] == "abc123"
    assert len(adv["campaigns"]) == 1 and adv["campaigns"][0]["authors"] == ["bot-1", "bot-2"]
    assert set(adv["campaigns"][0]) == {"id", "kind", "authors", "pr_ids", "projects", "score", "evidence", "embedding_used"}


def test_round_trip_through_a_file(tmp_path):
    path = tmp_path / "adv.json"
    path.write_text(json.dumps(build_advisory("proj-01", [campaign()], "abc123", now=NOW)))
    assert load_advisory(path)["campaigns"][0]["id"] == "c-1"


@pytest.mark.parametrize("bad, message", [
    ("{", "cannot read advisory"),
    (json.dumps({"format": "other", "issuer": "x", "campaigns": []}), "not a trustnet-advisory/1 file"),
    (json.dumps({"format": FORMAT, "issuer": "", "campaigns": []}), "'issuer'"),
    (json.dumps({"format": FORMAT, "issuer": "x", "campaigns": "no"}), "'campaigns' must be a list"),
    (json.dumps({"format": FORMAT, "issuer": "x", "campaigns": [{"id": "c", "authors": [1]}]}), r"campaigns\[0\]"),
    (json.dumps({"format": FORMAT, "issuer": "x", "campaigns": []}), "'issued_at'"),
    (json.dumps({"format": FORMAT, "issuer": "x", "campaigns": [], "issued_at": "2999-01-01T00:00:00Z"}), "in the future"),
])
def test_load_rejects_malformed_files(tmp_path, bad, message):
    path = tmp_path / "adv.json"
    path.write_text(bad)
    with pytest.raises(ValueError, match=message):
        load_advisory(path)


# --- how the engine uses it ------------------------------------------------------------------------

def test_an_advisory_from_a_trusted_project_holds_the_listed_author():
    net = network(project("V", trusts={"ISSUER": 0.9}), project("ISSUER"))
    d = evaluate_author(net, "V", "bot-1", now=NOW, advisories=[advisory()])
    assert d.decision == "HOLD" and d.in_campaign
    assert "listed in campaign advisory c-1 from ISSUER (trust 0.90" in " ".join(d.reasons)
    assert ["V", "ISSUER"] in d.paths


def test_an_advisory_from_an_untrusted_project_is_ignored():
    net = network(project("V"), project("ISSUER"))
    d = evaluate_author(net, "V", "bot-1", now=NOW, advisories=[advisory()])
    assert d.decision == "PROVISIONAL" and not d.in_campaign
    assert d.ignored == ["ignored: advisory from ISSUER (source not trusted)"]


def test_an_advisory_does_not_touch_authors_it_does_not_list():
    net = network(project("V", trusts={"ISSUER": 1}, vouches=["alice"]), project("ISSUER"))
    d = evaluate_author(net, "V", "alice", now=NOW, advisories=[advisory()])
    assert d.decision == "ACCEPT" and d.ignored == []


def test_a_far_away_issuer_is_trusted_less_and_can_fall_below_the_cutoff():
    net = network(project("V", trusts={"A": 0.5}), project("A", trusts={"ISSUER": 0.5}), project("ISSUER"))
    assert evaluate_author(net, "V", "bot-1", now=NOW, advisories=[advisory()]).decision == "PROVISIONAL"  # 0.15


def test_evaluate_pr_passes_advisories_through():
    net = network(project("V", trusts={"ISSUER": 1}), project("ISSUER"))
    pr = PR(id="pr-9", project="V", author="bot-1", created_at="2026-10-31T10:00:00Z", title="t", body="b", diff_text="d")
    assert evaluate_pr(net, "V", pr, [], advisories=[advisory()]).decision == "HOLD"
    assert evaluate_pr(net, "V", pr, []).decision == "PROVISIONAL"


def test_an_advisory_from_a_trusted_project_also_discounts_projects_that_vouched_for_listed_accounts():
    net = network(project("V", trusts={"ISSUER": 1, "P": 1}), project("ISSUER"), project("P", vouches=["alice", "bot-1"]))
    d = evaluate_author(net, "V", "alice", now=NOW, advisories=[advisory()])
    assert d.belief == pytest.approx(0.4) and "discounted: P" in d.ignored[0]
    far = network(project("V", trusts={"P": 1}), project("ISSUER"), project("P", vouches=["alice", "bot-1"]))
    assert evaluate_author(far, "V", "alice", now=NOW, advisories=[advisory()]).belief == pytest.approx(0.8)


# --- forged, changed, stale and weak advisories ------------------------------------------------------

def decide(adv, trust=0.9, **viewer):
    net = network(project("V", trusts={"ISSUER": trust}, **viewer), project("ISSUER"))
    return evaluate_author(net, "V", "bot-1", now=NOW, advisories=[adv])


def test_a_forged_advisory_cannot_hold_anyone():
    attacker_key = new_key()[0]
    unsigned = {k: v for k, v in advisory().items() if k != "signature"}
    changed = {**advisory(authors=("someone",)), "campaigns": advisory()["campaigns"]}
    for adv, why in ((unsigned, "not signed"), (advisory(key=attacker_key), "does not match"),
                     (changed, "does not match"), ({**advisory(), "signature": "zz"}, "does not match"),
                     ({**advisory(), "signature": 7}, "does not match")):
        d = decide(adv)
        assert d.decision == "PROVISIONAL" and why in d.ignored[0]


def test_an_issuer_without_a_public_key_is_ignored():
    net = network(project("V", trusts={"ISSUER": 1}), plain_project("ISSUER"))
    d = evaluate_author(net, "V", "bot-1", now=NOW, advisories=[advisory()])
    assert d.decision == "PROVISIONAL" and "no public key" in d.ignored[0]


def test_an_old_advisory_expires():
    assert decide(advisory(issued_at="2026-10-02T12:00:00Z")).decision == "HOLD"
    old = decide(advisory(issued_at="2026-09-30T12:00:00Z"))
    assert old.decision == "PROVISIONAL" and "older than 30 days" in old.ignored[0]


def test_a_weakly_trusted_issuer_cannot_hold_or_override_a_strong_vouch():
    assert decide(advisory(), trust=0.3).decision == "PROVISIONAL"
    assert decide(advisory(), trust=0.9, vouches=["bot-1"]).decision == "ACCEPT"  # belief 0.80 beats 0.72


def test_an_advisory_and_a_denounce_from_one_project_count_once():
    net = network(project("V", trusts={"ISSUER": 0.6}), project("ISSUER", denounces=[denounce("bot-1")]))
    assert evaluate_author(net, "V", "bot-1", now=NOW, advisories=[advisory(), advisory()]).disbelief == pytest.approx(0.48)


def test_the_private_key_is_owner_only_and_never_overwritten(tmp_path):
    path = tmp_path / "p.key"
    write_private_key(path, PRIVATE)
    assert path.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        write_private_key(path, PRIVATE)

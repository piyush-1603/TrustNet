"""Attacks that used to work against TrustNet. Each test is one attack, and it must stay beaten."""
import json
import time
from copy import deepcopy
from datetime import timedelta

import pytest
from trust_helpers import EVIDENCE, NOW, denounce, network, project

from trustnet import benchmark
from trustnet.campaigns import detect
from trustnet.loaders import load_network, load_policy, parse_json, parse_project
from trustnet.models import PR, Account, Denounce, Network, Vouch, is_link, parse_time
from trustnet.simulate import generate, write_network
from trustnet.trust import evaluate_author, evaluate_pr, trust_map

BASE, LABELS = generate(30, 42)
SPAM = set(LABELS["campaign_pr_ids"])


@pytest.fixture
def net():
    return deepcopy(BASE)


def spam(net):
    return [pr for pr in net.prs if pr.id in SPAM]


def found(net):
    flagged = {pr_id for c in detect(net, False) if c.flagged for pr_id in c.pr_ids}
    assert not {pr.id for pr in net.prs if pr.id in flagged and pr.author in LABELS["newcomer_handles"]}
    return len(flagged & SPAM)


# --- hiding a campaign -------------------------------------------------------------------------------

def test_one_old_copy_does_not_hide_a_campaign(net):
    before = found(net)
    decoy = deepcopy(spam(net)[0])
    decoy.id, decoy.created_at = "decoy", parse_time(decoy.created_at) - timedelta(hours=24)
    net.prs.append(decoy)
    assert found(net) >= before >= 30


@pytest.mark.parametrize("gap_minutes", [15, 60])  # about 10 hours, and about 38 hours
def test_spreading_a_campaign_out_does_not_hide_it(net, gap_minutes):
    start = parse_time(spam(net)[0].created_at)
    for i, pr in enumerate(spam(net)):
        pr.created_at = start + timedelta(minutes=gap_minutes * i)
    assert found(net) >= 30


def test_mixing_in_aged_accounts_does_not_hide_a_campaign(net):
    for i, pr in enumerate(spam(net)[:15]):
        copy = deepcopy(pr)
        copy.id, copy.author = f"aged-{i}", f"aged-{i}"
        net.accounts[copy.author] = Account(copy.author, "2020-01-01T00:00:00Z")
        net.prs.append(copy)
    assert found(net) >= 30


# --- escaping or inventing a denounce ------------------------------------------------------------------

def test_changing_the_case_of_a_handle_does_not_escape_a_denounce():
    net = network(project("V", denounces=[denounce("BadGuy")]))
    assert evaluate_author(net, "V", "badguy", now=NOW).decision == "HOLD"


def test_a_denounce_dated_in_the_future_does_not_count_yet():
    later = Denounce("alice", "spam", "https://example.test/e", date="2027-01-01T00:00:00Z")
    d = evaluate_author(network(project("V", denounces=[later])), "V", "alice", now=NOW)
    assert d.decision == "PROVISIONAL" and "dated after" in d.ignored[0]


def test_an_unknown_viewer_is_an_error():
    with pytest.raises(ValueError, match="unknown project"):
        evaluate_author(network(project("V")), "typo", "alice", now=NOW)


# --- hostile input files -------------------------------------------------------------------------------

def edited(tmp_path, file, change):
    write_network(BASE, LABELS, tmp_path)
    data = json.loads((tmp_path / file).read_text())
    change(data)
    (tmp_path / file).write_text(json.dumps(data))
    return tmp_path


@pytest.mark.parametrize("field, value, message", [
    ("title", 5, "'title' must be a string"),
    ("body", ["x"], "'body' must be a string"),
    ("author", "bob\x1b[2K[ACCEPT]", "control characters"),
])
def test_bad_pr_fields_are_rejected_by_name(tmp_path, field, value, message):
    with pytest.raises(ValueError, match=message):
        load_network(edited(tmp_path, "prs.json", lambda prs: prs[0].update({field: value})))


def test_two_accounts_that_differ_only_in_case_are_rejected(tmp_path):
    def add(accounts):
        accounts.append({**accounts[0], "handle": accounts[0]["handle"].upper()})
    with pytest.raises(ValueError, match="duplicate handle"):
        load_network(edited(tmp_path, "accounts.json", add))


def test_a_time_without_a_zone_does_not_crash_the_detector(tmp_path):
    loaded = load_network(edited(tmp_path, "prs.json", lambda prs: prs[0].update(created_at="2026-10-31T10:00:00")))
    detect(loaded, False)


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_a_policy_with_nan_is_rejected(tmp_path, value):
    policy = deepcopy(load_policy()[0])
    policy["decision"]["accept_threshold"] = value
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(policy))
    with pytest.raises(ValueError, match="accept_threshold"):
        load_policy(path)


# --- framing an honest newcomer --------------------------------------------------------------------------

def test_copying_a_vouched_newcomers_pr_does_not_get_them_held(net):
    victim = next(pr for pr in net.prs if pr.author in LABELS["newcomer_handles"])
    for i in range(9):
        copy = deepcopy(victim)
        copy.id, copy.author, copy.project = f"copy-{i}", f"sock-{i}", f"proj-{i + 2:02}"
        net.accounts[copy.author] = Account(copy.author, victim.created_at)
        net.prs.append(copy)
    net.projects["proj-01"].vouches.extend(project("x", vouches=[victim.author]).vouches)
    d = evaluate_pr(net, "proj-01", victim, detect(net, False))
    assert d.in_campaign and d.decision == "PROVISIONAL"


@pytest.mark.parametrize("project_file, message", [
    ('{"id": "a", "trusts": [{"project": "b", "weight": 1%s}]}' % ("0" * 400), "from 0 to 1"),
    ('{"id": "a", "vouches": [{"handle": "b", "date": "0001-01-01T00:00:00+23:59"}]}', "out of range"),
    ('{"id": "a", "name": ["x"]}', "'name' must be"),
    ('{"id": "a", "name": "\\u001b[2J"}', "control characters"),
    ("[" * 200_000, "nested too deeply"),
])
def test_a_hostile_project_file_is_a_clean_error_and_not_a_crash(project_file, message):
    with pytest.raises(ValueError, match=message):
        parse_project(parse_json(project_file), "a.json")


def test_a_policy_that_is_not_an_object_is_a_clean_error(tmp_path):
    (tmp_path / "policy.json").write_text("[]")
    with pytest.raises(ValueError, match="must be an object"):
        load_policy(tmp_path / "policy.json")


# --- who may speak, and how loudly ---------------------------------------------------------------------

def test_no_number_of_vouches_overrules_the_viewers_own_denounce():
    net = network(project("V", trusts={"A": 1, "B": 1, "C": 1}, denounces=[denounce("x")]),
                  *[project(p, vouches=["x"]) for p in "ABC"])
    d = evaluate_author(net, "V", "x", now=NOW)
    assert d.decision == "HOLD" and d.belief > d.disbelief and "itself denounced" in d.reasons[-1]


def both(vouch_date, denounce_date):
    p = project("V")
    p.vouches, p.denounces = [Vouch("x", vouch_date)], [Denounce("x", "spam", EVIDENCE, date=denounce_date)]
    return evaluate_author(network(p), "V", "x", now=NOW)


def test_when_a_project_changed_its_mind_only_the_newer_record_counts():
    old, new = "2026-01-01T00:00:00Z", "2026-06-01T00:00:00Z"
    assert (both(old, new).decision, both(old, new).belief) == ("HOLD", 0)
    assert (both(new, old).decision, both(new, old).disbelief) == ("ACCEPT", 0)
    assert both(None, old).decision == both(new, None).decision == both(old, old).decision == "HOLD"  # cannot tell


def echo(weight, puppets, **records):
    """V trusts M a little; M invents `puppets` projects that repeat what it says."""
    names = [f"m{i}" for i in range(puppets)]
    return network(project("V", trusts={"M": weight}), project("M", trusts=dict.fromkeys(names, 1.0), **records),
                   *[project(name, **records) for name in names])


def test_invented_projects_do_not_make_a_weakly_trusted_one_louder():
    for records, value in (({"vouches": ["x"]}, "belief"), ({"denounces": [denounce("x")]}, "disbelief")):
        alone = evaluate_author(echo(0.45, 0, **records), "V", "x", now=NOW)
        crowd = evaluate_author(echo(0.45, 9, **records), "V", "x", now=NOW)
        assert alone.decision == crowd.decision == "PROVISIONAL"
        assert getattr(crowd, value) == pytest.approx(getattr(alone, value)) == pytest.approx(0.36)
        assert any(line.startswith("capped: everything known through M") for line in crowd.ignored)


def test_a_project_cannot_dodge_the_penalty_for_vouching_for_spam_with_invented_projects():
    for puppets in (0, 9):
        net = echo(1.0, puppets, vouches=["x"])
        net.projects["M"].vouches.append(Vouch("bot", None))
        d = evaluate_author(net, "V", "x", now=NOW, flagged_handles={"bot"})
        assert d.belief == pytest.approx(0.4) and d.decision == "PROVISIONAL"


def test_projects_the_viewer_chose_itself_still_add_up():
    net = network(project("V", trusts={"A": 0.45, "B": 0.45}), project("A", vouches=["x"]), project("B", vouches=["x"]))
    d = evaluate_author(net, "V", "x", now=NOW)
    assert d.belief == pytest.approx(1 - 0.64 ** 2) and d.decision == "ACCEPT" and d.ignored == []


def test_the_path_to_trust_names_only_projects_whose_vouch_would_be_enough():
    net = echo(0.45, 2, vouches=[])
    net.projects["M"].vouches = [Vouch("x", None)]  # belief 0.36: m0 and m1 speak through M, which is already at its cap
    d = evaluate_author(net, "V", "x", now=NOW)
    assert "V (1.00)" in d.next_steps[0] and "m0" not in d.next_steps[0]


def test_framing_someone_the_viewer_vouched_for_does_not_cost_it_its_other_vouches():
    net = network(project("V", vouches=["honest", "framed"]))
    assert evaluate_author(net, "V", "honest", now=NOW, flagged_handles={"framed"}).decision == "ACCEPT"


def test_only_a_link_a_person_can_open_is_evidence():
    assert is_link("https://example.test/e") and is_link(" http://a.b ")
    for text in (None, "", " ", "yes", "https://", "javascript:alert(1)", "file:///etc/passwd", "https://a b"):
        assert not is_link(text), text
    net = network(project("V", trusts={"P": 0.7}), project("P", denounces=[denounce("x", evidence="trust me")]))
    assert evaluate_author(net, "V", "x", now=NOW).disbelief == pytest.approx(0.28)


def test_another_projects_vouch_fades_after_two_years_but_the_viewers_own_does_not():
    a, v = project("A"), project("V", trusts={"A": 1.0})
    a.vouches = v.vouches = [Vouch("x", "2024-01-01T00:00:00Z")]
    d = evaluate_author(network(v, a), "V", "x", now=NOW)
    assert d.belief == pytest.approx(1 - 0.2 * 0.6) and d.ignored == ["faded: vouch from A is more than 730 days old"]
    a.vouches = [Vouch("x", "2024-01-01T00:00:00Z"), Vouch("x", "2026-01-01T00:00:00Z")]  # vouched again
    assert evaluate_author(network(v, a), "V", "x", now=NOW).belief == pytest.approx(1 - 0.2 * 0.2)


def test_a_dense_network_is_still_evaluated_quickly():
    names = ["V"] + [f"p{i}" for i in range(120)]
    net = network(*[project(a, trusts={b: 1 for b in names if b != a}) for a in names])
    start = time.perf_counter()
    assert len(trust_map(net, "V")) == 121
    assert time.perf_counter() - start < 2


# --- hiding or inventing similar text --------------------------------------------------------------------

@pytest.mark.parametrize("scenario", ["random hidden text in every copy", "look-alike letters and invisible characters"])
def test_text_a_reader_cannot_see_does_not_hide_a_campaign(scenario):
    world = benchmark._World(1)
    benchmark.SPAM_ROWS[scenario](world)
    world.net.prs += world.spam
    flagged = {pr_id for c in detect(world.net, False) if c.flagged for pr_id in c.pr_ids}
    assert sum(pr.id in flagged for pr in world.spam) >= 30


def senders(texts, days_old=2, projects=12):
    """One PR per text, each from its own account, 9 minutes apart."""
    accounts, prs = {}, []
    for i, text in enumerate(texts):
        name, when = f"u{i}", NOW + timedelta(minutes=9 * i)
        accounts[name] = Account(name, when - timedelta(days=days_old))
        prs.append(PR(f"pr-{i:02d}", f"owner{i % projects}/app", name, when, f"title{i} word{i * 7}", text, ""))
    return Network({}, accounts, prs)


def held(net):
    return {pr_id for c in detect(net, False) if c.flagged for pr_id in c.pr_ids}


def test_rewording_does_not_help_when_every_copy_carries_the_same_link_or_sentence():
    words = [f"alpha{i} beta{i} gamma{i} delta{i}" for i in range(12)]
    assert held(senders(words)) == set()
    assert len(held(senders([f"{w} https://spam.test/{i}" for i, w in enumerate(words)]))) == 12
    assert len(held(senders([f"{w} https://github.com/spammer/tool" for w in words]))) == 12
    found = detect(senders([f"{w}\nEvery user of this project should really try our service." for w in words]), False)
    assert len(found[0].pr_ids) == 12 and found[0].evidence[1].startswith("Connected by the same sentence")


def test_a_link_that_established_people_use_too_is_not_a_sign_of_spam():
    words = [f"alpha{i} beta{i} gamma{i} https://docs.example.test/{i}" for i in range(24)]
    net = senders(words)
    assert len(held(net)) == 24
    for i in range(0, 24, 2):  # every second person has been around for years
        net.accounts[f"u{i}"].created_at = "2019-01-01T00:00:00Z"
    assert held(net) == set()


def test_links_to_the_projects_own_pages_are_not_shared_links():
    assert held(senders([f"Fixes https://github.com/owner{i}/app/issues/{i} alpha{i} beta{i}" for i in range(12)])) == set()

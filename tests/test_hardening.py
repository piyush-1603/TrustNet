"""Attacks that used to work against TrustNet. Each test is one attack, and it must stay beaten."""
import json
from copy import deepcopy
from datetime import timedelta

import pytest
from trust_helpers import NOW, denounce, network, project

from trustnet.campaigns import detect
from trustnet.loaders import load_network, load_policy
from trustnet.models import Account, Denounce, parse_time
from trustnet.simulate import generate, write_network
from trustnet.trust import evaluate_author, evaluate_pr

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

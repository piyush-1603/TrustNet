"""GitHub evaluation against a fake client: no internet, no token."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from trustnet import github
from trustnet.advisory import new_key, sign
from trustnet.github import Client, GitHubError, evaluate_github_pr, markdown, repo_id

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
PRIVATE, PUBLIC = new_key()


def item(number, author, title="Fix a bug", hours_ago=1, repo="me/app"):
    return {"number": number, "user": {"login": author} if author else None, "title": title, "body": None,
            "created_at": (NOW - timedelta(hours=hours_ago)).isoformat(),
            "repository_url": f"https://api.github.com/repos/{repo}"}


class Fake:
    """files: {(repo, path): text}; ages: {login: days}. `broken` lists API path prefixes that fail."""

    def __init__(self, pr, files=None, ages=None, search=(), pulls=None, broken=()):
        self.pr, self.files, self.ages, self.search = pr, files or {}, ages or {}, list(search)
        self.pulls, self.broken, self.read = pulls or {}, broken, []

    def json(self, path, **params):
        if path.startswith(tuple(self.broken)) and self.broken:
            raise GitHubError("down")
        if path.startswith("search/"):
            return {"items": self.search}
        if path.startswith("users/"):
            days = self.ages.get(path[6:], 900)
            return {"created_at": (NOW - timedelta(days=days)).isoformat()}
        if path.endswith("/pulls"):
            return self.pulls.get(path[len("repos/"):-len("/pulls")], [])
        return self.pr

    def file(self, repo, path):
        self.read.append(repo)
        if repo in self.broken:
            raise GitHubError("down")
        return self.files.get((repo, path))


def trusts(public_key=None, **weights):
    return json.dumps({"trusts": [{"project": name.replace("_", "/"), "weight": w} for name, w in weights.items()],
                       "public_key": public_key})


def judge(fake, **kwargs):
    return evaluate_github_pr(fake, "Me/App", 7, use_embeddings=False, now=NOW, **kwargs)


CONFIG, VOUCHED, ADVISORY = ".github/trustnet.json", ".github/VOUCHED.td", ".github/trustnet-advisory.json"


def test_a_stranger_is_provisional_and_the_summary_says_it_is_not_a_warning():
    decision, _, warnings = judge(Fake(item(7, "New-Person")))
    assert decision.decision == "PROVISIONAL" and warnings == []
    assert "This is not a warning" in markdown(decision, warnings)


def test_trust_travels_over_two_real_repositories():
    files = {("me/app", CONFIG): trusts(a_lib=1.0), ("a/lib", CONFIG): trusts(b_lib=1.0), ("b/lib", VOUCHED): "Alice\n"}
    decision, _, _ = judge(Fake(item(7, "alice"), files))
    assert decision.belief == pytest.approx(0.48) and decision.paths == [["me/app", "a/lib", "b/lib"]]


def test_your_own_denounce_holds_and_a_strangers_does_not():
    assert judge(Fake(item(7, "Mallory"), {("me/app", VOUCHED): "-mallory\n"}))[0].decision == "HOLD"
    fake = Fake(item(7, "Mallory"), {("x/y", VOUCHED): "-mallory\n"})
    assert judge(fake)[0].decision == "PROVISIONAL" and "x/y" not in fake.read


def test_one_new_account_in_many_projects_is_noticed():
    search = [item(i, "sprayer", title=f"Change {i}", repo=f"org{i}/r") for i in range(6)]
    decision, _, _ = judge(Fake(item(7, "sprayer"), ages={"sprayer": 2}, search=search))
    assert decision.decision == "HOLD" and "behavior flag" in " ".join(decision.reasons)


def test_scan_finds_one_campaign_across_many_accounts():
    names = [f"org{i}_r" for i in range(9)]
    pulls = {n.replace("_", "/"): [item(1, f"bot{i}", title="Improve the documentation quality")] for i, n in enumerate(names)}
    fake = Fake(item(7, "bot-me", title="Improve the documentation quality"), {("me/app", CONFIG): trusts(**{n: 0.5 for n in names})},
                ages={"bot-me": 1, **{f"bot{i}": 1 for i in range(9)}}, pulls=pulls)
    assert judge(fake)[0].decision == "PROVISIONAL"
    decision, campaigns, _ = judge(fake, scan=True)
    assert decision.decision == "HOLD" and len(campaigns[0].authors) == 10


def advisory(issuer, key=PRIVATE):
    return json.dumps(sign({"format": "trustnet-advisory/1", "issuer": issuer, "issued_at": NOW.isoformat(),
                            "campaigns": [{"id": "c", "authors": ["bot"]}]}, key))


def test_a_published_advisory_counts_only_with_the_issuers_signature(monkeypatch):
    monkeypatch.setattr("trustnet.advisory.CLOCK_SKEW", timedelta(days=3650))  # NOW is a fixed test date
    def files(text):
        return {("me/app", CONFIG): trusts(a_lib=1.0), ("a/lib", CONFIG): trusts(PUBLIC), ("a/lib", ADVISORY): text}
    assert judge(Fake(item(7, "bot"), files(advisory("a/lib"))))[0].decision == "HOLD"
    forged, _, _ = judge(Fake(item(7, "bot"), files(advisory("a/lib", new_key()[0]))))
    assert forged.decision == "PROVISIONAL" and "does not match" in forged.ignored[0]
    _, _, warnings = judge(Fake(item(7, "bot"), files(advisory("someone/else"))))
    assert "names someone/else as its issuer" in warnings[0]


def test_missing_data_is_reported_and_never_read_as_nothing_found():
    files = {("me/app", CONFIG): trusts(a_lib=1.0)}
    _, _, warnings = judge(Fake(item(7, "x"), files, broken=("a/lib", "search/", "users/")))
    text = " ".join(warnings)
    assert "a/lib: could not be read" in text and "activity in other projects was not checked" in text
    assert "account ages are unknown" in text
    with pytest.raises(GitHubError):
        judge(Fake(item(7, "x"), broken=("me/app",)))


def test_broken_files_from_other_projects_are_skipped_with_a_warning():
    for bad in ("{", "[]", '{"trusts": [{"project": "../../etc", "weight": 1}]}', '{"trusts": [{"project": "a/b", "weight": 9}]}'):
        decision, _, warnings = judge(Fake(item(7, "x"), {("me/app", CONFIG): bad}))
        assert decision.decision == "PROVISIONAL" and "trustnet.json ignored" in warnings[0]


def test_a_huge_trust_list_cannot_make_us_read_forever():
    fake = Fake(item(7, "x"), {("me/app", CONFIG): trusts(**{f"o{i}_r": 1 for i in range(200)})})
    _, _, warnings = judge(fake)
    assert len(set(fake.read)) == github.MAX_PROJECTS and "stopped after 50" in warnings[0]


def test_a_deleted_author_is_a_clear_error():
    with pytest.raises(GitHubError, match="no longer exists"):
        judge(Fake(item(7, None)))


@pytest.mark.parametrize("bad", ["", "app", "a/b/c", "../x", "a/..", "a/b?x=1", "a b/c", "a/b#1"])
def test_only_plain_repository_names_reach_a_url(bad):
    with pytest.raises(ValueError):
        repo_id(bad)


def test_summary_text_cannot_inject_markup():
    decision, _, _ = judge(Fake(item(7, "x")))
    decision.reasons = ["<img src=x> [click](http://evil.test) `code`"]
    text = markdown(decision, [])
    assert "\\<img" in text and "\\[click\\]" in text


class Answer:
    def __init__(self, status, headers=None):
        self.status_code, self.headers, self.ok, self.text = status, headers or {}, status < 400, "body"


def test_client_errors_are_errors_and_404_is_none(monkeypatch):
    client = Client("secret-token")
    for status, headers, expect in ((403, {"x-ratelimit-remaining": "0"}, "rate limit"), (500, {}, "500"), (403, {}, "403")):
        monkeypatch.setattr(client.session, "get", lambda *a, _r=Answer(status, headers), **k: _r)
        with pytest.raises(GitHubError, match=expect) as error:
            client.json("users/x")
        assert "secret-token" not in str(error.value)
    monkeypatch.setattr(client.session, "get", lambda *a, **k: Answer(404))
    assert client.json("users/x") is None and client.file("a/b", "f") is None

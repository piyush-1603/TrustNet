"""GitHub evaluation against a fake client: no internet, no token."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from trustnet import github
from trustnet.advisory import new_key, sign
from trustnet.github import Client, GitHubError, evaluate_github_pr, markdown, repo_id

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
PRIVATE, PUBLIC = new_key()


def item(number, author, title="Fix a bug", hours_ago=1, repo="me/app", association="NONE"):
    return {"author_association": association, "number": number, "user": {"login": author} if author else None, "title": title, "body": None,
            "created_at": (NOW - timedelta(hours=hours_ago)).isoformat(),
            "repository_url": f"https://api.github.com/repos/{repo}"}


class Fake:
    """files: {(repo, path): text}; ages: {login: days}; repos: {repo: id}. `broken` lists API path prefixes that fail."""

    def __init__(self, pr, files=None, ages=None, search=(), pulls=None, broken=(), repos=None):
        self.pr, self.files, self.ages, self.search = pr, files or {}, ages or {}, list(search)
        self.pulls, self.broken, self.repos, self.read = pulls or {}, broken, repos or {}, []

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
        if path.startswith("repos/") and "/pulls/" not in path:
            rid = self.repos.get(path[len("repos/"):])
            return None if rid is None else {"id": rid}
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


@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR"])
def test_people_who_belong_to_the_repository_are_vouched_for_unless_it_denounces_them(association):
    decision, _, _ = judge(Fake(item(7, "Boss", association=association)))
    assert decision.decision == "ACCEPT" and association.lower() in decision.reasons[-1]
    held, _, _ = judge(Fake(item(7, "Boss", association=association), {("me/app", VOUCHED): "-boss\n"}))
    assert held.decision == "HOLD"


def test_a_student_working_in_their_own_repositories_is_not_a_sprayer():
    search = [item(i, "student", title=f"Homework {i}", repo=f"student/hw{i}", association="OWNER") for i in range(6)]
    assert judge(Fake(item(7, "student"), ages={"student": 3}, search=search))[0].decision == "PROVISIONAL"


def test_an_app_installed_in_many_projects_is_not_a_sprayer():
    search = [item(i, "new-ci[bot]", title=f"Bump {i}", repo=f"org{i}/r") for i in range(6)]
    decision, _, warnings = judge(Fake(item(7, "new-ci[bot]"), ages={"new-ci[bot]": 3}, search=search))
    assert decision.decision == "PROVISIONAL" and warnings == []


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
    for bad in ("{", "[]", "[" * 200_000, '{"trusts": [{"project": "a/b", "weight": 1%s}]}' % ("0" * 400), '{"trusts": [{"project": "../../etc", "weight": 1}]}', '{"trusts": [{"project": "a/b", "weight": 9}]}'):
        decision, _, warnings = judge(Fake(item(7, "x"), {("me/app", CONFIG): bad}))
        assert decision.decision == "PROVISIONAL" and "trustnet.json ignored" in warnings[0]


def test_a_huge_trust_list_cannot_make_us_read_forever():
    fake = Fake(item(7, "x"), {("me/app", CONFIG): trusts(**{f"o{i}_r": 1 for i in range(200)})})
    _, _, warnings = judge(fake)
    assert len(set(fake.read)) == github.MAX_PROJECTS and "stopped after 50" in warnings[0]


def test_one_project_cannot_crowd_out_the_others_with_junk_links():
    files = {("me/app", CONFIG): trusts(m_m=0.7, z_good=1.0), ("m/m", CONFIG): trusts(**{f"a{i}_x": 0.6 for i in range(99)}),
             ("z/good", CONFIG): trusts(z_leaf=1.0), ("z/leaf", VOUCHED): "alice\n"}
    fake = Fake(item(7, "alice"), files)
    decision, _, _ = judge(fake)
    assert decision.belief == pytest.approx(0.48)
    assert fake.read.index("z/leaf") < fake.read.index("a0/x")  # the most trusted project is read first
    files["m/m", CONFIG] = trusts(**{f"a{i}_x": 0.1 for i in range(99)})  # too little trust to ever count
    fake = Fake(item(7, "alice"), files)
    judge(fake)
    assert set(fake.read) == {"me/app", "m/m", "z/good", "z/leaf"}


def test_account_names_do_not_decide_whose_age_is_looked_up():
    names, spam = [f"org{i}_r" for i in range(9)], "Improve the documentation quality"
    pulls = {n.replace("_", "/"): [item(1, f"zbot{i}", title=spam)]
             + [item(50 + j, f"a{i}n{j}", title=f"w{i}{j} v{j}{i}", hours_ago=9) for j in range(12)] for i, n in enumerate(names)}
    fake = Fake(item(7, "zbot-me", title=spam), {("me/app", CONFIG): trusts(**{n: 0.5 for n in names})},
                ages={"zbot-me": 1, **{f"zbot{i}": 1 for i in range(9)}}, pulls=pulls)
    decision, _, warnings = judge(fake, scan=True)
    assert decision.decision == "HOLD" and "looked up for 100 of 117" in warnings[0]


def test_scan_says_so_when_a_project_has_more_pull_requests_than_it_read():
    busy = [item(i, "someone", title=f"Change {i} {i * i}", hours_ago=2) for i in range(github.PAGE)]
    _, _, warnings = judge(Fake(item(500, "x"), pulls={"me/app": busy}), scan=True)
    assert any("only its newest 100" in line for line in warnings)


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
    def __init__(self, status, headers=None, chunks=()):
        self.status_code, self.headers, self.ok, self.chunks = status, headers or {}, status < 400, chunks
        self.sent, self.closed = 0, False

    def iter_content(self, size):
        for chunk in self.chunks:
            self.sent += 1
            yield chunk

    def close(self):
        self.closed = True


def test_client_errors_are_errors_and_404_is_none(monkeypatch):
    client = Client("secret-token")
    for status, headers, expect in ((403, {"x-ratelimit-remaining": "0"}, "rate limit"), (500, {}, "500"), (403, {}, "403")):
        monkeypatch.setattr(client.session, "get", lambda *a, _r=Answer(status, headers), **k: _r)
        with pytest.raises(GitHubError, match=expect) as error:
            client.json("users/x")
        assert "secret-token" not in str(error.value)
    huge = Answer(200, chunks=[b"alice\n" * 10_000] * 100)
    monkeypatch.setattr(client.session, "get", lambda *a, **k: huge)
    with pytest.raises(GitHubError, match="larger than 1000 KB"):
        client.file("a/b", "f")
    assert huge.closed and huge.sent < 25  # it stopped reading, instead of loading everything first
    monkeypatch.setattr(client.session, "get", lambda *a, **k: Answer(200, chunks=[b"al", b"ice"]))
    assert client.file("a/b", "f") == "alice"
    monkeypatch.setattr(client.session, "get", lambda *a, **k: Answer(404))
    assert client.json("users/x") is None and client.file("a/b", "f") is None


def test_pinned_repository_id_blocks_impersonation_after_rename():
    pinned = json.dumps({"trusts": [{"project": "a/lib", "weight": 1.0, "id": 12345}]})
    files = {("me/app", CONFIG): pinned, ("a/lib", VOUCHED): "alice\n"}
    ok, _, warnings = judge(Fake(item(7, "alice"), files, repos={"a/lib": 12345}))
    assert ok.decision == "ACCEPT" and warnings == []

    renamed, _, warnings = judge(Fake(item(7, "alice"), files, repos={"a/lib": 99999}))
    assert renamed.decision == "PROVISIONAL" and "possible rename" in warnings[0]

    missing, _, warnings = judge(Fake(item(7, "alice"), files, repos={}))
    assert missing.decision == "PROVISIONAL" and "does not match expected 12345" in warnings[0]


def test_conflicting_or_invalid_repository_ids_are_rejected():
    files = {
        ("me/app", CONFIG): trusts(a_lib=1.0, b_lib=1.0),
        ("a/lib", CONFIG): json.dumps({"trusts": [{"project": "c/lib", "weight": 1.0, "id": 111}]}),
        ("b/lib", CONFIG): json.dumps({"trusts": [{"project": "c/lib", "weight": 1.0, "id": 222}]}),
        ("c/lib", VOUCHED): "alice\n",
    }
    decision, _, warnings = judge(Fake(item(7, "alice"), files, repos={"c/lib": 111}))
    assert decision.decision == "PROVISIONAL" and "disagree on repository id" in warnings[0]

    for bad_id in ("123", 0, -1, True):
        bad = json.dumps({"trusts": [{"project": "a/lib", "weight": 1.0, "id": bad_id}]})
        _, _, warnings = judge(Fake(item(7, "alice"), {("me/app", CONFIG): bad}))
        assert "positive integer" in warnings[0]

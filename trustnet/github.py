"""Evaluate one real GitHub pull request. Read-only: nothing here comments, labels, closes or blocks.

A project takes part by keeping plain files in its own repository, so there is no server to run or trust:

    .github/trustnet.json           {"trusts": [{"project": "owner/repo", "weight": 0.9}], "public_key": "..."}
    .github/VOUCHED.td              its vouches and denounces (Ghostty's Vouch format)
    .github/trustnet-advisory.json  optional: its latest signed campaign advisory

We start at the project that received the PR and follow `trusts` for at most trust.max_hops steps.
"""

import json
import re
from datetime import datetime, timedelta, timezone

import requests

from .advisory import parse_advisory
from .campaigns import detect
from .loaders import load_policy, parse_project
from .models import PR, Account, Network, parse_time
from .trust import evaluate_pr
from .vouchfile import parse_vouch_file

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
MAX_PROJECTS = 50   # other people's files decide how far we walk, so the walk needs a limit
MAX_SCANNED = 20    # projects whose recent PRs are read by scan=True
MAX_AUTHORS = 100   # accounts whose age is looked up by scan=True
_REPO = re.compile(r"[a-z0-9][a-z0-9-]*/(?!\.{1,2}$)[a-z0-9._-]+")


class GitHubError(RuntimeError):
    """GitHub could not answer. Never treated as 'nothing found'."""


def repo_id(name):
    """Canonical 'owner/repo' (GitHub ignores case). The strict shape keeps a hostile trust list out of our URLs."""
    name = str(name).strip().lower()
    if not _REPO.fullmatch(name):
        raise ValueError(f"not an owner/repo name: {name!r}")
    return name


class Client:
    """The few GitHub reads we need. A token is optional but raises the hourly limit from 60 to 1,000 or more."""

    def __init__(self, token=None):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "trustnet"
        self.token = token
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"

    def _get(self, url, params=None, accept="application/vnd.github+json"):
        """The response, or None for 404."""
        try:
            response = self.session.get(url, params=params, headers={"Accept": accept}, timeout=(5, 20))
        except requests.RequestException as exc:
            raise GitHubError(f"cannot reach GitHub: {type(exc).__name__}") from exc
        if response.status_code == 404:
            return None
        if response.status_code in (403, 429) and response.headers.get("x-ratelimit-remaining") == "0":
            raise GitHubError("GitHub rate limit reached; set GITHUB_TOKEN or try again later")
        if not response.ok:
            raise GitHubError(f"GitHub answered {response.status_code}")
        return response

    def json(self, path, **params):
        response = self._get(f"{API}/{path}", params)
        return None if response is None else response.json()

    def file(self, repo, path):
        """Text of a file on the default branch, or None. Never the PR's branch, which its author controls."""
        response = (self._get(f"{API}/repos/{repo}/contents/{path}", accept="application/vnd.github.raw+json")
                    if self.token else self._get(f"{RAW}/{repo}/HEAD/{path}", accept="*/*"))
        return None if response is None else response.text


def _read_project(client, repo, warnings):
    """(Project, advisory or None) from one repository's files. A broken file is reported and skipped."""
    def attempt(path, parse, default):
        text = client.file(repo, path)
        if text is None:
            return default
        try:
            return parse(text)
        except ValueError as exc:
            warnings.append(f"{repo}: {path} ignored: {exc}")
            return default

    def trust_file(text):
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("must be an object")
        project = parse_project({"id": repo, "trusts": data.get("trusts", []), "public_key": data.get("public_key")}, repo)
        for edge in project.trusts:
            edge.project = repo_id(edge.project)
        return project

    project = attempt(".github/trustnet.json", trust_file, parse_project({"id": repo}, repo))
    text = client.file(repo, ".github/VOUCHED.td")
    if text is None:
        text = client.file(repo, "VOUCHED.td") or ""
    project.vouches, project.denounces, problems = parse_vouch_file(text)
    if problems:
        warnings.append(f"{repo}: {len(problems)} unreadable vouch entries skipped ({problems[0]})")
    advisory = attempt(".github/trustnet-advisory.json", lambda t: parse_advisory(json.loads(t), "advisory"), None)
    if advisory and advisory["issuer"].lower() != repo:
        warnings.append(f"{repo}: advisory ignored: it names {advisory['issuer']} as its issuer")
        advisory = None
    return project, advisory


def read_network(client, viewer, max_hops):
    """Follow trust links outward from `viewer`. Returns (projects, advisories, warnings)."""
    projects, advisories, warnings = {}, [], []
    layer = [viewer]
    for hop in range(max_hops + 1):
        following = []
        for repo in layer:
            if repo in projects:
                continue
            if len(projects) >= MAX_PROJECTS:
                warnings.append(f"stopped after {MAX_PROJECTS} projects; farther ones were not read")
                return projects, advisories, warnings
            try:
                projects[repo], advisory = _read_project(client, repo, warnings)
            except GitHubError as exc:
                if repo == viewer:
                    raise  # without the viewer's own lists there is no point of view to evaluate from
                warnings.append(f"{repo}: could not be read ({exc}); its records are missing from this result")
                continue
            if advisory:
                advisories.append(advisory)
            following += [edge.project for edge in projects[repo].trusts if edge.weight > 0]
        layer = sorted(set(following))
    return projects, advisories, warnings


def _pr(item, repo):
    """A PR from GitHub's pulls or search JSON, or None if its author's account was deleted."""
    if not item.get("user"):
        return None
    return PR(id=f"{repo}#{item['number']}", project=repo, author=item["user"]["login"].casefold(),
              created_at=item["created_at"], title=item.get("title") or "", body=item.get("body") or "", diff_text="")


def _author_prs(client, author, when, hours):
    """The author's PRs in any public repository within `hours` of `when` (the cross-project signal)."""
    first, last = ((when + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ") for h in (-hours, hours))
    found = client.json("search/issues", q=f"type:pr author:{author} created:{first}..{last}", per_page=100)
    items = (found or {}).get("items", [])
    prs = [_pr(item, item["repository_url"].split("/repos/", 1)[1].lower()) for item in items]
    return [pr for pr in prs if pr]


def _network_prs(client, projects, when, hours):
    """Recent PRs in the network's own repositories, for spotting one campaign across many accounts."""
    prs = []
    for repo in sorted(projects)[:MAX_SCANNED]:
        for item in client.json(f"repos/{repo}/pulls", state="all", sort="created", direction="desc", per_page=100) or []:
            pr = _pr(item, repo)
            if pr and abs(parse_time(pr.created_at) - when) <= timedelta(hours=hours):
                prs.append(pr)
    return prs


def evaluate_github_pr(client, repo, number, scan=False, use_embeddings=True, now=None):
    """Return (Decision, campaigns, warnings) for one pull request, from `repo`'s point of view."""
    policy, _ = load_policy()
    repo = repo_id(repo)
    item = client.json(f"repos/{repo}/pulls/{int(number)}")
    if item is None:
        raise GitHubError(f"{repo}#{number} not found")
    pr = _pr(item, repo)
    if pr is None:
        raise GitHubError(f"{repo}#{number}: the author's account no longer exists")
    projects, advisories, warnings = read_network(client, repo, policy["trust"]["max_hops"])

    when, prs = parse_time(pr.created_at), {pr.id: pr}
    try:
        more = _author_prs(client, pr.author, when, policy["campaigns"]["window_hours"])
        prs = {**{p.id: p for p in more}, **prs}
    except GitHubError as exc:
        warnings.append(f"the author's activity in other projects was not checked ({exc})")
    if scan:
        try:
            more = _network_prs(client, projects, when, policy["campaigns"]["slow_window_hours"])
            prs = {**{p.id: p for p in more}, **prs}
        except GitHubError as exc:
            warnings.append(f"the network's recent pull requests were not checked ({exc})")
        if len(projects) > MAX_SCANNED:
            warnings.append(f"only {MAX_SCANNED} of {len(projects)} projects were scanned for campaigns")

    accounts, authors = {}, sorted({p.author for p in prs.values()} - {pr.author})
    if len(authors) > MAX_AUTHORS:
        warnings.append(f"account age looked up for {MAX_AUTHORS} of {len(authors)} other authors")
    try:
        for author in [pr.author, *authors[:MAX_AUTHORS]]:
            user = client.json(f"users/{author}")
            if user:
                accounts[author] = Account(author, user["created_at"])
    except GitHubError as exc:
        warnings.append(f"some account ages are unknown, so campaign checks are incomplete ({exc})")

    net = Network(projects=projects, accounts=accounts, prs=list(prs.values()))
    campaigns = detect(net, use_embeddings)
    decision = evaluate_pr(net, repo, pr, campaigns, now=now or datetime.now(timezone.utc), advisories=advisories)
    return decision, campaigns, warnings


_MEANING = {
    "ACCEPT": "Projects you trust vouch for this contributor. Review the code as usual.",
    "PROVISIONAL": "Not enough is known yet. This is not a warning: review as you would for any new contributor.",
    "HOLD": "Look at the reasons below before spending review time. A person decides; nothing was closed or blocked.",
}


def _escape(text):
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", str(text))


def markdown(decision, warnings):
    """Summary for the GitHub Actions run page."""
    lines = [f"## TrustNet: {decision.decision}", "", _MEANING[decision.decision], "",
             f"**PR** {_escape(decision.pr_id)} by **{_escape(decision.author)}**, seen from {_escape(decision.viewer)}", "",
             f"belief {decision.belief:.2f}, disbelief {decision.disbelief:.2f}, uncertainty {decision.uncertainty:.2f}"]
    for title, items in (("Why", decision.reasons), ("What would help", decision.next_steps),
                         ("Seen but not counted", decision.ignored), ("Incomplete checks", warnings)):
        if items:
            lines += ["", f"### {title}", *(f"- {_escape(item)}" for item in items)]
    return "\n".join(lines) + "\n"

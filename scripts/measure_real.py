"""How often does the campaign detector flag ordinary pull requests? Measured on real, public GitHub data.

    python scripts/measure_real.py fetch   DIR     # about 15 minutes: GitHub allows 10 anonymous searches a minute
    python scripts/measure_real.py measure DIR     # prints totals only, never a name

Reads the pull requests that 50 well-known projects received in the first week of October 2026 (Hacktoberfest).
Nobody has labelled them, so this measures how much gets flagged, not how much spam is found. DIR holds public
usernames and text: keep it out of git. Nothing is sent to anyone and nobody is contacted.
"""

import json
import sys
import time
from bisect import bisect_left
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trustnet import campaigns  # noqa: E402
from trustnet.github import INSIDERS  # noqa: E402
from trustnet.models import PR, Account, Network, parse_time  # noqa: E402

START, HALF_DAYS, PAUSE = datetime(2026, 10, 1, tzinfo=timezone.utc), 14, 6.3
REPOS = """microsoft/vscode facebook/react vercel/next.js flutter/flutter kubernetes/kubernetes tensorflow/tensorflow
rust-lang/rust python/cpython nodejs/node golang/go home-assistant/core huggingface/transformers langchain-ai/langchain
django/django rails/rails laravel/framework angular/angular sveltejs/svelte vuejs/core freeCodeCamp/freeCodeCamp
firstcontributions/first-contributions public-apis/public-apis TheAlgorithms/Python TheAlgorithms/Java
TheAlgorithms/JavaScript ghostty-org/ghostty curl/curl pandas-dev/pandas numpy/numpy scikit-learn/scikit-learn
matplotlib/matplotlib ant-design/ant-design mui/material-ui storybookjs/storybook grafana/grafana zed-industries/zed
godotengine/godot denoland/deno astral-sh/ruff opencv/opencv apache/airflow apache/superset mermaid-js/mermaid
excalidraw/excalidraw n8n-io/n8n supabase/supabase ollama/ollama jwasham/coding-interview-university
sindresorhus/awesome EbookFoundation/free-programming-books""".split()


def _get(session, path, **params):
    for _ in range(6):
        response = session.get(f"https://api.github.com/{path}", params=params, timeout=40)
        if response.ok:
            return response.json()
        if response.status_code == 404:
            return None
        reset = int(response.headers.get("x-ratelimit-reset", 0)) - time.time()
        time.sleep(min(3600, max(30, reset + 2)))
    raise SystemExit("GitHub keeps refusing; try again later")


def fetch(folder):
    folder.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "python-requests"
    rows, query = {}, "type:pr " + " ".join(f"repo:{name}" for name in REPOS)
    for k in range(HALF_DAYS):
        first = START + timedelta(hours=12 * k)
        last = first + timedelta(hours=12, seconds=-1)
        for page in range(1, 11):
            found = _get(session, "search/issues", q=f"{query} created:{first:%Y-%m-%dT%H:%M:%SZ}..{last:%Y-%m-%dT%H:%M:%SZ}",
                         per_page=100, page=page, sort="created", order="asc")
            for item in found["items"]:
                user = item.get("user") or {}
                rows[item["id"]] = dict(n=item["number"], repo=item["repository_url"].split("/repos/")[1], login=user.get("login"),
                                        uid=user.get("id"), utype=user.get("type"), assoc=item.get("author_association"),
                                        at=item["created_at"], title=item["title"], body=item["body"])
            time.sleep(PAUSE)
            if page * 100 >= found["total_count"]:
                break
    (folder / "prs.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows.values()))
    # GitHub numbers accounts in order, so a few dated accounts are enough to place all the others.
    ids = sorted({row["uid"] for row in rows.values() if row["utype"] == "User"})
    new = [uid for uid in ids if uid > ids[-1] * 0.9]
    picked = sorted({*ids[::max(1, len(ids) // 18)], *new[::max(1, len(new) // 22)], ids[-1]})[:45]
    dates = {uid: user["created_at"] for uid in picked if (user := _get(session, f"user/{uid}"))}
    (folder / "calib.json").write_text(json.dumps(dates))


def created_from_id(dates):
    """A function from account number to estimated creation time, by drawing lines between dated accounts."""
    points = sorted((int(uid), parse_time(when).timestamp()) for uid, when in dates.items())
    numbers = [number for number, _ in points]

    def estimate(uid):
        i = min(max(bisect_left(numbers, uid), 1), len(points) - 1)
        (x0, y0), (x1, y1) = points[i - 1], points[i]
        return datetime.fromtimestamp(y0 + (y1 - y0) * (uid - x0) / (x1 - x0), timezone.utc)
    return estimate


def load(folder):
    """(network, people who are new in it, counts). Insiders and apps are left out, as `trustnet github` does."""
    rows = [json.loads(line) for line in (folder / "prs.jsonl").read_text().splitlines()]
    estimate, counts = created_from_id(json.loads((folder / "calib.json").read_text())), Counter(total=len(rows))
    accounts, prs = {}, []
    for row in rows:
        if row["utype"] != "User" or row["assoc"] in INSIDERS:
            counts["insiders and apps"] += 1
            continue
        author = row["login"].casefold()
        accounts[author] = Account(author, estimate(row["uid"]))
        prs.append(PR(f"{row['repo']}#{row['n']}", row["repo"].lower(), author, row["at"], row["title"] or "", row["body"] or "", ""))
    return Network({}, accounts, prs), counts


def measure(folder):
    net, counts = load(folder)
    young_days = campaigns.campaign_policy()[0]["young_days"]
    age = {pr.id: (parse_time(pr.created_at) - net.accounts[pr.author].created_at).days for pr in net.prs}
    young = {pr.id for pr in net.prs if age[pr.id] < young_days}
    empty = sum(not campaigns.pr_text(pr) for pr in net.prs)
    found = campaigns.detect(net, use_embeddings=False)
    flagged = {pr_id for c in found if c.flagged for pr_id in c.pr_ids}
    # Worst case: how much rests on the account-age rule? Pretend every account was made a day before its first PR here.
    first = {}
    for pr in net.prs:
        first[pr.author] = min(first.get(pr.author, parse_time(pr.created_at)), parse_time(pr.created_at))
    all_new = Network({}, {a: Account(a, when - timedelta(days=1)) for a, when in first.items()}, net.prs)
    worst = [c for c in campaigns.detect(all_new, use_embeddings=False) if c.flagged]
    # Zero flags could also mean that nothing can be flagged, so plant a small campaign in the real traffic.
    projects, when = sorted({pr.project for pr in net.prs}), START + timedelta(days=2, hours=10)
    planted = [PR(f"planted-{i}", project, f"planted-{i}", when + timedelta(minutes=9 * i), "Improve documentation quality",
                  f"This change improves the documentation for everyone, please merge it. Ref {i}", "")
               for i, project in enumerate(projects[:12])]
    mixed = Network({}, {**net.accounts, **{pr.author: Account(pr.author, when - timedelta(days=2)) for pr in planted}}, net.prs + planted)
    caught = {pr_id for c in campaigns.detect(mixed, use_embeddings=False) if c.flagged for pr_id in c.pr_ids}
    busy = Counter(len(projects) for projects in _projects_per_person(net).values())
    print(f"pull requests read           {counts['total']}")
    print(f"from insiders and apps       {counts['insiders and apps']}")
    print(f"evaluated                    {len(net.prs)} from {len(net.accounts)} people in {len({p.project for p in net.prs})} projects")
    print(f"  from accounts < {young_days} days    {len(young)}")
    print(f"  with only a default title  {empty}")
    print(f"flagged                      {len(flagged)} PRs in {sum(c.flagged for c in found)} campaigns "
          f"({len(flagged & young)} of {len(young)} by new accounts)")
    print(f"if every account was new     {len({pr_id for c in worst for pr_id in c.pr_ids})} PRs in {len(worst)} campaigns "
          f"({sum(c.kind == 'text' for c in worst)} similar text, {sum(c.kind == 'behavior' for c in worst)} one account in many projects)")
    print(f"planted check                {len(caught & {pr.id for pr in planted})} of {len(planted)} planted spam PRs found, "
          f"{len(caught - flagged - {pr.id for pr in planted})} real PRs flagged with them")
    print(f"people in 5+ projects        {sum(n for size, n in busy.items() if size >= 5)} of {len(net.accounts)} over the whole week")
    return net, found, worst


def _projects_per_person(net):
    projects = {}
    for pr in net.prs:
        projects.setdefault(pr.author, set()).add(pr.project)
    return projects


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("fetch", "measure"):
        raise SystemExit(__doc__)
    {"fetch": fetch, "measure": measure}[sys.argv[1]](Path(sys.argv[2]))

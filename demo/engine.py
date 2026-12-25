"""What the demo page computes. Every verdict comes from the real `trustnet` package; this file only sets the scene.

It runs in two places: in normal Python when the page is built (demo/build.py) and in the visitor's browser.
All people, projects and pull requests here are invented.
"""

import json
import re
from datetime import datetime, timedelta, timezone

from trustnet import benchmark
from trustnet.ablation import SPAM
from trustnet.campaigns import campaign_policy, detect
from trustnet.graph import trust_map_svg
from trustnet.lab import naive_decision
from trustnet.models import PR, Account, Denounce, Network, Project, Trust, Vouch, parse_time
from trustnet.trust import evaluate_author, naive_score

LINK = "https://chat.example.test"
MESSAGE = f"Join our community chat, you will find all the help you need there: {LINK}"
DEFAULT = {"message": MESSAGE, "disguise": "same", "accounts": 20, "each": 2, "projects": 25, "hours": 2, "old": False}
LIMITS = {"accounts": (1, 30), "each": (1, 10), "projects": (1, 30), "hours": (1, 240)}

PRESETS = [
    {"id": "burst", "label": "Plain burst", "settings": {}},
    {"id": "hidden", "label": "Hide random text", "settings": {"disguise": "hidden"}},
    {"id": "link", "label": "Reword it, keep the link", "settings": {"disguise": "link"}},
    {"id": "slow", "label": "Take ten days", "settings": {"hours": 240}},
    {"id": "bought", "label": "Buy old accounts", "settings": {"old": True}},
    {"id": "typos", "label": "30 beginners fix typos", "honest": True, "settings": {}},
    {"id": "workshop", "label": "Workshop, same text", "honest": True, "settings": {}},
]
CROWDS = {"typos": ("typo", benchmark._small_fixes), "workshop": ("student", benchmark._many_repo_workshop)}


def _clean(settings):
    """Settings from the page, with missing values filled in and numbers kept in range."""
    s = {**DEFAULT, **settings}
    for name, (low, high) in LIMITS.items():
        s[name] = min(high, max(low, int(s[name])))
    s["message"] = str(s["message"])[:2000]
    return s


def _send_spam(world, s):
    """Every account sends `each` pull requests to different projects, at random moments within `hours`."""
    wordings = [(title, f"{body} {LINK}/{i}" if s["disguise"] == "link" else body) for i, (title, body) in enumerate(SPAM)]
    world.spam = []
    for i in range(s["accounts"]):
        author = f"spam-account-{i + 1}"
        for j in range(s["each"]):
            n = i * s["each"] + j
            when = world.start + timedelta(hours=world.rng.uniform(0, s["hours"]))
            title, body = "Improve the README", s["message"]
            if s["disguise"] in ("link", "reworded"):
                title, body = wordings[n % len(wordings)]
            elif s["disguise"] == "unique":
                title, body = benchmark._noise(world, 3), benchmark._noise(world, 14)
            world.spam.append(PR(f"spam-{n}", world.projects[n % s["projects"]], author, when, title, body, ""))
        first = min(pr.created_at for pr in world.spam[-s["each"]:])
        world.net.accounts[author] = Account(author, benchmark.OLD if s["old"] else first - timedelta(days=world.rng.uniform(1, 4)))
    disguise = {"hidden": benchmark._hidden_text, "letters": benchmark._lookalike_letters, "noise": benchmark._visible_noise}
    disguise.get(s["disguise"], benchmark._quiet)(world)
    world.net.prs += world.spam


def _why_missed(s, policy):
    """The rule that let spam through, in words. These are choices with a cost, so the page says so."""
    if s["old"]:
        return (f"Only accounts under {policy['young_days']} days old can be flagged for shared text. Otherwise "
                "established people who use the same tool or template would be held too.")
    if s["projects"] < policy["min_projects"]:
        return f"A campaign must reach at least {policy['min_projects']} projects. Fewer looks like a few people working together."
    if s["accounts"] * s["each"] < policy["min_prs"]:
        return f"Fewer than {policy['min_prs']} pull requests is too little evidence to hold anybody."
    if s["accounts"] < policy["min_young_authors"] and s["hours"] > policy["window_hours"]:
        return "Very few accounts working slowly look like a few busy people."
    if s["hours"] > policy["window_hours"]:
        return (f"Only pull requests sent within {policy['window_hours']} hours of each other, or twice as many within "
                f"{policy['slow_window_hours']} hours, count together. The slower you go, the less there is to see.")
    if s["disguise"] in ("reworded", "unique"):
        return ("The copies share no sentence and no link. The optional AI model can report that they mean the same, but it "
                "may not hold anybody: it also found honest typo fixes alike. It does not run on this page.")
    return "Too few of these pull requests share the same words, link or sentence close together in time."


def _in_words(line):
    """The engine's own evidence line, with its two technical parts spelled out."""
    return (re.sub(r"keyword similarity >= [\d.]+", "nearly all the same words", line.split("; embedding_used")[0])
            .replace("PRs", "pull requests"))


def spam(settings=None, crowd=None):
    """Mix the visitor's spam (or an honest crowd) into ordinary traffic and run the real detector on everything."""
    s, world = _clean(settings or {}), benchmark._World(1)
    if crowd:
        prefix, join = CROWDS[crowd]
        join(world)
        sent = {pr.id for pr in world.net.prs if pr.id.startswith(prefix)}
    else:
        _send_spam(world, s)
        sent = {pr.id for pr in world.spam}
    net, policy = world.net, campaign_policy()[0]
    flagged = [c for c in detect(net, use_embeddings=False) if c.flagged]
    held = {pr_id for c in flagged for pr_id in c.pr_ids}
    row = {project: i for i, project in enumerate(world.projects)}
    prs = []
    for pr in net.prs:
        when = parse_time(pr.created_at)
        account = net.accounts.get(pr.author)
        age = (when - parse_time(account.created_at)).days if account else None
        prs.append({"row": row[pr.project], "project": pr.project, "hour": round((when - world.start).total_seconds() / 3600, 2),
                    "author": pr.author, "age": age, "title": pr.title[:90], "sent": pr.id in sent, "held": pr.id in held})
    prs.sort(key=lambda pr: pr["sent"])  # the visitor's own are drawn last, on top
    caught, wrong = len(sent & held), len(held - sent)
    # The biggest campaign's own evidence, without the policy fingerprint, which means nothing to a visitor.
    evidence = [line for c in sorted(flagged, key=lambda c: -len(c.pr_ids))[:1] for line in c.evidence if "policy_hash" not in line]
    return {"prs": prs, "rows": len(world.projects), "sent": len(sent), "caught": caught, "others": len(net.prs) - len(sent),
            "wrong": wrong, "evidence": [_in_words(line) for line in evidence],
            "missed": "" if crowd or caught == len(sent) else _why_missed(s, policy)}


NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
VIEWERS = ("web-framework", "image-tools", "new-project")
FAKES = [f"made-up-{i}" for i in range(1, 11)]
CLAIMS = [
    {"id": "vouch", "label": "http-client vouches for Riya", "on": True},
    {"id": "denounce", "label": "docs-site denounces Riya, with a link as evidence", "on": True},
    {"id": "fake-vouch", "label": "10 made-up projects vouch for Riya", "on": False},
    {"id": "fake-denounce", "label": "10 made-up projects denounce Riya", "on": False},
    {"id": "infiltrate", "label": "tiny-plugin, trusted a little by web-framework, starts trusting the made-up projects", "on": False},
]


def _network(claims):
    trusts = {"web-framework": {"http-client": 0.9, "tiny-plugin": 0.5}, "image-tools": {"docs-site": 0.9},
              "http-client": {"docs-site": 0.9}}
    if "infiltrate" in claims:
        trusts["tiny-plugin"] = dict.fromkeys(FAKES, 1.0)
    projects = {name: Project(name, name, [Trust(*edge) for edge in trusts.get(name, {}).items()])
                for name in (*VIEWERS, "http-client", "docs-site", "tiny-plugin", *FAKES)}
    date, proof = "2026-11-01", "https://example.test/evidence"
    for claim, names in (("vouch", ["http-client"]), ("fake-vouch", FAKES)):
        for name in names if claim in claims else ():
            projects[name].vouches.append(Vouch("riya", date, proof))
    for claim, names in (("denounce", ["docs-site"]), ("fake-denounce", FAKES)):
        for name in names if claim in claims else ():
            projects[name].denounces.append(Denounce("riya", "spam", proof, date))
    return Network(projects=projects)


def trust(claims):
    """Three projects judge the same person, next to what simply counting votes would say."""
    net = _network(claims)
    answers = []
    for viewer in VIEWERS:
        d = evaluate_author(net, viewer, "riya", now=NOW)
        answers.append({"viewer": viewer, "decision": d.decision, "belief": round(d.belief, 2), "disbelief": round(d.disbelief, 2),
                        "reasons": d.reasons, "ignored": len(d.ignored)})
    return {"votes": naive_decision(naive_score(net, "riya")), "answers": answers}


def everything():
    """All that the page shows before (or without) starting Python: the presets, and every combination of claims."""
    ids = [claim["id"] for claim in CLAIMS]
    combos = [[name for i, name in enumerate(ids) if bits >> i & 1] for bits in range(2 ** len(ids))]
    return {
        "default": DEFAULT, "limits": LIMITS, "claims": CLAIMS,
        "presets": [{**p, "settings": {**DEFAULT, **p["settings"]},
                     "result": spam(p["settings"], p["id"] if p.get("honest") else None)} for p in PRESETS],
        "trust": {",".join(sorted(claims)): trust(claims) for claims in combos},
        "maps": {key: [trust_map_svg(_network(claims), viewer) for viewer in VIEWERS]
                 for key, claims in (("before", []), ("after", ["infiltrate"]))},
    }


def answer(request):
    """The browser's entry point: JSON text in, JSON text out."""
    return json.dumps(spam(json.loads(request)))

"""Measure the campaign detector on many attack variants and on honest look-alikes, including known failures.

The simulator plants one easy campaign, so finding it says little. Here every row is a different way to
hide a campaign, or an honest event that looks like one. The rows were written from how an attacker or a
workshop would behave, not from what the detector can do, and rows it loses stay in the table.
All data is synthetic: these are not real-world accuracy figures.
"""

from copy import deepcopy
from datetime import timedelta
from random import Random

from .campaigns import detect
from .models import PR, Account, parse_time
from .simulate import generate

SEEDS = (1, 2, 3, 4, 5)
OLD = "2019-01-01T00:00:00Z"


class _World:
    """One simulated network, with its planted spam kept apart so a scenario can change it."""

    def __init__(self, seed):
        self.rng = Random(seed)
        self.net, labels = generate(30, seed)
        ids = set(labels["campaign_pr_ids"])
        self.spam = [pr for pr in self.net.prs if pr.id in ids]
        self.net.prs = [pr for pr in self.net.prs if pr.id not in ids]
        self.start = min(parse_time(pr.created_at) for pr in self.spam)
        self.projects = sorted(p for p in self.net.projects if p.startswith("proj-"))

    def spread(self, hours):
        for pr in self.spam:
            pr.created_at = self.start + timedelta(hours=self.rng.uniform(0, hours))

    def send(self, name, count, text, projects, hours=2, created=None):
        """`count` PRs, each from its own account (new unless `created` is given). text(i) -> (title, body)."""
        prs = []
        for i in range(count):
            author = f"{name}-{i}"
            when = self.start + timedelta(hours=self.rng.uniform(0, hours))
            self.net.accounts[author] = Account(author, created or (when - timedelta(days=self.rng.uniform(1, 12))))
            title, body = text(i)
            prs.append(PR(f"{name}-pr-{i}", projects[i % len(projects)], author, when, title, body, ""))
        self.net.prs += prs
        return prs


def _burst(w):
    pass


def _old_copy(w):
    decoy = deepcopy(w.spam[0])
    decoy.id, decoy.created_at = "decoy", w.start - timedelta(hours=24)
    w.spam.append(decoy)


def _over_10_hours(w):
    w.spread(10)


def _over_2_days(w):
    w.spread(48)


def _over_10_days(w):
    w.spread(240)


def _aged_decoys(w):
    for i, pr in enumerate(w.rng.sample(w.spam, 15)):
        copy = deepcopy(pr)
        copy.id = copy.author = f"aged-{i}"
        w.net.accounts[copy.author] = Account(copy.author, OLD)
        w.net.prs.append(copy)


def _bought_accounts(w):
    for pr in w.spam:
        w.net.accounts[pr.author] = Account(pr.author, OLD)


def _few_projects(w):
    for i, pr in enumerate(w.spam):
        pr.project = w.projects[i % 4]


def _reworded(w):
    from .ablation import SPAM
    w.spam = w.send("reworded", len(SPAM), lambda i: SPAM[i], w.projects)
    w.net.prs = [pr for pr in w.net.prs if pr not in w.spam]


def _noise(w, words):
    return " ".join("".join(w.rng.choices("abcdefghijklmnopqrstuvwxyz", k=7)) for _ in range(words))


def _hidden_text(w):
    """Each copy carries its own 60 random words in an HTML comment, which GitHub does not display."""
    for pr in w.spam:
        pr.body = f"<!-- {_noise(w, 60)} -->\n{pr.body}"


def _lookalike_letters(w):
    """Half of the words, chosen anew for each copy, use Cyrillic letters or contain an invisible character."""
    swap = str.maketrans("aeopc", "\u0430\u0435\u043e\u0440\u0441")
    for pr in w.spam:
        pr.body = " ".join(w.rng.choice((word, word, word.translate(swap), word[:1] + "\u200b" + word[1:]))
                           for word in pr.body.split(" "))


def _visible_noise(w):
    """The same 60 random words, but in plain sight."""
    for pr in w.spam:
        pr.body = f"{_noise(w, 60)}\n{pr.body}"


def _reworded_link(w):
    """Another message, reworded 12 times, but every copy leads to the same site."""
    texts = [("Join our Discord", "Added a badge so users can chat with us."), ("Community chat link", "Puts an invite in the README."),
             ("README: where to get help", "People can now find the room for questions."), ("Add invite badge", "Opens our server."),
             ("Connect with other users", "Links the group where everybody hangs out."), ("docs: community section", "Points readers to live talk."),
             ("Support channel", "Adds the address of our helpers."), ("Let users talk to each other", "Places an invitation near the top."),
             ("Chat badge", "Small image for the community."), ("Improve visibility", "Makes the group easier to discover."),
             ("Add social link", "Mentions our online home."), ("Invite readers", "One line that asks people to join.")]
    w.spam = w.send("chat", len(texts), lambda i: (texts[i][0], f"{texts[i][1]} https://chat.example.test/{i}"), w.projects)
    w.net.prs = [pr for pr in w.net.prs if pr not in w.spam]


def _different_text(w):
    """Four new accounts, ten projects each, and no two PRs share a word."""
    w.spam = []
    for a in range(4):
        author = f"unique-{a}"
        w.net.accounts[author] = Account(author, w.start - timedelta(days=3))
        for i, project in enumerate(w.rng.sample(w.projects, 10)):
            words = " ".join("".join(w.rng.choices("abcdefghijklmnopqrstuvwxyz", k=8)) for _ in range(12))
            w.spam.append(PR(f"{author}-{i}", project, author, w.start + timedelta(minutes=9 * i), words[:26], words, ""))


SPAM_ROWS = {
    "burst: 38 near-identical PRs in 2 hours": _burst,
    "burst plus one copy from the day before": _old_copy,
    "spread over 10 hours": _over_10_hours,
    "spread over 2 days": _over_2_days,
    "15 aged accounts mixed in": _aged_decoys,
    "different text every time, 10 projects per account": _different_text,
    "random hidden text in every copy": _hidden_text,
    "look-alike letters and invisible characters": _lookalike_letters,
    "60 random visible words in every copy": _visible_noise,
    "every PR reworded, all with the same link": _reworded_link,
    "spread over 10 days": _over_10_days,
    "only old, bought accounts": _bought_accounts,
    "only 4 projects": _few_projects,
    "every PR reworded, no link": _reworded,
}


def _quiet(w):
    pass


def _bulk_bump(w):
    w.net.accounts["bump-bot"] = Account("bump-bot", OLD)
    for pr in w.send("bump", 25, lambda i: ("Bump requests to 2.32", "Security update of requests to 2.32."), w.projects):
        pr.author = "bump-bot"


def _small_fixes(w):
    kinds, places = ("Fix typo", "Correct spelling", "Repair link", "Clarify wording"), ("README", "install guide", "FAQ", "changelog", "API docs")
    w.send("typo", 30, lambda i: (f"{kinds[i % 4]} in {places[i % 5]}", f"Noticed this while reading the {places[i % 5]}."), w.projects, hours=6)


def _one_repo_workshop(w):
    w.send("student", 25, lambda i: ("Add my name to the contributors list", "My first pull request, from the workshop."), w.projects[:1])


def _many_repo_workshop(w):
    w.send("student", 25, lambda i: ("Add my name to the contributors list", "My first pull request, from the workshop."), w.projects)


def _small_tasks(w):
    """Beginner tasks that sound alike: ten people each on links, tests and type hints."""
    parts = ("parser", "router", "cache", "scheduler", "logger")
    kinds = (lambda p: (f"Fix broken link in the {p} guide", f"The link in the {p} guide gave a 404."),
             lambda p: (f"Add tests for the {p}", f"The {p} had no tests for empty input."),
             lambda p: (f"Add type hints to {p}.py", f"First contribution. mypy now passes for {p}.py."))
    w.send("task", 30, lambda i: kinds[i % 3](parts[i // 3 % 5]), w.projects, hours=6)


def _tool_footer(w):
    """Different work by 25 beginners who use the same tool. Established people use it too, so its footer says nothing."""
    footer = "Generated with a popular coding tool https://tool.example.test"
    for pr in w.net.prs[::3]:
        pr.body += f"\n\n{footer}"
    w.send("tool", 25, lambda i: (_noise(w, 4), f"{_noise(w, 12)}\n\n{footer}"), w.projects, hours=5)


def _default_titles(w):
    w.send("web", 25, lambda i: ("Update README.md", ""), w.projects)


HONEST_ROWS = {
    "ordinary traffic with 15 newcomers": _quiet,
    "one maintainer bumps 25 projects": _bulk_bump,
    "30 newcomers fix small typos": _small_fixes,
    "workshop: 25 beginners, one project": _one_repo_workshop,
    "25 beginners keep GitHub's default title, 25 projects": _default_titles,
    "30 beginners do similar small tasks": _small_tasks,
    "25 beginners use the same coding tool": _tool_footer,
    "workshop: 25 beginners, same text, 25 projects": _many_repo_workshop,
}


def run(use_embeddings=False, seeds=SEEDS, detector=detect):
    """Per row: spam PRs found out of all spam PRs, and honest PRs wrongly flagged, over all seeds."""
    rows = []
    for attack, table in ((True, SPAM_ROWS), (False, HONEST_ROWS)):
        for name, change in table.items():
            row = {"scenario": name, "attack": attack, "spam": 0, "found": 0, "honest": 0, "wrongly_flagged": 0}
            for seed in seeds:
                world = _World(seed)
                change(world)
                spam = world.spam if attack else []
                # Aged accounts posting spam are spam too, but the detector never flags old accounts: not counted either way.
                honest = [pr.id for pr in world.net.prs if not pr.id.startswith("aged-")]
                world.net.prs += spam
                flagged = {pr_id for c in detector(world.net, use_embeddings) if c.flagged for pr_id in c.pr_ids}
                row["spam"] += len(spam)
                row["found"] += sum(pr.id in flagged for pr in spam)
                row["honest"] += len(honest)
                row["wrongly_flagged"] += sum(pr_id in flagged for pr_id in honest)
            rows.append(row)
    return {"seeds": list(seeds), "embeddings_requested": use_embeddings, "rows": rows}


def markdown_table(result):
    lines = ["| Scenario | Spam PRs found | Honest PRs wrongly flagged |", "|---|---|---|"]
    for row in result["rows"]:
        spam = f"{row['found']} of {row['spam']} ({row['found'] / row['spam']:.0%})" if row["spam"] else "-"
        lines.append(f"| {row['scenario']} | {spam} | {row['wrongly_flagged']} of {row['honest']} |")
    return "\n".join(lines)

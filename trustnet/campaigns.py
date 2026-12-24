"""Connected PR clusters and deterministic campaign evidence."""

from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
from importlib import import_module
import json
import re

from .models import parse_time
from .similarity import similarity_matrices
from .visible import plain, visible


# Fallback for keys a custom policy leaves out.
DEFAULTS = dict(similarity_threshold=0.85, embedding_threshold=0.80, min_prs=8, min_projects=5, fanout_min_projects=5,
                window_hours=6, slow_window_hours=72, slow_factor=2, min_young_share=0.7, min_young_authors=5,
                young_days=14,
                flag_threshold=0.6, size_scale=20, projects_scale=10,
                size_weight=0.4, projects_weight=0.3, young_weight=0.3)


def campaign_policy():
    """Shared loader may return a policy dict or (policy, hash)."""
    digest = None
    try:
        loaders = import_module("trustnet.loaders")
    except ModuleNotFoundError as exc:
        if exc.name != "trustnet.loaders":
            raise
        policy = {"campaigns": DEFAULTS}
    else:
        policy = loaders.load_policy()
        if isinstance(policy, tuple):
            policy, digest = policy
    settings = {**DEFAULTS, **policy.get("campaigns", {})}
    if digest is None:
        digest = sha256(json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return settings, digest


MAX_TEXT = 1500   # characters sent for comparison, so a 1,000-line change cannot drown the description
DIFF_LINES = 20   # changed lines kept from the code change


# Titles that GitHub's own web editor fills in. Many unrelated beginners send them on the same day.
_DEFAULT_TITLE = re.compile(r"(update|create|delete) \S+|rename \S+ to \S+|add files via upload|initial commit|"
                            r"patch[ -]?\d+|main|master|dev|develop", re.IGNORECASE)


def pr_text(pr):
    """Short, fixed-size text for comparing PRs: title and description first, then a thin view of the change.

    Only what a reader sees counts (see visible.py). Empty if the PR has only a title that GitHub wrote.

    The description is what a person (or a spammer) writes to say what the PR is for. The code change
    adds only the changed file names and the first few changed lines, so its size does not matter.
    """
    lines = (pr.diff_text or "").splitlines()
    files = [line[6:] for line in lines if line.startswith("+++ b/")][:10]
    changed = [line for line in lines if line[:1] in ("+", "-") and not line.startswith(("+++", "---"))]
    parts = [plain(pr.title), visible(pr.body), plain("files: " + ", ".join(files)) if files else "",
             *map(plain, changed[:DIFF_LINES])]
    if not any(parts[1:]) and _DEFAULT_TITLE.fullmatch(parts[0].strip()):
        return ""  # the author wrote nothing at all, so there is nothing to compare
    return "\n".join(part for part in parts if part)[:MAX_TEXT]


def _time(value):
    return parse_time(value)  # same rule as the rest of the package: a time without a zone is UTC


def _is_young(net, author, when, policy):
    """True if the account is known and was under `young_days` old at `when`."""
    account = net.accounts.get(author)
    if account is None:
        return False
    return 0 <= (when - _time(account.created_at)).total_seconds() / 86400 < policy["young_days"]


def _dense_prs(timed, hours, min_prs, min_projects, min_authors=1):
    """Every PR that sits in some window of `hours` with enough PRs, projects and authors.

    `timed` is a time-sorted list of (time, pr). Sliding the window means a stray old copy, or a campaign
    that runs a little longer than the window, no longer hides the dense part.
    """
    window, start, keep = timedelta(hours=hours), 0, set()
    for end in range(len(timed)):
        while timed[end][0] - timed[start][0] > window:
            start += 1
        inside = timed[start:end + 1]
        if (len(inside) >= min_prs and len({pr.project for _, pr in inside}) >= min_projects
                and len({pr.author for _, pr in inside}) >= min_authors):
            keep.update(range(start, end + 1))
    return [timed[i] for i in sorted(keep)]


def _campaign_prs(net, group, policy):
    """The part of a similar-text group that behaves like a campaign, as (time, pr) pairs, or [].

    Two windows: a fast one, and a slow one (days) that asks for `slow_factor` times the evidence.
    In each, first look at everybody and require `min_young_share` new accounts. If that fails, look at
    the new accounts alone: `min_young_authors` of them must meet the same limits, so mixing in old
    accounts does not hide a campaign.
    """
    timed = sorted(((_time(pr.created_at), pr) for pr in group), key=lambda item: (item[0], str(item[1].id)))
    for hours, factor in ((policy["window_hours"], 1), (policy["slow_window_hours"], policy["slow_factor"])):
        min_prs, min_projects = policy["min_prs"] * factor, policy["min_projects"] * factor
        dense = _dense_prs(timed, hours, min_prs, min_projects)
        if dense and _young_share(net, dense, policy)[1] >= policy["min_young_share"]:
            return dense
        young = [(when, pr) for when, pr in timed if _is_young(net, pr.author, when, policy)]
        dense = _dense_prs(young, hours, min_prs, min_projects, policy["min_young_authors"])
        if dense:
            return dense
    return []


def _young_share(net, timed, policy):
    """(new accounts, their share of all authors), with age taken at each author's first PR here."""
    first = {}
    for when, pr in timed:
        first.setdefault(pr.author, when)
    young = {author for author, when in first.items() if _is_young(net, author, when, policy)}
    return young, len(young) / len(first)


def detect_fanout(net, policy, policy_hash):
    """Text-independent signal: one new account opening PRs in many projects within a few hours.

    For each author, take the window of `window_hours` that touches the most distinct projects. If it
    reaches `fanout_min_projects` and the account was under `young_days` old at the window's first PR,
    the author is flagged. Unknown account age is never flagged. How the viewer treats a flag is decided
    in trust.py (a strong vouch from a trusted project overrides it).
    """
    from .models import Campaign

    by_author = defaultdict(list)
    for pr in net.prs:
        by_author[pr.author].append(pr)
    window = timedelta(hours=policy["window_hours"])
    found = []
    for author, prs in sorted(by_author.items()):
        if author not in net.accounts:
            continue
        prs = sorted(prs, key=lambda pr: (_time(pr.created_at), str(pr.id)))
        times = [_time(pr.created_at) for pr in prs]
        best, start = [], 0
        for end in range(len(prs)):
            while times[end] - times[start] > window:
                start += 1
            if len({pr.project for pr in prs[start:end + 1]}) > len({pr.project for pr in best}):
                best = prs[start:end + 1]
        projects = sorted({pr.project for pr in best})
        if len(projects) < policy["fanout_min_projects"]:
            continue
        first = _time(best[0].created_at)
        if not _is_young(net, author, first, policy):
            continue
        age = (first - _time(net.accounts[author].created_at)).total_seconds() / 86400
        minutes = round((_time(best[-1].created_at) - first).total_seconds() / 60)
        ids = [pr.id for pr in best]
        found.append(Campaign(
            id=f"fanout-{author}", pr_ids=ids, projects=projects, authors=[author],
            score=min(1.0, len(projects) / policy["projects_scale"]), flagged=True,
            evidence=[f"{author}: {len(ids)} PRs in {len(projects)} projects within {minutes // 60}h{minutes % 60:02d}m, "
                      f"account {age:.0f} days old (text-independent behavior flag)",
                      f"policy_hash={policy_hash}"],
            embedding_used=False, kind="behavior"))
    return found


def detect(net, use_embeddings=True):
    """Group PRs with similar text, then keep the part of each group that behaves like a campaign.

    Similar text alone never flags anything; see `_campaign_prs` for the time, spread and account-age rules.
    """
    from .models import Campaign

    policy, policy_hash = campaign_policy()
    texts = {pr.id: pr_text(pr) for pr in net.prs}
    prs = sorted((pr for pr in net.prs if texts[pr.id]), key=lambda pr: str(pr.id))
    keyword, embedding = similarity_matrices([texts[pr.id] for pr in prs], use_embeddings)
    embedding_used = embedding is not None
    parents = list(range(len(prs)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for i in range(len(prs)):
        for j in range(i):
            if (keyword[i, j] >= policy["similarity_threshold"]
                    or (embedding_used and embedding[i, j] >= policy["embedding_threshold"])):
                parents[root(i)] = root(j)
    groups = {}
    for i, pr in enumerate(prs):
        groups.setdefault(root(i), []).append(pr)

    found = []
    for group in groups.values():
        timed = _campaign_prs(net, group, policy)
        if not timed:
            continue
        group = [pr for _, pr in timed]
        projects = sorted({pr.project for pr in group})
        hours = (timed[-1][0] - timed[0][0]).total_seconds() / 3600
        young_authors, share = _young_share(net, timed, policy)
        score = (policy["size_weight"] * min(1, len(group) / policy["size_scale"])
                 + policy["projects_weight"] * min(1, len(projects) / policy["projects_scale"])
                 + policy["young_weight"] * share)
        # Similar text alone must not sweep in established accounts: only new accounts are campaign members.
        ids = sorted((pr.id for pr in group if pr.author in young_authors), key=str)
        link_rule = f"keyword similarity >= {policy['similarity_threshold']}"
        if embedding_used:
            link_rule += f" or model similarity >= {policy['embedding_threshold']}"
        identifier = sha256(json.dumps(ids).encode()).hexdigest()[:12]
        minutes = round(hours * 60)
        found.append(Campaign(
            id=f"campaign-{identifier}", pr_ids=ids, projects=projects,
            authors=sorted(young_authors), score=score, flagged=score >= policy["flag_threshold"],
            evidence=[f"{len(group)} PRs, {len(projects)} projects, {minutes // 60}h{minutes % 60:02d}m window, "
                      f"{share:.0%} accounts under {policy['young_days']} days",
                      f"Connected by {link_rule}; embedding_used={str(embedding_used).lower()}",
                      f"policy_hash={policy_hash}"],
            embedding_used=embedding_used,
        ))
    return found + detect_fanout(net, policy, policy_hash)

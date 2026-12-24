"""Trust engine: project-to-project trust, then ACCEPT / PROVISIONAL / HOLD for one author.

Every decision is made from one project's point of view (the "viewer"), using only
public vouch/denounce lists. Thresholds come from policy.json; see docs/PLAN.md.
"""

import math
from datetime import datetime, timezone
from functools import lru_cache

from .advisory import lists, problem
from .loaders import load_policy
from .models import Decision, Denounce, Vouch, handle_key, parse_time


@lru_cache(maxsize=1)
def _default_policy():
    return load_policy()[0]


def _cfg(policy):
    return policy if policy is not None else _default_policy()


def project_trust(net, viewer, target, policy=None):
    """Return (trust, path): how much `viewer` trusts project `target`, and the path used.

    trust = product of edge weights * decay^(hops-1) along the single best path.
    At most max_hops hops; a result below min_trust counts as no trust: (0.0, []).
    The best path wins; paths are never added together, so fake nodes add nothing.
    """
    cfg = _cfg(policy)["trust"]
    if viewer == target:
        return 1.0, [viewer]
    best = None  # (key, value, path); the smaller key wins

    def walk(path, product):
        nonlocal best
        project = net.projects.get(path[-1])
        if project is None or len(path) - 1 >= cfg["max_hops"]:
            return
        for edge in project.trusts:
            if edge.project in path:  # simple paths only, so cycles end
                continue
            hops = len(path)
            new_product = product * edge.weight
            value = new_product * cfg["decay"] ** (hops - 1)
            if value <= 0 or value < cfg["min_trust"]:
                continue  # more hops can only lower it
            new_path = path + [edge.project]
            if edge.project == target:
                key = (-round(value, 12), hops, new_path)  # best value, then fewer hops, then name order
                if best is None or key < best[0]:
                    best = (key, value, new_path)
            else:
                walk(new_path, new_product)

    walk([viewer], 1.0)
    return (best[1], best[2]) if best else (0.0, [])


def _combine(contributions, top_k):
    """1 - prod(1 - c) over the strongest `top_k` contributions (each is (c, project, path))."""
    ranked = sorted(contributions, key=lambda item: (-item[0], item[1]))
    value = 1.0
    for c, _, _ in ranked[:top_k]:
        value *= 1 - c
    return 1 - value, ranked[:top_k], ranked[top_k:]


def _next_steps(net, viewer, handle, belief, vouchers, cfg):
    """What would lift a PROVISIONAL author to ACCEPT: one more vouch from a project the viewer trusts enough.

    A vouch of strength c raises belief to 1 - (1 - b)(1 - c); solving for the accept threshold gives the
    trust the voucher needs: t = c / vouch_weight.
    """
    trust_cfg, accept = cfg["trust"], cfg["decision"]["accept_threshold"]
    needed = (1 - (1 - accept) / (1 - belief)) / trust_cfg["vouch_weight"]
    if needed > 1:
        return ["one vouch is not enough: this author needs vouches from several trusted projects"]
    needed = max(math.ceil(needed * 100) / 100, trust_cfg["min_trust"])
    options = []
    for pid in sorted(net.projects):
        if pid in vouchers:
            continue
        trust, _ = project_trust(net, viewer, pid, cfg)
        if trust >= needed:
            options.append((-trust, pid))
    if not options:
        return [f"to reach ACCEPT: one vouch from a project trusted at {needed:.2f} or more; "
                f"no project {viewer} trusts that much has vouched yet"]
    ranked = ", ".join(f"{pid} ({-neg:.2f})" for neg, pid in sorted(options)[:3])
    return [f"to reach ACCEPT: one vouch from a project {viewer} trusts at {needed:.2f} or more, "
            f"for example {ranked}"]


def evaluate_author(net, viewer, handle, campaign_handles=frozenset(), now=None, policy=None, pr_id=None,
                    advisories=(), flagged_handles=frozenset(), behavior_handles=frozenset()):
    """Decide what `viewer` should do with `handle`.

    belief b    = 1 - prod(1 - vouch_weight * T)      over the strongest top_k trusted vouchers
    disbelief d = 1 - prod(1 - vouch_weight * T * e)  over trusted, unexpired denouncers
                  (e = 1 with an evidence link, no_evidence_factor without)
    HOLD if d >= hold_threshold and d > b, else ACCEPT if b >= accept_threshold, else PROVISIONAL.
    T = project_trust(viewer, source); records from sources below min_trust are ignored, so an author
    that no trusted project has spoken about is unknown (PROVISIONAL), never HOLD. Records dated after
    `now` do not count yet. The viewer's own denounce needs no evidence link.
    An advisory naming the author counts as a denounce with evidence from its issuer, if its signature
    matches the issuer's published key and it is recent enough.
    A member of a flagged campaign is HOLD, unless trusted projects vouch for them strongly enough to ACCEPT:
    then PROVISIONAL, because an attacker can copy an honest person's PR to frame them. A behavior flag
    (behavior_handles: one new account across many projects, whatever the text) is weaker and such a vouch
    clears it. A project that vouched for a flagged campaign account has its other vouches discounted by
    flagged_endorser_factor (flagged_handles: every account flagged anywhere).
    """
    cfg = _cfg(policy)
    trust_cfg, decision_cfg = cfg["trust"], cfg["decision"]
    now = parse_time(now) if now is not None else datetime.now(timezone.utc)
    if viewer not in net.projects:
        raise ValueError(f"unknown project '{viewer}'")
    key = handle_key(handle)
    ignored, vouches, denounces, notes = [], [], [], []

    # An advisory counts only if this viewer trusts its issuer and the issuer really signed it.
    advised = {}  # issuer -> (strength, trust, path, campaign id), for advisories that name this author
    flagged_accounts = {handle_key(name) for name in [*flagged_handles, *campaign_handles]}
    for advisory in advisories:
        issuer, hits = advisory["issuer"], [c["id"] for c in advisory["campaigns"] if lists(c, handle)]
        trust, path = project_trust(net, viewer, issuer, cfg)
        reason = ("source not trusted" if trust < trust_cfg["min_trust"] else
                  problem(advisory, net.projects[issuer].public_key, now, cfg["advisory"]["max_age_days"])
                  if issuer in net.projects else "issuer is not in this network")
        if reason:
            if hits or reason != "source not trusted":
                ignored.append(f"ignored: advisory from {issuer} ({reason})")
            continue
        strength = trust_cfg["vouch_weight"] * trust
        if strength >= decision_cfg["hold_threshold"]:  # a weakly trusted issuer cannot devalue others' vouches
            flagged_accounts |= {handle_key(name) for c in advisory["campaigns"] for name in c["authors"]}
        if hits:
            advised[issuer] = (strength, trust, path, hits[0])
    for pid in sorted(net.projects):
        project = net.projects[pid]
        records = [r for r in project.vouches + project.denounces if handle_key(r.handle) == key]
        dated = [r for r in records if r.date is None or parse_time(r.date) <= now]
        vouched = [r for r in dated if isinstance(r, Vouch)]
        denounced = [r for r in dated if isinstance(r, Denounce)]
        if len(dated) < len(records):
            ignored.append(f"ignored: record from {pid} is dated after this evaluation")
        if not vouched and not denounced:
            continue
        trust, path = project_trust(net, viewer, pid, cfg)
        if trust < trust_cfg["min_trust"]:
            kinds = " and ".join(kind for kind, present in (("vouch", vouched), ("denounce", denounced)) if present)
            ignored.append(f"ignored: source not trusted: {pid} ({kinds})")
            continue
        if vouched:
            strength = trust_cfg["vouch_weight"] * trust
            if key not in flagged_accounts and any(handle_key(v.handle) in flagged_accounts for v in project.vouches):
                strength *= trust_cfg["flagged_endorser_factor"]
                ignored.append(f"discounted: {pid} also vouched for a flagged campaign account")
            vouches.append((strength, pid, path))
        if denounced:
            active = [d for d in denounced if d.expires is None or parse_time(d.expires) > now]
            if not active:
                ignored.append(f"ignored: expired denounce from {pid}")
                continue
            factor = 1.0 if pid == viewer or any(d.evidence_url for d in active) else trust_cfg["no_evidence_factor"]
            if factor < 1.0:
                ignored.append(f"halved: no evidence link in denounce from {pid}")
            denounces.append((trust_cfg["vouch_weight"] * trust * factor, pid, path))

    # One project speaks once: its advisory and its own denounce do not add up, the stronger one counts.
    for issuer, (strength, trust, path, campaign_id) in sorted(advised.items()):
        own = next((c for c, pid, _ in denounces if pid == issuer), 0)
        denounces = [d for d in denounces if d[1] != issuer] + [(max(own, strength), issuer, path)]
        notes.append(f"listed in campaign advisory {campaign_id} from {issuer} "
                     f"(trust {trust:.2f}, path {' > '.join(path)})")

    k = trust_cfg["top_k"]
    belief, used_vouches, extra_vouches = _combine(vouches, k)
    disbelief, used_denounces, extra_denounces = _combine(denounces, k)
    for _, pid, _ in extra_vouches + extra_denounces:
        ignored.append(f"not counted: {pid} is beyond the strongest {k} sources")
    uncertainty = max(0.0, 1 - belief - disbelief)

    behavior_hold = handle in behavior_handles and belief < decision_cfg["accept_threshold"]
    if handle in behavior_handles and not behavior_hold:
        ignored.append(f"behavior flag overridden: vouched by trusted projects (belief {belief:.2f})")

    reasons = [f"vouched by {pid} (strength {c:.2f}, path {' > '.join(path)})" for c, pid, path in used_vouches]
    reasons += [f"denounced by {pid} (strength {c:.2f}, path {' > '.join(path)})" for c, pid, path in used_denounces]
    reasons += notes
    vouched_enough = belief >= decision_cfg["accept_threshold"]
    in_text_campaign = key in {handle_key(name) for name in campaign_handles}
    in_campaign = in_text_campaign or bool(advised) or behavior_hold
    if in_text_campaign:
        reasons.append("member of a flagged spam campaign")
    if behavior_hold:
        reasons.append("new account opened PRs in many projects within a few hours (behavior flag, any text)")
    if (in_text_campaign and not vouched_enough) or behavior_hold:
        decision = "HOLD"
    elif disbelief >= decision_cfg["hold_threshold"] and disbelief > belief:
        decision = "HOLD"
        reasons.append(f"disbelief {disbelief:.2f} is at least {decision_cfg['hold_threshold']} and above belief {belief:.2f}")
    elif in_text_campaign:
        decision = "PROVISIONAL"
        reasons.append(f"trusted projects vouch for this author (belief {belief:.2f}), so a person should check "
                       "whether the account was copied or taken over")
    elif belief >= decision_cfg["accept_threshold"]:
        decision = "ACCEPT"
        reasons.append(f"belief {belief:.2f} is at least {decision_cfg['accept_threshold']}")
    else:
        decision = "PROVISIONAL"
        reasons.append("unknown to the projects this viewer trusts: provisional review, not a rejection"
                       if not used_vouches and not used_denounces else
                       f"belief {belief:.2f} is below {decision_cfg['accept_threshold']}: provisional review")
    next_steps = (_next_steps(net, viewer, handle, belief, {pid for _, pid, _ in vouches}, cfg)
                  if decision == "PROVISIONAL" and not vouched_enough else [])
    return Decision(pr_id=pr_id, viewer=viewer, author=handle, decision=decision, belief=belief,
                    disbelief=disbelief, uncertainty=uncertainty, reasons=reasons,
                    paths=[path for _, _, path in used_vouches + used_denounces],
                    ignored=ignored, in_campaign=in_campaign, next_steps=next_steps)


def evaluate_pr(net, viewer, pr, campaigns, now=None, policy=None, advisories=()):
    """Decide on one PR's author. The author is flagged if a flagged campaign contains this PR;
    signed advisories from trusted projects add to the evidence (see evaluate_author).

    `now` defaults to the PR's own time, so expiry is judged as of the PR and results repeat exactly.
    """
    def flagged_as(kind):
        return any(c.flagged and getattr(c, "kind", "text") == kind and pr.id in c.pr_ids for c in campaigns)

    # Only text campaigns cost vouchers: a behavior flag is weaker evidence and a vouched newcomer can override it.
    flagged_accounts = frozenset(a for c in campaigns if c.flagged and getattr(c, "kind", "text") == "text"
                                 for a in c.authors)
    return evaluate_author(net, viewer, pr.author, frozenset([pr.author]) if flagged_as("text") else frozenset(),
                           now=now if now is not None else pr.created_at, policy=policy, pr_id=pr.id,
                           advisories=advisories, flagged_handles=flagged_accounts,
                           behavior_handles=frozenset([pr.author]) if flagged_as("behavior") else frozenset())


def naive_score(net, handle):
    """Baseline for the attack lab: projects that vouch minus projects that denounce, all counted equally."""
    vouching = sum(any(handle_key(v.handle) == handle_key(handle) for v in p.vouches) for p in net.projects.values())
    denouncing = sum(any(handle_key(d.handle) == handle_key(handle) for d in p.denounces) for p in net.projects.values())
    return float(vouching - denouncing)

"""Trust engine: project-to-project trust, then ACCEPT / PROVISIONAL / HOLD for one author.

Every decision is made from one project's point of view (the "viewer"), using only
public vouch/denounce lists. Thresholds come from policy.json; see docs/PLAN.md.
"""

import math
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from .advisory import lists, problem
from .loaders import load_policy
from .models import Decision, Denounce, Vouch, handle_key, is_link, parse_time


@lru_cache(maxsize=1)
def _default_policy():
    return load_policy()[0]


def _cfg(policy):
    return policy if policy is not None else _default_policy()


def trust_map(net, viewer, policy=None):
    """{project: (trust, path)} for every project `viewer` trusts at all, itself included.

    trust = product of edge weights * decay^(hops-1) along the single best path.
    At most max_hops hops; a result below min_trust counts as no trust. The best path wins, and paths
    to one project are never added together. We go one hop at a time and keep only the best way to each
    project, so the work grows with the number of links, not with the number of paths.
    """
    cfg = _cfg(policy)["trust"]
    best = {viewer: ((-1.0, 0, [viewer]), 1.0, [viewer])}  # project -> (key, value, path); the smaller key wins
    layer = {viewer: (1.0, [viewer])}  # reached with exactly this many hops: project -> (product, path)
    for hops in range(1, cfg["max_hops"] + 1):
        following = {}
        for pid, (product, path) in layer.items():
            for edge in net.projects[pid].trusts if pid in net.projects else ():
                if edge.project in path:  # a loop can only lower the value
                    continue
                new_product, new_path = product * edge.weight, path + [edge.project]
                value = new_product * cfg["decay"] ** (hops - 1)
                if value <= 0 or value < cfg["min_trust"]:
                    continue  # more hops can only lower it
                key = (-round(value, 12), hops, new_path)  # best value, then fewer hops, then name order
                if edge.project not in best or key < best[edge.project][0]:
                    best[edge.project] = (key, value, new_path)
                known = following.get(edge.project)
                if known is None or (-round(new_product, 12), new_path) < (-round(known[0], 12), known[1]):
                    following[edge.project] = (new_product, new_path)
        layer = following
    return {pid: (value, path) for pid, (_, value, path) in best.items()}


def project_trust(net, viewer, target, policy=None):
    """Return (trust, path): how much `viewer` trusts project `target`, and the path used, or (0.0, [])."""
    return trust_map(net, viewer, policy).get(target, (0.0, []))


def _combine(contributions, gates, top_k):
    """Combine (strength, project, path) records into one value. Returns (value, used, not counted, capped gates).

    A record reaches the viewer through the first project on its path, its gate. Everything that arrives through
    one gate counts for at most what the gate's own word would (`gates`), so a project cannot get louder by
    inventing more projects behind it. At most `top_k` records per gate and `top_k` gates are used:
    value = 1 - prod(1 - gate value).
    """
    groups = {}
    for item in sorted(contributions, key=lambda item: (-item[0], item[1])):
        groups.setdefault(item[2][1] if len(item[2]) > 1 else item[2][0], []).append(item)
    values, capped = {}, []
    for gate, items in groups.items():
        value = 1 - math.prod(1 - strength for strength, _, _ in items[:top_k])
        values[gate] = min(value, gates[gate])
        if len(items) > 1 and value > gates[gate] + 1e-9:
            capped.append(gate)
    ranked = sorted(groups, key=lambda gate: (-values[gate], gate))
    used = [item for gate in ranked[:top_k] for item in groups[gate][:top_k]]
    extra = [item for item in contributions if item not in used]
    return (1 - math.prod(1 - values[gate] for gate in ranked[:top_k]),
            sorted(used, key=lambda item: (-item[0], item[1])), extra, [g for g in capped if g in ranked[:top_k]])


def _next_steps(viewer, belief, vouches, trusted, gates, unsuitable, cfg):
    """What would lift a PROVISIONAL author to ACCEPT: one more vouch from a project the viewer trusts enough.

    A vouch of strength c raises belief to 1 - (1 - b)(1 - c); solving for the accept threshold gives the
    trust the voucher needs: t = c / vouch_weight. Each project we name is checked with the real formula, and
    projects that denounced the author or whose word is discounted (`unsuitable`) are not named.
    """
    trust_cfg, accept = cfg["trust"], cfg["decision"]["accept_threshold"]
    needed = (1 - (1 - accept) / (1 - belief)) / trust_cfg["vouch_weight"]
    if needed > 1:
        return ["one vouch is not enough: this author needs vouches from several trusted projects"]
    needed = max(math.ceil(needed * 100) / 100, trust_cfg["min_trust"])
    vouchers = {pid for _, pid, _ in vouches}
    options = []
    for pid, (trust, path) in trusted.items():
        if pid in vouchers or trust < needed or pid in unsuitable:
            continue
        if _combine(vouches + [(trust_cfg["vouch_weight"] * trust, pid, path)], gates, trust_cfg["top_k"])[0] >= accept:
            options.append((-trust, pid))
    if not options:
        return [f"to reach ACCEPT: one vouch from a project trusted at {needed:.2f} or more; "
                f"no project {viewer} trusts that much has vouched yet"]
    ranked = ", ".join(f"{pid} ({-neg:.2f})" for neg, pid in sorted(options)[:3])
    return [f"to reach ACCEPT: one vouch from a project {viewer} trusts at {needed:.2f} or more, "
            f"for example {ranked}"]


def _latest_word(vouched, denounced):
    """One project speaks once. If it both vouched for and denounced a person, only its newer statement counts.

    Without two dates to compare, or on the same date, the denounce counts: that is the cautious reading.
    """
    if vouched and denounced:
        if all(record.date for record in vouched + denounced):
            if max(parse_time(v.date) for v in vouched) > max(parse_time(d.date) for d in denounced):
                return vouched, []
        return [], denounced
    return vouched, denounced


def evaluate_author(net, viewer, handle, campaign_handles=frozenset(), now=None, policy=None, pr_id=None,
                    advisories=(), flagged_handles=frozenset(), behavior_handles=frozenset()):
    """Decide what `viewer` should do with `handle`.

    belief b    = 1 - prod(1 - vouch_weight * T)      over the strongest trusted vouchers (see _combine)
    disbelief d = 1 - prod(1 - vouch_weight * T * e)  over trusted, unexpired denouncers
                  (e = 1 with an evidence link, no_evidence_factor without)
    HOLD if the viewer itself denounced the author, or if d >= hold_threshold and d > b,
    else ACCEPT if b >= accept_threshold, else PROVISIONAL.
    T = project_trust(viewer, source); records from sources below min_trust are ignored, so an author
    that no trusted project has spoken about is unknown (PROVISIONAL), never HOLD. Records dated after
    `now` do not count yet. The viewer's own denounce needs no evidence link. Another project's vouch that
    is older than vouch_fresh_days counts less (stale_vouch_factor): accounts change hands.
    An advisory naming the author counts as a denounce with evidence from its issuer, if its signature
    matches the issuer's published key and it is recent enough.
    A member of a flagged campaign is HOLD, unless trusted projects vouch for them strongly enough to ACCEPT:
    then PROVISIONAL, because an attacker can copy an honest person's PR to frame them. A behavior flag
    (behavior_handles: one new account across many projects, whatever the text) is weaker and such a vouch
    clears it. Another project that vouched for a flagged campaign account has its other vouches discounted by
    flagged_endorser_factor (flagged_handles: every account flagged anywhere).
    """
    cfg = _cfg(policy)
    trust_cfg, decision_cfg = cfg["trust"], cfg["decision"]
    now = parse_time(now) if now is not None else datetime.now(timezone.utc)
    if viewer not in net.projects:
        raise ValueError(f"unknown project '{viewer}'")
    key = handle_key(handle)
    ignored, vouches, denounces, notes, own_denounce = [], [], [], [], False
    trusted = trust_map(net, viewer, cfg)
    gates = {pid: trust_cfg["vouch_weight"] * trust for pid, (trust, _) in trusted.items()}

    # An advisory counts only if this viewer trusts its issuer and the issuer really signed it.
    advised = {}  # issuer -> (strength, trust, path, campaign id), for advisories that name this author
    flagged_accounts = {handle_key(name) for name in [*flagged_handles, *campaign_handles]}
    for advisory in advisories:
        issuer, hits = advisory["issuer"], [c["id"] for c in advisory["campaigns"] if lists(c, handle)]
        trust, path = trusted.get(issuer, (0.0, []))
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
    # The viewer's own vouches are never discounted: framing one person it knows must not cost it the others.
    discounted = {pid for pid, project in net.projects.items() if pid != viewer and flagged_accounts
                  and any(handle_key(v.handle) in flagged_accounts for v in project.vouches)}
    if key in flagged_accounts:
        discounted = set()
    # The discount covers everything that arrives through such a project, or it could dodge it with invented ones.
    vouch_gates = {pid: weight * (trust_cfg["flagged_endorser_factor"] if pid in discounted else 1)
                   for pid, weight in gates.items()}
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
        trust, path = trusted.get(pid, (0.0, []))
        if trust < trust_cfg["min_trust"]:
            kinds = " and ".join(kind for kind, present in (("vouch", vouched), ("denounce", denounced)) if present)
            ignored.append(f"ignored: source not trusted: {pid} ({kinds})")
            continue
        active = [d for d in denounced if d.expires is None or parse_time(d.expires) > now]
        if denounced and not active:
            ignored.append(f"ignored: expired denounce from {pid}")
        both = vouched and active
        vouched, active = _latest_word(vouched, active)
        if both:
            ignored.append(f"ignored: {pid} both vouched and denounced; its {'vouch' if vouched else 'denounce'} counts")
        if vouched:
            strength = trust_cfg["vouch_weight"] * trust
            fresh = now - timedelta(days=trust_cfg["vouch_fresh_days"])
            if pid != viewer and all(v.date and parse_time(v.date) < fresh for v in vouched):
                strength *= trust_cfg["stale_vouch_factor"]
                ignored.append(f"faded: vouch from {pid} is more than {trust_cfg['vouch_fresh_days']} days old")
            if pid in discounted:
                strength *= trust_cfg["flagged_endorser_factor"]
                ignored.append(f"discounted: {pid} also vouched for a flagged campaign account")
            vouches.append((strength, pid, path))
        if active:
            own_denounce = own_denounce or pid == viewer
            factor = 1.0 if pid == viewer or any(is_link(d.evidence_url) for d in active) else trust_cfg["no_evidence_factor"]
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
    belief, used_vouches, extra_vouches, capped_vouches = _combine(vouches, vouch_gates, k)
    disbelief, used_denounces, extra_denounces, capped_denounces = _combine(denounces, gates, k)
    for _, pid, _ in extra_vouches + extra_denounces:
        ignored.append(f"not counted: {pid} is beyond the strongest {k} sources")
    for gate, limit in [(g, vouch_gates[g]) for g in capped_vouches] + [(g, gates[g]) for g in capped_denounces]:
        ignored.append(f"capped: everything known through {gate} counts for at most {limit:.2f}, "
                       "the weight of its own word")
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
    if own_denounce:
        decision = "HOLD"
        reasons.append(f"{viewer} itself denounced this author, and no other project can overrule that")
    elif (in_text_campaign and not vouched_enough) or behavior_hold:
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
    next_steps = (_next_steps(viewer, belief, vouches, trusted, vouch_gates, discounted | {pid for _, pid, _ in denounces}, cfg)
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

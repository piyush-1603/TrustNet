# TrustNet Design — Formulas and Algorithms

All numbers referenced here live in `policy.json`. These are our own defaults,
tuned on our own simulation. Say so if a judge asks.

---

## 1. Project Trust — T(V, P)

How much does viewer **V** trust project **P**?

### Formula

```
T(V, P) = max over all paths { ∏ weight(eᵢ) × 0.6^(hops − 1) }
```

Where:
- Each **edge** `eᵢ` is a directed trust declaration `{"project": P, "weight": w}`
- **hops** = number of edges in the path (1 hop = direct trust)
- **0.6** = per-hop decay factor (`policy.json: trust.decay`)
- Maximum path length = **3 hops** (`policy.json: trust.max_hops`)
- Paths with value < **0.25** are ignored (`policy.json: trust.min_trust`)
- Viewer always trusts itself: `T(V, V) = 1.0`
- Take the **maximum** over all valid paths, never the sum

### Examples

| Path | Weights | Value |
|---|---|---|
| A → B (direct) | 0.9 | `0.9` |
| A → B → C | 0.9 × 0.9 | `0.81 × 0.6 = 0.486` |
| A → B → C → D | 0.9 × 0.9 × 0.9 | `0.729 × 0.6² = 0.262` |
| A → B → C → D → E | 4 hops | `0` (exceeds max_hops) |

### Algorithm

One hop at a time, keeping only the best way to reach each project (`trust.trust_map`):

```
function trust_map(net, viewer):
    best  = {viewer: 1.0}
    layer = {viewer: 1.0}                       # best product of weights with exactly this many hops
    for hops in 1 .. max_hops:
        following = {}
        for node, product in layer:
            for edge in net.projects[node].trusts:
                p = product * edge.weight
                if p * decay^(hops-1) < min_trust: continue
                best[edge.project]      = max(best[edge.project], p * decay^(hops-1))
                following[edge.project] = max(following[edge.project], p)
        layer = following
    return best
```

A path through a loop never wins, because every extra hop lowers the value. The work grows with the number of links. The
first version walked every path, which grows with links to the power of `max_hops`; both give the same answer on 8,248
random comparisons.

---

## 2. Belief and Disbelief

Given viewer **V** evaluating author **A**:

### Vouching projects

Collect all projects **Pᵢ** that vouch for **A** where `T(V, Pᵢ) ≥ 0.25`, and group them by the first project on their
path, their **gate** **G** (the viewer itself, or a project it trusts directly).

```
value(G) = min( vouch_weight × T(G),  1 − ∏ (1 − vouch_weight × T(Pᵢ)) )     over the strongest 3 in the group
b        = 1 − ∏ (1 − value(G))                                              over the strongest 3 gates
```

(3 is `policy.json: trust.top_k`.) The `min` means that everything learned through one project counts for at most that
project's own word. Otherwise a project trusted at 0.45 (own word: 0.36) could invent others, each worth 0.216, and reach
0.61. The output says `capped: ...` when the limit applies. Projects that the viewer trusts directly still add up.

`trust.vouch_weight = 0.8` (`policy.json`)

### Denouncing projects

Collect all projects **Pⱼ** that denounce **A** where `T(V, Pⱼ) ≥ 0.25`.
Group and limit them in the same way.

Apply modifiers before inserting into formula:
- Denounce has no `evidence_url` that is a web link and is not the viewer's own → multiply by **0.5** (`policy.json: trust.no_evidence_factor`); record `"halved: no evidence link"`
- Denounce is expired (`expires` date is in the past) → **skip entirely**; record `"ignored: expired"`
- Record is dated after the evaluation time → **skip entirely**; same for vouches
- Source project has `T < 0.25` → **skip entirely**; record `"ignored: source not trusted"`

```
d = 1 − ∏ⱼ (1 − vouch_weight × T(Pⱼ) × modifier)
```

### One project speaks once

If a project has both a vouch and an active denounce for the same person, only the newer one counts. If the dates are
missing or equal, the denounce counts. Another project's vouch older than `trust.vouch_fresh_days` (730) is multiplied by
`trust.stale_vouch_factor` (0.5); records without a date do not fade.

### Uncertainty

```
u = max(0, 1 − b − d)
```

If `b + d > 1`, `u = 0`. `b` and `d` are reported and used as computed; they are never rescaled.

---

## 3. Decision Rule

```
if   the viewer itself denounces A: → HOLD   (no number of vouches overrules it)
elif in_text_campaign and b < 0.5, or behavior flag and b < 0.5: → HOLD
elif d ≥ 0.5 and d > b:     → HOLD
elif in_text_campaign:       → PROVISIONAL   (vouched, so possibly framed or taken over: a person checks)
elif b ≥ 0.5:               → ACCEPT
else:                        → PROVISIONAL
```

Thresholds in `policy.json`: `decision.hold_threshold = 0.5`, `decision.accept_threshold = 0.5`.

A contributor with **no vouches and no denounces** yields `b = 0`, `d = 0`, `u = 1.0`
→ **PROVISIONAL**. They are never auto-rejected for lack of history.

---

## 4. Campaign Detection

### Step 1 — Similarity clustering

For all PRs in the network, compute a pairwise similarity matrix.

**What is compared.** Not the whole PR. `campaigns.pr_text()` builds a short text of at most 1,500
characters: the title, the description, the changed file names, and the first 20 changed lines. A
1,000-line change therefore cannot drown the description, and the model's work does not grow with PR size.

**Only what a reader sees** (`visible.py`). HTML comments, tags and link definitions are removed by the CommonMark rules, links
are cut to their site, invisible characters are dropped, and look-alike Cyrillic and Greek letters become Latin. Text that
GitHub displays must stay, even if it resembles markup; otherwise a spammer could hide text from us instead of from the
reader. A PR with nothing but a title that GitHub's editor wrote (`Update README.md`) is not compared at all.

**TF-IDF cosine** (always available, scikit-learn):
```
texts → TfidfVectorizer → L2-normalised matrix M
similarity(i, j) = M[i] · M[j]
```

**nomic-embed-text via Ollama** (optional, adds semantic similarity):
```
POST http://localhost:11434/api/embed
body: {"model": "nomic-embed-text", "input": [text1, text2, ...]}
→ embedding vectors → L2-normalise → cosine similarity matrix E
```

Requests go to Ollama 32 texts at a time (30 s timeout each), each text once per run. If Ollama is unreachable → TF-IDF only,
`embedding_used = False`.

**What counts as evidence.** PRs form a candidate group in one of three ways:

| Shared | How | Can it flag? |
|---|---|---|
| Words | TF-IDF ≥ 0.85 (`campaigns.similarity_threshold`), connected directly or through others (union-find) | yes |
| A link or a sentence | The same site, or `github.com/owner/repo`, or the same sentence of 8 or more words (`campaigns.payload`) | yes |
| Meaning | Model similarity ≥ 0.76 to one central PR from a new account (`campaigns.embedding_threshold`) | no, reported only |

A shared link or sentence counts only if at least 70% of all people who use it are new accounts. That leaves out badges, template
lines and tool footers that established people use too. Links to the project itself, pasted images, local addresses and four
everyday sites are ignored. The biggest group is taken first, and each PR is used once.

**Why the model cannot flag.** In the hackathon version, model similarity ≥ 0.80 linked PRs, and links were chained. With the real
model this flagged all 30 beginners who had each fixed a different typo, and joined 168 of 179 ordinary simulated PRs into one
group. Requiring similarity to one central PR lowered that to 11 of 30. We then looked for a better threshold, using honest cases
that we wrote only after choosing the candidates:

| Threshold | Typo fixes | Broken links | Missing tests | Translations | Type hints | Reworded spam with the same link |
|---|---|---|---|---|---|---|
| 0.80 | 11 of 30 | 17 of 30 | 18 of 30 | 27 of 30 | 30 of 30 | 12 of 12 |
| 0.86 | 0 of 30 | 17 of 30 | 0 of 30 | 0 of 30 | 30 of 30 | 8 of 12 |
| 0.88 | 0 of 30 | 0 of 30 | 0 of 30 | 0 of 30 | 30 of 30 | 0 of 12 |

No threshold separates them: short honest PRs really do sound alike. The shared link does, and needs no model.

**Why 0.76 for the report.** Measured on 4,827 real PRs with every account treated as new (`scripts/measure_real.py model`). On the first half
of the week, 0.74 was the lowest threshold that reported no real PR, and 0.72 reported 202. We took one step more as a margin. The
second half, which was not used for the choice, confirmed it: 0 of 2,691 real PRs reported, 8 of 12 planted rewordings reported.

**Established accounts are never swept in.** A cluster's members are only its new accounts (under 14 days
at their first PR). An old maintainer whose PR happens to resemble the spam is not held for it, and neither
are accounts of unknown age.

### Step 1b — Behavior flag (text-independent)

For each author, take the 6-hour window (`campaigns.window_hours`) that touches the most distinct projects.
If it reaches `campaigns.fanout_min_projects` (5) and the account was under `campaigns.young_days` (14) old at the
window's first PR, the author gets a `kind="behavior"` campaign (id `fanout-<handle>`) with the PRs in that
window. An unknown account age is never flagged. No text, no model.

How the engine uses it: an unvouched flagged account is HOLD. If trusted projects already vouch for the author
strongly enough to ACCEPT (belief ≥ 0.5), the flag is overridden and the output says so. Behavior flags do not
trigger the endorser discount (section 9): they are weaker evidence than a text campaign. Limits: an old account,
a slow spammer, or many accounts that each send one different PR are not caught.

### Step 2 — Cluster filters

A group of similar PRs is searched with a sliding window, so one early copy or a slightly longer campaign does not
hide the dense part. The part that counts is every PR inside some window where ALL four conditions hold:

| Condition | Threshold | `policy.json` key |
|---|---|---|
| Number of PRs | ≥ 8 | `campaigns.min_prs` |
| Distinct projects | ≥ 5 | `campaigns.min_projects` |
| Time window | ≤ 6 hours | `campaigns.window_hours` |
| Young authors (account < 14 days at PR time) | ≥ 70% | `campaigns.min_young_share` |

Two variations make evasion more expensive:

- **Slow window.** The same test over 72 hours (`campaigns.slow_window_hours`) with twice the PRs and projects
  (`campaigns.slow_factor`).
- **New accounts alone.** If the young share is too low, the new accounts are tested by themselves and need at least
  5 distinct authors (`campaigns.min_young_authors`). Mixing in aged accounts therefore does not switch detection off.

`trustnet benchmark` measures both, with the cases that still get through.

### Step 3 — Campaign score

```
score = 0.4 × min(1, size / 20)
      + 0.3 × min(1, projects / 10)
      + 0.3 × young_share
```

`flagged = True` if `score ≥ 0.6` (`policy.json: campaigns.flag_threshold`).

### Hard negative — legitimate bulk update

A maintainer with an **old account** (> 14 days) sending the same PR to many projects
may produce a high-similarity cluster. It is NOT flagged because the young-account share
will be 0%, driving the score below 0.6.

### Evidence strings (human-readable)

```
"36 PRs, 25 projects, 1h57m window, 100% accounts under 14 days"
```

---

## 5. Naive Baseline (for the lab)

```
naive_score(net, handle) = Σ vouches_across_all_projects
                          − Σ denounces_across_all_projects
```

All projects are weighted equally — no trust graph, no decay, no expiry checks.
Used only as a comparison baseline in `lab.py` to show how much the trust-weighted
approach reduces false positives and resists manipulation.

---

## 6. Policy hash

`load_policy(path=None)` returns `(dict, 12 hex characters)` — the first 12 characters of the
SHA-256 of the policy's canonical JSON. Every output includes this hash so runs are reproducible and judges can
confirm which thresholds were active.

---

## 7. Path to trust (what would move a newcomer to ACCEPT)

For an author who is PROVISIONAL with belief `b`, one more vouch of strength `c` gives
`b' = 1 − (1 − b)(1 − c)`. Setting `b' = accept_threshold` (0.5) gives `c = 1 − (1 − 0.5)/(1 − b)`,
so the vouching project must be trusted by the viewer at `t = c / vouch_weight`. With `b = 0`,
`t = 0.5 / 0.8 = 0.625`, shown as 0.63 (rounded up, never below `trust.min_trust`).
The card lists up to three projects the viewer trusts at least that much, strongest first
(the viewer itself counts, at 1.00). If `t > 1`, one vouch cannot be enough and the card says so.

---

## 8. Campaign advisories (how projects exchange findings)

`trustnet advisory --as PROJ` writes `{format: "trustnet-advisory/1", issuer, issued_at, policy_hash,
campaigns: [{id, authors, pr_ids, projects, score, evidence, embedding_used}]}` for the flagged campaigns only.
No PR text is published. The file is signed with Ed25519 over its canonical JSON (sorted keys, no spaces, without the
`signature` field), using a key from `trustnet keygen`. The issuer's public key is `public_key` in its project record.

When another project imports the file, the engine ignores it, and says why, unless all of these hold:

1. `T = project_trust(viewer, issuer) ≥ trust.min_trust`
2. the issuer publishes a public key and the signature matches it
3. it is at most `advisory.max_age_days` (30) old

A valid advisory that lists the author is a denounce with evidence: strength `vouch_weight × T`, combined with other
denounces as in section 2. An advisory and a denounce from the same project count once, at the stronger value. So an
issuer trusted at 0.63 or more can hold an unvouched account, and one trusted at 0.3 cannot override a strong vouch.

---

## 9. Cost of vouching for campaign accounts

Let `F` be every account flagged by a local campaign or listed in a valid advisory whose issuer is trusted enough to
hold someone on its own (`vouch_weight × T ≥ 0.5`).
When evaluating author `A ∉ F`, any voucher project other than the viewer that also vouched for some account in `F` has its
contribution multiplied by `trust.flagged_endorser_factor` (0.5), as is the limit for everything that arrives through it
(section 2), and the output lists
`discounted: <project> also vouched for a flagged campaign account`. This lowers belief; it never
creates a HOLD by itself. Projects that only received campaign PRs are not affected. It is a heuristic:
an honest project that vouched for one bot loses half the weight of its other vouches.

---

## Summary of all thresholds

| Key | Value | Meaning |
|---|---|---|
| `trust.decay` | 0.6 | Multiplied per hop after the first |
| `trust.max_hops` | 3 | Maximum path length |
| `trust.min_trust` | 0.25 | Paths below this are pruned |
| `trust.vouch_weight` | 0.8 | Scales each vouch/denounce contribution |
| `trust.top_k` | 3 | Max projects used per gate, and max gates used |
| `trust.no_evidence_factor` | 0.5 | Denounce weight when no evidence_url |
| `trust.flagged_endorser_factor` | 0.5 | Vouch weight multiplier for a project that also vouched for a flagged account |
| `trust.vouch_fresh_days` | 730 | Age after which another project's vouch counts less |
| `trust.stale_vouch_factor` | 0.5 | Weight multiplier for such a vouch |
| `decision.hold_threshold` | 0.5 | d must reach this to trigger HOLD |
| `decision.accept_threshold` | 0.5 | b must reach this to trigger ACCEPT |
| `campaigns.similarity_threshold` | 0.85 | Minimum TF-IDF (keyword) similarity to link two PRs |
| `campaigns.embedding_threshold` | 0.76 | Minimum `nomic-embed-text` similarity to one central PR, to report PRs as similar |
| `campaigns.min_prs` | 8 | Minimum PRs in a campaign cluster |
| `campaigns.min_projects` | 5 | Minimum distinct projects |
| `campaigns.fanout_min_projects` | 5 | Projects one new account must hit inside the window to get a behavior flag |
| `campaigns.window_hours` | 6 | Maximum time window in hours |
| `campaigns.min_young_share` | 0.70 | Minimum fraction of young accounts |
| `campaigns.flag_threshold` | 0.6 | Minimum score to flag a campaign |

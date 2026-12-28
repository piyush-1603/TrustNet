# TrustNet

[![CI](https://github.com/piyush-1603/TrustNet/actions/workflows/ci.yml/badge.svg)](https://github.com/piyush-1603/TrustNet/actions/workflows/ci.yml)

> **Decentralized Trust Network for Open-Source Contributions**
> Team Sophons · Hacktoberfest 2026 Hack Day, Sonipat · Problem 7

TrustNet lets open-source projects share vouch and denounce records, decide — each from
their **own point of view** — what to do with a contributor, and detect coordinated spam
campaigns across projects. A contributor with no history is treated as **unknown**, never
as distrusted.

**On a real pull request**, read-only and without any TrustNet server:

```bash
python -m trustnet github --repo ghostty-org/ghostty --pr <number>
```

**See it work, then attack it yourself**, in a browser page that runs this package through Pyodide:

```bash
python demo/build.py          # writes out/demo/index.html; open it in a browser
```

**Results at a glance** (simulated network, seed 42, reproducible with the commands below)

| | |
|---|---|
| Simulated network | 39 projects, 238 accounts, 217 PRs, with planted attacks and 15 newcomers |
| Planted spam campaign | 38 PRs from 20 new accounts across 25 projects: 36 found, no honest PR flagged |
| Reworded spam (`ablation`) | 12 of 12 found when every copy carries the same link; with only the words left, the model reports 8 of 12 as similar and flags nobody |
| Attack lab (`lab`) | 5 of 6 attacks defended; the 6th (a compromised trusted project) is a failing control, reported as such |
| Newcomers | No history means PROVISIONAL (human review), never HOLD |
| Real pull requests | 4,827 from 47 well-known projects, first week of October 2026: 0 flagged; 12 of 12 spam PRs planted among them found ([details](docs/ROADMAP.md#4-measured-on-real-pull-requests)) |
| Attacks on our own code | 34 bugs found and fixed after the hackathon ([list](docs/ROADMAP.md)) |
| Tests | 366 pass without Ollama or internet (1 more needs Ollama) |

Except for the row on real pull requests, all figures come from synthetic data. They are regression results, not evidence of
general attack resistance.

---

## What makes TrustNet different

1. **Every answer is relative to the asking project.** The same pull request can be ACCEPT for one
   project and PROVISIONAL for another. There is no global score and no central server.
2. **Newcomers are unknown, not guilty, and they get a way forward.** No history means PROVISIONAL
   (a review queue), never a block. The decision card also says what would move them to ACCEPT:
   "one vouch from a project you trust at 0.63 or more, for example proj-02 (0.79)".
3. **Brigading does nothing, and neither does inventing friends.** Denounces from projects you do not trust are
   ignored and listed. Everything that reaches you through one project you trust counts for at most that project's
   own word, so it cannot get louder by creating more projects behind it.
4. **Evidence travels, authority does not.** A project that finds a spam campaign publishes an
   advisory file signed with its own key. Another project imports it, and it counts only if the signature
   matches, it is recent, and that project already trusts the issuer. It weighs as much as a denounce, no more.
5. **Vouching for spam costs you.** If a project vouched for an account that is later flagged in a
   campaign, its other vouches count half. Projects that merely received the spam are not penalised.
6. **A real open model, kept in its place.** `nomic-embed-text` (via Ollama) reports PRs that say the same thing in other
   words, but it cannot hold anyone. We tried that, and it held honest beginners whose typo fixes sound alike. Rules in
   `policy.json` make every decision, and every decision shows its trust path.
7. **A second alarm that ignores the text.** One new account opening PRs in five or more projects within
   six hours is flagged even when no two PRs share a word (`python -m trustnet fanout`). A strong vouch from
   a trusted project overrides it, so a vouched newcomer who is just getting started is not held.
8. **An honest benchmark.** The attack lab compares naive counting with TrustNet on six synthetic
   attacks, and includes one where the defense fails by design (a compromised trusted source).
   These are regression fixtures, not general attack-resistance claims.

---

## Table of contents

- [What makes TrustNet different](#what-makes-trustnet-different)
- [Install](#install)
- [Quick start](#quick-start)
- [Use it on GitHub](#use-it-on-github)
- [Commands](#commands)
- [Input data format](#input-data-format)
- [Design decisions](#design-decisions)
- [Problem statement coverage](#problem-statement-coverage)
- [Testing](#testing)
- [What is not built](#what-is-not-built)
- [Responsible use and AI disclosure](#responsible-use-and-ai-disclosure)
- [Project layout](#project-layout)
- [Team](#team)
- [License](#license)

---

## Install

**Requirements:** Python 3.11+, [Ollama](https://ollama.com) (optional — for embeddings)

```bash
git clone https://github.com/piyush-1603/TrustNet.git
cd TrustNet
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt       # or: pip install .   which also adds a `trustnet` command
```

If your Ollama server runs elsewhere, set `TRUSTNET_OLLAMA` to its address (default `http://localhost:11434`).

To enable the `nomic-embed-text` embedding path (optional but recommended for the demo):

```bash
ollama pull nomic-embed-text
```

If Ollama is not running, TrustNet falls back to TF-IDF automatically and says so in the output.

---

## Quick start

Run these from the repository folder, **inside the virtual environment** from the Install step (your prompt starts with `(.venv)`). On macOS plain `python` only exists inside it; outside, use `python3.11`.
For the model path, `ollama serve` must be running in another terminal tab. Without it everything still works with keyword matching and says `embedding_used: false`.

```bash
# 1. Generate a simulated network (30 projects, planted attacks, deterministic)
python -m trustnet simulate --projects 30 --seed 42

# 2. Evaluate a contributor's PR from a specific project's point of view
python -m trustnet evaluate --as proj-01 --pr pr-042

# 3. Detect coordinated spam campaigns
python -m trustnet campaigns

# 3b. Share what one project found, and let another project use it
python -m trustnet keygen --as proj-01 --key proj-01.key
python -m trustnet advisory --as proj-01 --key proj-01.key --out advisory.json
python -m trustnet evaluate --as proj-02 --pr pr-151 --no-local-detection --advisory advisory.json

# 3c. What gives a reworded campaign away: the link it carries, or the open model?
python -m trustnet ablation

# 3d. A spammer who never repeats a word: text-independent behavior flag
python -m trustnet fanout

# 4. Run the adversarial lab (naive vs defended comparison)
python -m trustnet lab

# 4b. Measure the campaign detector on attack variants, including the ones it loses
python -m trustnet benchmark --no-embeddings

# 5. Write a self-contained HTML report (report.html)
python -m trustnet report
```

`simulate`, `evaluate`, `campaigns`, `lab`, `ablation` and `fanout` also accept `--json` for machine-readable output.
Committed outputs of a real run (with the model) are in [`examples/`](examples/); regenerate them with `bash examples/make_examples.sh`.

---

## Use it on GitHub

A project takes part by adding files to its own repository. There is nothing to sign up for.

| File | Content |
|---|---|
| `.github/trustnet.json` | `{"trusts": [{"project": "owner/repo", "weight": 0.9}], "public_key": "..."}` |
| `.github/VOUCHED.td` | Vouches and denounces in the [Vouch](https://github.com/mitchellh/vouch) format that Ghostty uses |
| `.github/trustnet-advisory.json` | Optional: your latest signed campaign advisory |

Then add a workflow. The result appears on the run's summary page.

```yaml
on:
  pull_request_target:
    types: [opened, reopened, edited]
permissions:
  contents: read
  pull-requests: read
jobs:
  trustnet:
    runs-on: ubuntu-latest
    steps:
      - uses: piyush-1603/TrustNet@main
```

- **It only reads.** It never comments, labels, closes or blocks; a person decides.
- **It never runs the pull request's code.** Trust files are read from the default branch, which the PR's author does not control.
- **It says what it could not check.** If GitHub does not answer, the result lists the missing check instead of
  treating it as "nothing found".
- It follows trust links for up to 3 steps and 50 projects, looks at the author's public PRs within 6 hours of this one,
  and with `--scan` also reads recent PRs of up to 20 trusted projects. Set `GITHUB_TOKEN` for `--scan`.

---

## Commands

| Command | What it does |
|---|---|
| `simulate` | Generates a seeded network with planted attacks in `network/` |
| `evaluate --as PROJ --pr ID` | Evaluates PR `ID` from project `PROJ`'s viewpoint |
| `evaluate ... --advisory FILE` | Also imports a campaign advisory; honored only if its issuer is trusted. Repeatable. |
| `evaluate ... --no-local-detection` | Skips the local detector, to show what an imported advisory alone does |
| `github --repo OWNER/REPO --pr N` | Evaluates a real pull request; `--scan` also looks for campaigns in the trusted projects |
| `campaigns` | Finds PRs that share their text, a link or a sentence, and flags coordinated campaigns |
| `keygen --key FILE [--as PROJ]` | Creates a signing key; `--as` adds the public half to that project's record |
| `advisory --as PROJ --key FILE --out FILE` | Publishes the flagged campaigns as a signed advisory file |
| `benchmark` | Measures the campaign detector on 14 attack variants and 8 honest look-alikes |
| `fanout` | Three people, ten different PRs each: shows the text-independent behavior flag and the vouch override |
| `ablation` | One reworded campaign: found by the link it carries, or only reported by the model |
| `lab` | Runs six synthetic attack scenarios (five defended, one failing control); prints naive vs defended decisions |
| `report` | Writes one offline HTML file: a drawn trust map and a searchable explorer of projects, PR decisions with trust paths, campaigns and the lab fixtures |

---

## Input data format

TrustNet reads a folder of plain JSON files (a full description is in [`docs/PLAN.md`](docs/PLAN.md)):

```
network/
  projects/<id>.json   id, name, public_key, trusts [{project, weight}], vouches [{handle, date, evidence_url}],
                       denounces [{handle, reason_code, evidence_url, date, expires}]
  accounts.json        [{handle, created_at}]
  prs.json             [{id, project, author, created_at, title, body, diff_text}]
```

`loaders.py` validates every file and rejects bad input with an error that names the file and field. Only handles,
reason codes, evidence links and dates are stored for a denounce, which keeps personal data to a minimum.

---

## Design decisions

### 1. How does transitive trust work?

Trust from project A to project C through B is computed as:

```
T(A, C)  =  weight(A→B) × weight(B→C) × 0.6
```

The `0.6` decay applies for each hop after the first. Paths longer than 3 hops are
discarded. If multiple paths reach the same target, the **maximum** path value is used —
never the sum. The viewer always trusts itself at `1.0`.

This models real-world wariness: you trust your direct allies most, their allies a bit
less, and you never blindly inherit trust from chains you cannot audit.

### 2. How does trust propagate through the network?

TrustNet performs a bounded best-path search (up to 3 hops, cycle-safe). It computes
belief `b` and disbelief `d` from vouching and denouncing projects:

```
b = 1 − ∏(1 − 0.8 · Tᵢ)   over the strongest projects with Tᵢ ≥ 0.25 that vouch
d = same formula             over projects that denounce
u = max(0, 1 − b − d)       uncertainty; b and d are used as computed, never rescaled
```

Projects reached through the same directly trusted project P count together for at most `0.8 · T(P)`, P's own word.
Without this limit, a project trusted at 0.45 could invent five others that repeat its vouch and turn PROVISIONAL into ACCEPT.

Decision rule:
- the asking project itself denounced the author → **HOLD**; nobody can overrule that
- `d ≥ 0.5` and `d > b` → **HOLD**
- `b ≥ 0.5` → **ACCEPT**
- otherwise → **PROVISIONAL** (review queue)
- member of a flagged text campaign → **HOLD**, or **PROVISIONAL** if trusted projects vouch strongly enough to ACCEPT
- listed in a valid advisory from a trusted project → counts as a denounce with evidence from that project
- flagged by the behavior alarm (see 8) → **HOLD**, unless trusted projects already vouch strongly enough to ACCEPT

All thresholds live in `policy.json` and are our own defaults, tuned on our simulation.

### 3. How are fake denounces handled?

Denounces from projects with trust `T < 0.25` from the viewer are **ignored entirely**
and reported as `"ignored: source not trusted"` in the output. A denounce without an
`evidence_url` counts at half weight, except your own project's; only a web link counts as evidence. An expired denounce
counts zero, and so does one dated after the evaluation. If a project first vouched and later denounced, or the other way
round, only the newer record counts. Handles ignore case, as on GitHub.

This means a brigade of fake projects denouncing an honest contributor has no effect as
long as the viewer does not trust those projects.

### 4. What happens to a brand-new contributor?

A contributor with no vouches and no denounces anywhere in the network gets `PROVISIONAL`.
They are never auto-rejected for lack of history. On GitHub, an owner, member or collaborator of the repository counts as
vouched for by it. `PROVISIONAL` means the project's normal
review process applies — a human looks at the PR. The decision also carries a **path to
trust**: how strong a vouch would lift the author to ACCEPT, and which projects the viewer
trusts enough to give it.

### 5. Where is the decentralization?

The same author can receive **two different decisions** from two different projects,
because each project chooses which other projects it trusts. There is no central
authority. Project A's view of contributor X depends entirely on A's own trust graph —
not on any global score.

### 6. Why is AI text detection alone not enough?

Because honest beginners sound alike and spammers can reword. We measured both.

TrustNet looks for something that new accounts **share** across projects in a short time:

1. nearly all their words (TF-IDF),
2. the same link or the same whole sentence. A spammer can reword everything else, but every copy must carry what it is
   advertising,
3. similar meaning, using `nomic-embed-text` embeddings.

The first two can lead to HOLD, together with account age, project spread and timing. The third is only reported. In our first
run with the real model, meaning alone flagged all 30 beginners who had each fixed a different typo, and no threshold solved
it. Only text a reader can see is compared: hidden comments, invisible characters and look-alike letters are removed first.

How well that works, five random networks per row (`trustnet benchmark --no-embeddings`). "Before" is the hackathon version:

| Scenario | Spam found before | Spam found now |
|---|---|---|
| 38 near-identical PRs in 2 hours | 95% | 95% |
| The same, plus one copy from the day before | 0% | 92% |
| Spread over 10 hours | 0% | 95% |
| Spread over 2 days | 0% | 66% |
| 15 aged accounts mixed in | 0% | 86% |
| Different text every time, 10 projects per account | 100% | 100% |
| Random hidden text (HTML comment) in every copy | 0% | 95% |
| Look-alike letters and invisible characters | 0% | 95% |
| 60 random visible words in every copy | 0% | 100% |
| Every PR reworded, all with the same link | 0% | 100% |
| Spread over 10 days | 0% | 6% |
| Only old accounts, only 4 projects, or every PR reworded without a link | 0% | 0% |

No honest PR is flagged in seven of the eight honest scenarios, among them typo fixes, similar beginner tasks and people who
use the same coding tool. The eighth is a workshop where 25 beginners send the same text to 25 projects: it is flagged,
because it looks exactly like a campaign.

**On real pull requests** the question we can answer is how much ordinary traffic gets flagged: 0 of 4,827 PRs that people
sent to 47 well-known projects in the first week of October 2026. Only 47 of them came from accounts under 14 days old, and
nobody has labelled the spam, so this says little about how much real spam would be found
([method and limits](docs/ROADMAP.md#4-measured-on-real-pull-requests)).

All trust and campaign decisions are made by **deterministic rules** in `policy.json`, which keeps the system auditable.

### 7. How do projects exchange trust information?

Two ways, both without a central server. First, every project's vouch and denounce lists are
public files that other projects read, weighted by how much the reader trusts the owner.
Second, a project that detects a campaign can publish an **advisory** (`trustnet advisory`):
a small JSON file with the flagged accounts and the evidence, signed with the project's Ed25519 key. The public key
is in the project's own record, so changing it there also revokes old advisories. A project that imports the file
(`evaluate --advisory`) checks the signature and age (30 days at most), then weighs it by its trust in the issuer:
trust of 0.63 or more is enough to hold an account nobody vouches for. Otherwise the output says why it was ignored.

### 8. What if the spammer writes a different PR every time?

The text detector sees nothing, so there is a second, text-independent alarm: one account under 14 days
old that opens PRs in at least five different projects within six hours is flagged (`fanout_min_projects`
in `policy.json`). An unvouched flagged account is held for review. An account that trusted projects
already vouch for strongly enough to ACCEPT is not held, so honest newcomers are protected, and a flag
never costs the people who vouched. It does not catch an old account, a patient spammer who spreads PRs
over days, or many accounts that each send one different PR.

### 9. What stops projects from vouching for spammers or colluding?

Trust is relative to the viewer, so colluding projects only affect people who already trust
them. Within a viewer's own trust graph, a project that vouched for an account later flagged in a
campaign has its other vouches discounted (`trust.flagged_endorser_factor`, default 0.5).
Projects that only received the spam are not penalised. Another project's vouch counts half once it is more
than two years old, because accounts change hands. The lab includes one case that still defeats the defense: a project
the viewer trusts strongly that turns malicious.

---

## Problem statement coverage

| Requirement (Problem 7) | Where it is covered |
|---|---|
| Public vouch and denounce records per project | `.github/VOUCHED.td` on GitHub, or `network/projects/<id>.json`, both validated |
| Projects exchange trust information | Trust edges between projects, plus signed campaign advisories (`keygen`, `advisory`, `--advisory`) |
| Identify suspicious patterns across projects | Campaign detector (shared text, link or sentence, project spread, time window, account age) and a text-independent fan-out flag for one new account across many projects |
| Detect coordinated spam campaigns | `campaigns`; `benchmark` measures 14 ways to run or hide one |
| No central authority | Decisions are computed per viewer from public files; advisories only count from trusted issuers |
| Fair evaluation of new contributors | PROVISIONAL, never HOLD for lack of history; path-to-trust hint |
| Do not exclude legitimate newcomers | 15 simulated newcomers: 0 HOLD; legitimate bulk bump not flagged |
| Malicious denounces | Untrusted sources ignored; evidence and expiry matter |
| Transitive trust (A trusts B trusts C) | Best path, 0.6 decay per hop, 3 hops, never summed |
| Why AI-text detection alone is not enough | Behavior signals (similarity, account age, spread, timing) |
| Simulated network of 20-50 projects | `simulate` makes 39 projects. The organizers provide no data, so the demo runs on our simulation. |

---

## Testing

```bash
pytest -q          # 366 tests, no Ollama or internet needed
```

CI runs the same command on every pull request (Python 3.11). Tests cover the trust formulas and every decision
rule (including the newcomer, brigade and expiry cases), the loaders' validation, the campaign detector and its
thresholds, advisories, the behavior alarm, the lab, the report, and the command-line interface. The model call is
mocked in tests so CI never depends on Ollama; one extra test (`tests/test_ablation.py`) calls the real model and is
skipped when Ollama is not running. The proof that the real model was used is in `examples/`
(`campaigns.json` shows `embedding_used: true`, `ablation.json` shows `model_available: true`), and `make_examples.sh` refuses to finish otherwise.

---

## What is not built

- **Real-world spam detection rate:** on real data we only measured how much gets flagged. Nobody has labelled those pull
  requests, so we cannot say how much real spam is found. Few projects publish trust links yet, so there is no real
  trust network to measure either.
- **Cohort bursts:** many new accounts that each send a single, different PR to a different project are not
  detected. Only one account hitting many projects, or near-identical text, is.
- **Reworded spam without a link:** if every copy is reworded and they share no link or sentence, nobody is held. The model
  can only report that they sound alike.
- **Slow or bought accounts:** campaigns spread over many days, or run from old accounts, mostly get through.
  See the full list of limits in [`docs/ROADMAP.md`](docs/ROADMAP.md).
- **Calibrated thresholds:** All numbers in `policy.json` are our own defaults, tuned on our own
  simulation.

---

## Responsible use and AI disclosure

- **Data:** the repository holds only simulated and hand-made data, plus totals from the real-data measurement; the script
  keeps what it downloads outside the repository. `trustnet github` reads public GitHub data for the PR
  you name, stores nothing, and never posts comments, issues or labels. No secrets are stored in the repository.
- **Decisions are triage, not verdicts:** nothing is auto-rejected. HOLD sends a PR to a human; a denounce needs
  evidence to count fully and can expire.
- **Runtime model:** `nomic-embed-text` (open-weight), run locally through Ollama. It only supplies a similarity score.
- **AI coding assistants used during development** (declared in each pull request): Claude Code, OpenAI Codex and
  Antigravity. Every team member is expected to explain the code.

---

## Project layout

```
trustnet/             Python package
  models.py           dataclasses: Project, Account, PR, Network, Decision, Campaign
  loaders.py          load_network(path) -> Network, load_policy() -> (policy, hash)
  trust.py            project_trust, evaluate_author, evaluate_pr, naive_score
  advisory.py         build, sign, load and verify campaign advisories
  github.py           evaluate a real pull request (read-only GitHub client)
  vouchfile.py        reads Ghostty-style VOUCHED.td files
  benchmark.py        campaign detector on 22 attack and look-alike scenarios
  visible.py          what a reader sees: drops hidden text and look-alike letters before comparing
  similarity.py       TF-IDF + nomic-embed-text cosine similarity (batched, with fallback)
  campaigns.py        text-campaign detector and the text-independent behavior (fan-out) alarm
  ablation.py         one reworded campaign: its shared link against the model
  fanout_demo.py      demo of the behavior alarm and the vouch override
  lab.py              adversarial lab (naive vs defended, six scenarios)
  simulate.py         seeded network generator
  report.py           offline HTML report (searchable explorer, light and dark)
  graph.py            the report's trust map, drawn as plain SVG
  cli.py, __main__.py command-line interface (python -m trustnet)
policy.json           every numeric threshold, with a hash printed in outputs
action.yml            GitHub Action wrapper around `trustnet github`
demo/                 the interactive demo page (build.py makes one HTML file)
scripts/measure_real.py  how often real pull requests get flagged (totals only)
tests/                366 tests: trust, loaders, models, campaigns, similarity, advisory, ablation,
                      fanout, lab, simulate, report, CLI, and four hand-made fixture networks
docs/
  PLAN.md             build plan, data contract, decision log
  DESIGN.md           every formula and threshold, with the measured calibration table
  ROADMAP.md          problem analysis, bugs found, known limits, next steps
  DEMO.md             8-minute demo script with fallbacks
  SLIDES.md           presentation outline
  MENTOR_NOTES.md     organizer Q&A (what was and was not answered)
  progress/           one log per team member
examples/             real pipeline input and output, committed from make_examples.sh
.github/              CI workflow (Python 3.11, pip install, pytest -q) and the pull request template
```

---

## Team

| Person | Role |
|---|---|
| Shaurya Pratap Singh | Trust engine, integration, merges |
| Anubhav Jaiswal | Similarity, campaign detection, adversarial lab |
| Piyush Tharwani | Simulator, HTML report, CLI, examples |
| Arnav Gupta | CI, docs, fixtures, submission |

**Model used:** `nomic-embed-text` (open-weight) via [Ollama](https://ollama.com).
All trust decisions are deterministic rules; the model only provides a similarity score.

---

## License

MIT. See [LICENSE](LICENSE).

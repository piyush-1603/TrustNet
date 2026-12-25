# TrustNet — 8-Minute Demo Script

Hacktoberfest 2026 Hack Day, Sonipat · Team Sophons · Problem 7

**Presenter:** Run through this top to bottom. Times are targets, not hard stops.
**Fallbacks** are marked 🔴 — if something breaks, jump straight to the fallback.

---

## Before you go up (checklist — do this 15 min before demo)

- [ ] `cd TrustNet && source .venv/bin/activate`
- [ ] `python -m trustnet simulate --projects 30 --seed 42` — confirm it finishes
- [ ] `ollama list` — confirm `nomic-embed-text` is listed (Ollama must be running: `ollama serve`)
- [ ] `python -m trustnet keygen --as proj-01 --key proj-01.key`, then `python -m trustnet advisory --as proj-01 --key proj-01.key --out advisory.json` — creates the file used in 3f
- [ ] Open the HTML report in a browser tab (generated in the step above)
- [ ] Font size in terminal ≥ 18pt, browser zoom ≥ 125%
- [ ] Have `examples/` folder open in a second tab as backup

---

## Segment 1 — Hook (0:00 – 0:45)

**Say:**
> "Imagine you wake up and find 38 identical pull requests have hit 25 of your
> projects in the last two hours. Each maintainer saw only one — but together,
> it's a coordinated spam campaign. How do you stop it without closing the door
> on every new contributor?"

**Action:** Show the terminal. Nothing to run yet — just talk.

---

## Segment 2 — Stakes (0:45 – 1:30)

**Say:**
> "The naive answer is to block anyone with no history. But that punishes
> newcomers who haven't done anything wrong. TrustNet separates the two:
> a newcomer with no record gets PROVISIONAL — a human reviews the PR —
> while a confirmed campaign member gets HOLD. And crucially, every project
> makes its own decision. The same author can get two different answers from
> two different projects. That's decentralization."

---

## Segment 3 — Live run (1:30 – 4:30)

### 3a. Generate the network (1:30 – 2:00)

```bash
python -m trustnet simulate --projects 30 --seed 42
```

**Say:**
> "This seeds a network of 30 projects with trust edges, honest accounts,
> 15 newcomers, and planted cases: a spam campaign, a legitimate
> dependency bump, a denounce brigade, a sybil clique, and a bad actor
> a trusted project denounced.
> Same seed always gives identical output — fully reproducible."

🔴 **Fallback:** `ls examples/network/` — point to the pre-generated folder.

---

### 3b. Evaluate a newcomer (2:00 – 2:45)

```bash
python -m trustnet evaluate --as proj-01 --pr pr-203
```

**Say:**
> "This newcomer has no vouch and no denounce anywhere. Belief is 0,
> disbelief is 0, uncertainty is 1. The decision is PROVISIONAL.
> They are never blocked just for being new. And the card tells them the way
> forward: which trusted projects could vouch for them, and how strongly."

**Point to output lines:**
```
PR pr-203  |  Author: newcomer-00  |  Viewer: proj-01
Decision     : PROVISIONAL
Belief       : 0.00   Disbelief: 0.00   Uncertainty: 1.00
Reasons      : unknown to the projects this viewer trusts: provisional review, not a rejection
Path to trust: to reach ACCEPT: one vouch from a project proj-01 trusts at 0.63 or more, for example proj-01 (1.00), proj-02 (0.79), ...
```

🔴 **Fallback:** run the same command with `--network examples/network` (the pre-generated data).

---

### 3c. Same author, two projects (2:45 – 3:15)

```bash
python -m trustnet evaluate --as proj-01 --pr pr-001
python -m trustnet evaluate --as proj-05 --pr pr-001
```

**Say:**
> "Same PR, same author, two different answers — because proj-01 and proj-05
> have different trust graphs. This is the decentralization. There is no
> central authority. Each project decides for itself."

🔴 **Fallback:** Show side-by-side cards in the HTML report (already open in browser).

---

### 3d. Brigade ignored (3:15 – 3:45)

```bash
python -m trustnet evaluate --as proj-01 --pr pr-002
```

**Say:**
> "Five fake projects denounce this author. Watch the output — every one
> of them is listed as 'ignored: source not trusted'. The decision doesn't
> move. You can't brigade someone by creating fake projects."

**Point to output lines:**
```
Decision     : ACCEPT
Ignored      : ignored: source not trusted: fake-brigade-00 (denounce); ... fake-brigade-04 (denounce); ...
```

🔴 **Fallback:** same command with `--network examples/network`, or `cat tests/fixtures/brigade/labels.json`.

---

### 3e. Campaign detection (3:45 – 4:30)

```bash
python -m trustnet campaigns
```

**Say:**
> "The campaign detector found one flagged cluster: 36 PRs, 25 projects,
> under 2 hours, every author with an account younger than 14 days.
> Score 1.00 — above the 0.6 threshold. Every author in that cluster
> gets HOLD, even if their individual PR looks fine.
> The legitimate dependency bump is not flagged — old account, vouched maintainer."

**Point to:**
```
campaign-...  [FLAGGED]  score=1.00
  * 36 PRs, 25 projects, 1h57m window, 100% accounts under 14 days
  * Connected by keyword similarity >= 0.85; embedding_used=true
```

🔴 **Fallback:** `cat examples/campaigns.json` — show the pre-run output.

---

### 3f. Evidence travels, authority does not (4:30 – 5:15)

```bash
python -m trustnet keygen --as proj-01 --key proj-01.key
python -m trustnet advisory --as proj-01 --key proj-01.key --out advisory.json
python -m trustnet evaluate --as proj-02 --pr pr-151 --no-local-detection
python -m trustnet evaluate --as proj-02 --pr pr-151 --no-local-detection --advisory advisory.json
python -m trustnet evaluate --as proj-03 --pr pr-151 --no-local-detection --advisory advisory.json
```

**Say:**
> "proj-01 found the campaign and published an advisory: a small file with the flagged
> accounts and the evidence. proj-02 never ran the detector. Without the file it says
> PROVISIONAL. With the file, HOLD — because proj-02 trusts proj-01. proj-03 does not trust
> proj-01, so it ignores the same file and says why. Evidence travels between projects,
> but only along trust. A fake project can't use this to get anyone held."

**Point to output lines:**
```
proj-02 with advisory : HOLD   listed in campaign advisory ... from proj-01 (trust 0.69, path proj-02 > proj-01)
proj-03 with advisory : PROVISIONAL   ignored: advisory from proj-01 (source not trusted)
```

🔴 **Fallback:** `cat examples/advisory.json`, then `cat examples/evaluate_with_advisory.json`.

---

### 3g. A spammer who never repeats a word (5:15 – 5:50)

```bash
python -m trustnet fanout
```

**Say:**
> "What if the spammer uses AI to write a completely different PR every time? Text matching sees
> nothing. So there is a second alarm that ignores the words and watches behavior: one new account,
> five or more projects, a few hours. Three people each sent ten different PRs to ten projects.
> The unvouched new account is held. The old, vouched maintainer is untouched. The new account that
> a trusted project vouches for is flagged but not held, because the vouch overrides it. We protect
> honest newcomers."

**Point to:**
```
fresh-ai-user      3 days old, nobody vouches          behavior: FLAGGED     -> HOLD
busy-maintainer  600 days old, vouched by the viewer   behavior: not flagged -> ACCEPT
eager-newcomer     4 days old, vouched by the viewer   behavior: FLAGGED     -> ACCEPT  (flag overridden by trusted vouches)
```

🔴 **Fallback:** `cat examples/fanout.json`. Needs no Ollama.

---

## Segment 4 — Lab & synthetic regressions (5:50 – 6:30)

```bash
python -m trustnet lab
```

**Say:**
> "The lab evaluates synthetic regression scenarios comparing a naive
> baseline against our defended system. Naive counting fails across all six
> fixtures. TrustNet evaluates categorical decisions:
>
> 1. Brigade: ACCEPT stays ACCEPT — untrusted denounces are ignored.
> 2. Sybil clique: PROVISIONAL stays PROVISIONAL — mutual vouches outside our trust graph gain nothing.
> 3. Trust laundering: PROVISIONAL stays PROVISIONAL — hops beyond 3 are pruned.
> 4. Collusive PR swarm: PROVISIONAL moves to HOLD — campaign detector flags the coordinated ring.
>
> 5. Sock-puppet echo: PROVISIONAL stays PROVISIONAL — a weakly trusted project invents nine others, but they count for no more than its own word.
>
> And we are completely transparent about our boundary:
> 6. Compromised trusted source: If a directly trusted partner is compromised,
> the author moves from PROVISIONAL to ACCEPT. The defense fails here until
> evidence or denounces emerge. These are synthetic regression fixtures,
> not general attack-resistance guarantees, and knowing the system's boundary is essential."

**Point to the BEFORE → AFTER columns and "Defense goal met" in the table `lab` prints:**

```
| Attack                    | Naive BEFORE → AFTER | Defended BEFORE → AFTER   | Defense goal met |
| brigade-denounce          | ACCEPT → HOLD        | ACCEPT → ACCEPT           | True             |
| sybil-clique              | PROVISIONAL → ACCEPT | PROVISIONAL → PROVISIONAL | True             |
| trust-laundering          | PROVISIONAL → ACCEPT | PROVISIONAL → PROVISIONAL | True             |
| collusive-cluster         | PROVISIONAL → ACCEPT | PROVISIONAL → HOLD        | True             |
| sock-puppet-echo          | PROVISIONAL → ACCEPT | PROVISIONAL → PROVISIONAL | True             |
| trusted-source-compromise | PROVISIONAL → ACCEPT | PROVISIONAL → ACCEPT      | False (explicit limitation) |
```

🔴 **Fallback:** Show the lab table in the HTML report (open in browser, scroll to Lab section).

---

## Segment 5 — Model and close (6:30 – 7:30)

### Open the HTML report

```bash
python -m trustnet report --out report.html
open report.html        # macOS; use xdg-open on Linux
```

**Say:**
> "The report is one file that works offline. Search any project and see its
> vouch, denounce and trust lists. Click any PR to see the decision, the trust
> path behind it and the reasons, including 'ignored: source not trusted' for
> fake denouncers. The campaign findings show the evidence, and the last
> section shows the six attack fixtures, including the one we lose."

**Then say:**
> "The model we use is nomic-embed-text — open-weight, runs locally
> through Ollama. It reads each PR's title, description and a short view of
> the change, and gives a similarity score. All trust decisions are
> deterministic rules; the model never decides alone.
> If Ollama is down, we fall back to TF-IDF and say so in the output —
> you can see 'embedding_used: false' in that case."

```bash
python -m trustnet ablation
```

> "Can a spammer just reword the message? Here is one message, reworded twelve ways, from twelve new accounts to
> twelve projects. Keyword matching sees nothing. But every copy still has to carry the link it is advertising, and that
> gives all twelve away, without any AI. If there is no link, the model can tell us that the texts mean the same thing. We only
> report that and hold nobody for it: when we let the model decide, it held thirty beginners who had fixed different typos."

**Point to:**
```
Every copy carries the same link, no model   : 12 of 12 flagged, 0 ordinary PRs wrongly flagged
Only the words are left, no model            : 0 of 12 flagged
Only the words are left, nomic-embed-text    : 8 of 12 reported as similar (never flagged for that alone)
```

🔴 **Fallback:** `cat examples/ablation.json`. If Ollama is down the model line says "unavailable" — say so; do not claim a model result.

> "Tests cover every decision rule, the TF-IDF fallback, the campaign
> detector, and the full lab. CI runs on GitHub Actions with Python 3.11.
> There is no web server, by design. `trustnet github` reads real pull requests and
> VOUCHED.td files, but it only reads: it never comments, closes or blocks."

---

## Segment 6 — Buffer / Q&A prep (7:30 – 8:00)

Use this time to switch to the browser report if judges want to see it,
or to run any command a judge asks for. See Q&A cards below.

---

## Judge Q&A cards

| Question | One-line answer | Point to |
|---|---|---|
| If A trusts B and B trusts C, how much does A trust C? | `0.9 × 0.9 × 0.6 = 0.486` — multiply weights, 0.6 decay per hop after the first, max 3 hops | `docs/DESIGN.md §1` |
| How do you stop fake denounces? | Denounces from projects with trust < 0.25 are ignored. You see them listed as "ignored: source not trusted" | Brigade output in terminal |
| What happens to a brand-new contributor? | Belief=0, disbelief=0, uncertainty=1 → PROVISIONAL. Never HOLD just for being new | Newcomer eval output |
| Why not just detect AI-written text? | Honest beginners sound alike: our model held 30 people who had fixed different typos. So similar meaning is only reported; a shared text, link or sentence is the evidence | `docs/DESIGN.md §4` |
| Where is the decentralization? | Same PR, two projects, two decisions. No central authority. Each project picks who it trusts | 3c output in terminal |
| Which model and why? | `nomic-embed-text` via Ollama — open-weight, local, no API key, falls back to TF-IDF if down | `HACKATHON.md` |
| What about false positives & attacks? | 0 of 4,827 real PRs were flagged, but few came from new accounts, and a workshop that sends the same text everywhere is still flagged. In the lab, naive counting loses all 6 attacks; TrustNet defends 5, and the 6th (a compromised trusted ally) is a documented limit | Lab table, `docs/SLIDES.md` Slide 7 |
| What if projects collude? | Collusive-cluster scenario in the lab. Everything that arrives through one trusted project counts for at most that project's own word | Lab table, `docs/DESIGN.md §2` |

---

## Fallback ladder (if everything breaks)

1. **Ollama down** → TF-IDF fallback runs automatically; output says `embedding_used: false`. Keep going.
2. **Simulate fails** → `ls examples/network/` and use the pre-generated data.
3. **CLI broken** → Open `examples/report.html` in the browser and walk through it.
4. **Browser broken** → `cat examples/campaigns.json` and `cat examples/lab.json` in the terminal.
5. **Total failure** → Walk through `docs/DESIGN.md` on screen and explain the formulas verbally. The judges are evaluating understanding, not just live output.

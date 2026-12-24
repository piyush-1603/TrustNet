# Problem analysis, status and roadmap

Written after the hackathon (December 2026). `PLAN.md` is the hackathon plan and data contract; this file is what
came next: what the problem asks for, what we got wrong, what changed, and what is still open.

## 1. What the problem asks

Spam campaigns hit many projects at once, but each project sees only its own pull requests. The task is to let
projects share what they know **without** a central authority, and **without** punishing people nobody knows yet.
Those goals pull against each other: every rule that catches spammers faster can also hurt a newcomer, and every
shared signal can also be used as a weapon.

| Requirement | Hackathon version | Now |
|---|---|---|
| Public vouch and denounce records | Own JSON format only | Also reads real `VOUCHED.td` files (Ghostty's Vouch format) |
| Projects exchange trust information | Files copied by hand, unsigned | Read directly from each project's repository; advisories are signed and expire |
| Suspicious patterns across projects | Simulated data only | Also a real author's public PRs across GitHub |
| Detect coordinated campaigns | Easy to hide from (section 2) | Sliding fast and slow windows; measured on 15 scenarios |
| No central authority | Yes | Yes. GitHub hosts the files, but no TrustNet server exists |
| Fair to newcomers | No history is never HOLD | Same, and a vouched person cannot be framed into HOLD |

Answers to the problem's design questions are in the README under "Design decisions".

## 2. Bugs found by attacking our own code

Each one was reproduced first, then fixed, and is now a test (`tests/test_hardening.py`, `tests/test_advisory.py`).

| # | Attack or input | Result before | Now |
|---|---|---|---|
| 1 | Post one copy of the spam a day early | 0 of 38 spam PRs found | Campaign found |
| 2 | Spread the campaign over 10 hours | 0 found | Campaign found |
| 3 | Mix in aged accounts | 0 found | Campaign found |
| 4 | Write an advisory in a trusted project's name | Innocent person HOLD | Ignored: bad signature |
| 5 | Six-year-old advisory from an issuer trusted at 0.26 | Overrode the viewer's own vouch | Expires after 30 days; weighed like a denounce |
| 6 | Copy a vouched newcomer's PR from nine throwaway accounts | Newcomer HOLD | PROVISIONAL, with the reason |
| 7 | Denounced as `BadGuy`, PR from `badguy` | Denounce missed | Handles ignore case |
| 8 | Denounce dated in the future | Counted | Ignored until its date |
| 9 | A project's own denounce without a link | Counted half, no HOLD | Counts fully for that project |
| 10 | Mistyped project name | A normal-looking PROVISIONAL | Error |
| 11 | Number as a PR title, or a time without a zone | Detector crashed | Clear error, or read as UTC |
| 12 | `NaN` in `policy.json` | Accepted | Rejected |
| 13 | Terminal control codes in a handle | Printed as is | Rejected |

## 3. Known limits

These are open problems, not oversights. The benchmark keeps the first four visible.

- **Bought or old accounts** are not caught by campaign detection. Account age is the main signal, and it can be bought.
- **Very slow campaigns** (days to weeks) mostly get through.
- **Beginner workshops** that send the same text to many projects look exactly like a campaign and are flagged.
  HOLD asks a person to look; it must never close a PR automatically.
- **Fully reworded spam** needs the embedding model; keyword matching finds none of it.
- **A trusted project that turns malicious** can still get someone accepted (the lab's failing control).
- **Framing an unvouched newcomer** by copying their PR still gets them held for review. It also halves the weight of
  other vouches from projects that vouched for a framed person.
- **Thresholds** are tuned on synthetic data. No real-world accuracy has been measured.

## 4. Next steps, most useful first

1. Measure on real public PRs, with handles removed, and publish the failures too.
2. Ask one real maintainer to run the Action for a month and record where it was wrong.
3. Regenerate `examples/` with the embedding model (`bash examples/make_examples.sh`), then host `report.html` on GitHub Pages.
4. Vouches that fade with time, so trust has to be kept up.
5. Limit how much a tight group of projects that all trust each other can add (the collusion cap).

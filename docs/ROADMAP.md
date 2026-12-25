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
| Detect coordinated campaigns | Easy to hide from (section 2) | Fast and slow windows, only visible text compared; measured on 22 scenarios |
| No central authority | Yes | Yes. GitHub hosts the files, but no TrustNet server exists |
| Fair to newcomers | No history is never HOLD | Same, and a vouched person cannot be framed into HOLD |

Answers to the problem's design questions are in the README under "Design decisions".

## 2. Bugs found by attacking our own code

Each one was reproduced first, then fixed. Rows 1 to 13 are from the first round, 14 to 30 from the second,
and 31 to 34 from the first run with the real embedding model.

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
| 14 | You denounce someone, three trusted projects vouch | ACCEPT | HOLD: your own denounce is final for you |
| 15 | You vouch for someone, later denounce them | ACCEPT | HOLD: the newer record counts |
| 16 | A project trusted at 0.45 invents five projects that repeat it | Stranger ACCEPT, or innocent person HOLD | No effect: they count for at most its own word |
| 17 | A denounce with `" "` as its evidence link | Counted as proven | Counts half |
| 18 | Frame one person you vouched for | All your other vouches halved | Your own vouches never lose weight |
| 19 | Different hidden HTML comment in every spam copy | 0 found | Campaign found |
| 20 | Look-alike letters or invisible characters in the spam | 0 found | Campaign found |
| 21 | 25 beginners keep the title "Update README.md" | All flagged as a campaign | None flagged |
| 22 | A new student opens PRs in six of their own repositories | HOLD | PROVISIONAL: only other people's projects count |
| 23 | A newly installed app opens PRs in six projects | HOLD | Not treated as a spammer |
| 24 | The repository's own maintainer opens a PR | PROVISIONAL, "unknown" | ACCEPT: GitHub's role counts as the project's vouch |
| 25 | A trusted project lists 60 junk trust links | Other projects never read | Most trusted read first, hopeless links skipped |
| 26 | Spam accounts named `z...` in a busy network | Age never looked up, not found | Nearest in time looked up first |
| 27 | One trusted project publishes a malformed file (200,000 brackets, a 400-digit weight, a date in year 1) | Evaluation crashed for everyone who trusts it | File skipped with a warning |
| 28 | A 50 MB vouch file | Read completely | Stops at 1 MB with a warning |
| 29 | 50 projects that all trust each other | About 1 second per decision, growing with the cube | Under 0.01 seconds |
| 30 | Reading the HTML report | It said there was no GitHub support and advisories were unsigned | Corrected |
| 31 | Model on: 30 newcomers each fix a different typo | All 30 flagged, because similarity was chained through in-between texts | None flagged: similar meaning is reported, never held |
| 32 | Edit a pull request into spam after the Action checked it | Never checked again | The Action runs again on every edit |
| 33 | Our own claim that the model finds 12 of 12 reworded spam PRs | True only when all copies contain the same code change | Corrected: the shared change was the evidence, not the model |
| 34 | Random visible words, or rewording, around the same advertised link | 0 found without the model | Campaign found: the link or sentence gives it away |

## 3. Known limits

These are open problems, not oversights. The benchmark keeps the first four visible.

- **Bought or old accounts** are not caught by campaign detection. Account age is the main signal, and it can be bought.
- **Very slow campaigns** (days to weeks) mostly get through.
- **Beginner workshops** that send the same text to many projects look exactly like a campaign and are flagged.
  HOLD asks a person to look; it must never close a PR automatically.
- **Fully reworded spam** that shares no link or sentence is only reported by the model, never held.
- **A trusted project that turns malicious** can still get someone accepted (the lab's failing control).
- **Framing an unvouched newcomer** by copying their PR still gets them held for review. It also halves the weight of
  other vouches from projects that vouched for a framed person.
- **Renamed repositories:** trust is given to a name. If a project is renamed and someone else takes the old name, they
  inherit the trust until the list is updated.
- **Thresholds** are tuned on synthetic data. Section 4 measures how much real traffic they flag, not how much spam they find.

## 4. Measured on real pull requests

`scripts/measure_real.py` reads the pull requests that 50 well-known projects received from 1 to 7 October 2026, during
Hacktoberfest. It uses GitHub's public search, stores the download outside the repository and prints totals only. Keyword matching,
default policy:

| | |
|---|---|
| Pull requests read | 7,672 |
| Left out: sent by the project's own members, or by apps | 2,845 |
| Evaluated | 4,827 from 2,084 people in 47 projects |
| Of these, from accounts under 14 days old | 47 |
| **Flagged** | **0** |
| Flagged if we pretend that a random 10%, 30% or 50% of the people are new (15 draws) | 0 |
| Flagged if we pretend that every account is new | 0 |
| Check: 12 spam PRs planted in the same traffic | 12 found, no real PR flagged with them |
| People who sent PRs to 5 or more of these projects in the whole week | 3 |

What this shows: in ordinary traffic, unrelated people do not send matching text, links or sentences to five projects within six
hours, so the detector stays quiet even without the account-age rule. Of 32,146 different links and sentences, two came close:
the footer of a coding tool and GitHub's address for pasted images. We then put the few everyday sites on an ignore list, so
the last row is no longer an independent test of the link rule.

**The embedding model on the same data.** It only reports PRs as similar in meaning and flags nobody. Every account counts as new,
and 12 reworded spam PRs without a common link are planted in each half of the week. The threshold was chosen on the first half:

| Threshold | First half: real PRs reported | Reworded spam reported | Second half: real PRs reported | Reworded spam reported |
|---|---|---|---|---|
| 0.72 | 202 of 2,136 | 10 of 12 | 146 of 2,691 | 4 of 12 |
| 0.74 | 0 | 9 of 12 | 0 | 4 of 12 |
| **0.76** | **0** | **8 of 12** | **0** | **8 of 12** |
| 0.78 | 0 | 8 of 12 | 0 | 8 of 12 |
| 0.80 (before) | 0 | 0 | 0 | 0 |


What it does not show:

- **How much real spam it finds.** Nobody labelled these PRs, and we saw no campaign across these projects that week.
- **That new accounts are safe from false flags.** 47 is a small number: with 0 of 47 flagged, the true rate could still be
  about 6% (95% confidence).
- **How it does elsewhere.** These are large, well-moderated projects, and PRs that GitHub removed as spam are missing.

Account ages are estimated from account numbers, which GitHub gives out in order, using 42 accounts with known dates.

## 5. Next steps, most useful first

1. Ask one real maintainer to run the Action for a month and record where it was wrong. This is the only way to learn how much
   real spam it finds.
2. Publish the demo page (`demo/`), so that people can try the detector without installing anything. It is built and tested;
   `.github/workflows/pages.yml` publishes it, by hand only, once GitHub Pages is switched on in the repository settings.
3. Label a sample of real spam by hand (for example PRs that projects marked `spam` or `invalid`) and measure detection on it.
4. Accept an optional repository number next to the name in `trustnet.json`, so a renamed repository cannot be impersonated.

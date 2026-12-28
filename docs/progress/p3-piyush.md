# Progress: Person 3, Piyush (simulator, report, CLI, examples, repo owner)

Owner of this file: Piyush only. Add one log entry per PR, newest at the bottom.

## Checklist
- [ ] Owner steps: invite Shaurya, Anubhav, Arnav as collaborators (or they fork); branch protection on `main` (require PR; require CI once it exists)
- [x] simulate.py: seeded generator, ~30 projects, honest accounts, 15 newcomers, normal PRs
- [x] planted: spam campaign (~38 reworded PRs, ~20 new accounts, ~25 projects, 2 h)
- [x] planted: legitimate bulk dependency bump to 10 projects
- [x] planted: 5 fake projects denouncing an honest author
- [x] planted: sybil clique vouching for a spammer
- [x] labels.json written; same seed gives identical files
- [x] cli.py: simulate, evaluate, campaigns, lab, report (+ --json), plus trustnet/__main__.py so `python -m trustnet` works
- [x] report.py: one HTML file, decision cards with text labels, SVG trust graph, light and dark, phone width
- [x] examples/make_examples.sh run for real; real input and outputs committed

## Log
Format: `date time | PR title | what changed | what is next | gotchas`

2026-10-31 23:25 | simulator, CLI, HTML report, and real examples | Implemented simulate.py with 4 planted attack scenarios and labels.json, cli.py and __main__.py supporting all 5 commands, self-contained responsive report.py with SVG trust graph and light/dark mode, test suite (40 tests passing), and generated real examples/ | Awaiting PR review & merge, then integration with Person 1 (trust.py) and Person 2 (campaigns.py, lab.py) | rng.sample size bound in simulate.py fixed for n_projects < 10
2026-10-31 23:55 | integrate engine, lab results, embeddings default, and regenerated examples | Integrated real trust, campaigns, and lab modules; removed all mock fallbacks; updated cmd_lab to print markdown/json and report._section_lab to format BEFORE->AFTER and defense goal met table; made embeddings default with make_examples.sh verification and lab step; added denser vouches, trusted vouch for brigaded author, and trusted-denounce HOLD planted case; all 155 tests passing across entire repo | Ready for review and merge | lab.run() scenarios dict structure handled cleanly in report
2026-12-24 | hardening, signed advisories, GitHub support, benchmark | Attacked our own code and fixed 13 bugs (docs/ROADMAP.md), each with a test; advisories are signed and expire; `trustnet github`, VOUCHED.td reader and action.yml; `trustnet benchmark` with 15 scenarios | Real-data measurement; regenerate examples/ with Ollama | examples/ still come from the hackathon run: they predate signing and the new policy hash
2026-12-25 | second hardening round, trust map, real-data measurement | Fixed 17 more bugs (docs/ROADMAP.md, 14 to 30), each reproduced first; trust map and dark mode in the report; scripts/measure_real.py on 7,672 real PRs; property tests on random networks | Regenerate examples/ with Ollama; one real maintainer trying the Action | examples/ still come from the hackathon run; the Action has not run on GitHub yet
2026-12-25 | first run with the real model | The model flagged honest beginners whose PRs sound alike, so similar meaning is now only reported; a shared link or sentence is the evidence instead (docs/DESIGN.md section 4); Action re-checks edited PRs; examples regenerated with Ollama | Host the report; one real maintainer trying the Action | `embedding_threshold` no longer decides who is flagged
2026-12-26 | interactive demo page & repo-id pinning | demo/ builds one HTML file: a five-step story (spam lands in 30 inboxes, TrustNet pulls it out, where it fails), then the visitor attacks the real detector (Python in the browser through Pyodide), then three projects judge one contributor; publish workflow runs by hand only; added optional GitHub repository id pinning in trustnet.json to block rename impersonation | Switch on GitHub Pages and publish; one real maintainer trying the Action | The page swaps scikit-learn for ten lines of numpy to save 20 MB; tests/test_demo.py checks both give the same numbers

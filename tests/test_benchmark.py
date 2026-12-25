from trustnet import benchmark


def test_benchmark_beats_the_evasions_and_still_reports_its_failures():
    result = benchmark.run(seeds=(1,))
    rows = {row["scenario"]: row for row in result["rows"]}
    recall = {name: row["found"] / row["spam"] for name, row in rows.items() if row["spam"]}
    for name in ("burst: 38 near-identical PRs in 2 hours", "burst plus one copy from the day before",
                 "spread over 10 hours", "15 aged accounts mixed in", "different text every time, 10 projects per account"):
        assert recall[name] >= 0.8, name
    # Known limits, kept visible. If one of these starts passing, update the README table.
    assert recall["only old, bought accounts"] == 0
    assert rows["workshop: 25 beginners, same text, 25 projects"]["wrongly_flagged"] > 0
    assert recall["60 random visible words in every copy"] == recall["every PR reworded, all with the same link"] == 1
    for name in list(benchmark.HONEST_ROWS)[:-1]:
        assert rows[name]["wrongly_flagged"] == 0, name
    assert "| only 4 projects |" in benchmark.markdown_table(result)

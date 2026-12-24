from trustnet.vouchfile import parse_vouch_file

SAMPLE = """# comment
alice
github:Bob
-mallory  spam wave, see https://example.test/evidence.
-github:trudy
gitlab:carol
dependabot[bot]
not a valid ! line -
<script>
"""


def test_reads_vouches_denounces_reasons_and_platforms():
    vouches, denounces, problems = parse_vouch_file(SAMPLE)
    assert [v.handle for v in vouches] == ["alice", "bob", "dependabot[bot]", "not"]
    assert [(d.handle, bool(d.evidence_url)) for d in denounces] == [("mallory", True), ("trudy", False)]
    assert problems == ["line 9 is not a valid entry"]


def test_an_empty_file_is_an_empty_list():
    assert parse_vouch_file("") == ([], [], [])

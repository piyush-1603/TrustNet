"""Read Ghostty-style VOUCHED.td files (https://github.com/mitchellh/vouch).

One handle per line, `-` in front to denounce, an optional `platform:` prefix and an optional reason:

    # comment
    alice
    github:bob
    -github:mallory  spam wave, see https://example.test/evidence
"""

import re

from .models import Denounce, Vouch, handle_key

_LINE = re.compile(r"(?P<minus>-?)(?:(?P<platform>[A-Za-z]+):)?@?(?P<handle>[A-Za-z0-9][A-Za-z0-9_-]*(?:\[bot\])?)(?:\s+(?P<reason>.*))?")
_URL = re.compile(r"https?://[^\s)>\]]+")


def parse_vouch_file(text):
    """Return (vouches, denounces, problems). A line we cannot read is reported, never guessed at.

    The format has no dates, so records have none. A link in the reason becomes the evidence link.
    """
    vouches, denounces, problems = [], [], []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _LINE.fullmatch(line)
        if not match:
            problems.append(f"line {number} is not a valid entry")
            continue
        if (match["platform"] or "github").lower() != "github":
            continue  # somebody on another platform: a different person as far as GitHub handles go
        handle, link = handle_key(match["handle"]), _URL.search(match["reason"] or "")
        evidence = link.group() if link else None
        if match["minus"]:
            denounces.append(Denounce(handle=handle, reason_code="denounced", evidence_url=evidence))
        else:
            vouches.append(Vouch(handle=handle, date=None, evidence_url=evidence))
    return vouches, denounces, problems

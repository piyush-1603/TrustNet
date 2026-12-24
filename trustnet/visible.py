"""The text a person would actually see in a pull request.

Similarity is only useful if it compares what a reviewer reads. Without this step a spammer could paste the same
message everywhere and add different invisible text to each copy (an HTML comment, zero-width characters, letters
from another alphabet that look the same), and no two copies would match.
"""

import re
import unicodedata

MAX_INPUT = 70_000  # a little more than GitHub allows in a description

# Cyrillic and Greek letters that look like Latin ones. Applied to every text, so two texts in the same
# language stay exactly as similar as before.
_LOOKALIKES = str.maketrans(
    "\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420\u0421\u0422\u0423\u0425\u0406\u0405\u0408"
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0455\u0458\u0501\u051b\u051d\u04bb\u04cf"
    "\u0391\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7"
    "\u03b1\u03bf\u03bd\u03c1\u03b9",
    "ABEKMHOPCTYXISJ" "aeopcyxisjdqwhl" "ABEZHIKMNOPTYX" "aovpi")
# Only real definitions and tags, by the CommonMark rules: GitHub displays anything that merely resembles one.
_REFERENCE = re.compile(r""" {0,3}\[[^\]]+\]:\s*\S+(\s+("[^"]*"|'[^']*'|\([^()]*\)))?\s*""")
_TAG = re.compile(r"""</[A-Za-z][A-Za-z0-9-]*\s*>|"""
                  r"""<[A-Za-z][A-Za-z0-9-]*(\s+[A-Za-z_:][\w.:-]*(\s*=\s*("[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*\s*/?>""")
_URL = re.compile(r"https?://([^\s/?#)>\]]+)[^\s)>\]]*", re.IGNORECASE)


def plain(text):
    """One spelling per visible character: no invisible characters, no styled or look-alike letters."""
    text = unicodedata.normalize("NFKC", text[:MAX_INPUT])
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf" and not "\ufe00" <= ch <= "\ufe0f")
    return text.translate(_LOOKALIKES)


def _without_comments(text):
    """Remove HTML comments the way GitHub hides them.

    '<!-->' is a complete, empty comment. A comment that is never closed hides the rest only if it starts a line;
    in the middle of a line GitHub shows it, so it must stay or it would hide the spam from us instead.
    """
    parts, at = [], 0
    while (start := text.find("<!--", at)) >= 0:
        parts.append(text[at:start])
        if text.startswith(("<!-->", "<!--->"), start):
            at = text.index(">", start) + 1
            continue
        end = text.find("-->", start + 4)
        if end < 0:
            before = text[text.rfind("\n", 0, start) + 1:start]
            return "".join(parts) + ("" if not before.strip(" ") and len(before) <= 3 else text[start:])
        parts.append(" ")
        at = end + 3
    return "".join(parts) + text[at:]


def _without_references(text):
    """Remove "[name]: target" lines, which are never displayed unless they continue a paragraph."""
    kept, after_blank = [], True
    for line in text.split("\n"):
        if after_blank and _REFERENCE.fullmatch(line):
            continue
        kept.append(line)
        after_blank = not line.strip()
    return "\n".join(kept)


def visible(markdown):
    """A description as a reader sees it: no comments, tags or link definitions, and links cut to their site.

    Markup is removed before letters are normalised, so text that only looks like markup stays.
    """
    text = _without_references(_without_comments(markdown[:MAX_INPUT].replace("\r\n", "\n")))
    return _URL.sub(r"\1", plain(_TAG.sub(" ", text))).strip()

"""What a reader sees is what gets compared: hidden text neither hides spam nor hides itself."""
import time

import pytest

from trustnet.models import PR
from trustnet.campaigns import pr_text
from trustnet.visible import links, plain, sentences, visible

HIDDEN = [
    "<!-- x1 y2 z3 -->Buy now", "Buy now<!-- a\nb\nc -->", "Buy now\n<!-- never closed x1 y2", "<!-->Buy now",
    "Buy now\n\n[//]: # (x1 y2 z3)", "Buy now\n\n[a]: http://x.test 'x1'\n[b]: #", "Bu\u200by n\u2060ow", "\uff22uy now",
    "\u0412uy n\u043ew", '<img alt="x1 y2">Buy now', "<p align=center>Buy now</p>",
]
SHOWN = [
    "note <!-- SPAM", "\uff1c!-- SPAM --\uff1e", "<!--> SPAM -->", "<!---> SPAM -->", "[note]: this SPAM is displayed",
    "a paragraph\n[x]: # (SPAM)", "<free money, SPAM!>", "a < SPAM > b",
]


@pytest.mark.parametrize("text", HIDDEN)
def test_what_github_hides_is_removed(text):
    assert visible(text) == "Buy now"


@pytest.mark.parametrize("text", SHOWN)
def test_what_github_shows_is_kept(text):
    assert "SPAM" in visible(text)


def test_links_are_compared_by_site_not_by_tracking_code():
    assert visible("see https://spam.test/?ref=a1b2 now") == visible("see https://spam.test/u/zz#9 now") == "see spam.test now"


def test_other_alphabets_stay_distinct_texts():
    assert plain("Привет мир") != plain("Спасибо мир")


@pytest.mark.parametrize("text", ["<!--" * 20000, "<a " * 25000, '<a b="' * 12000, "[a]: " * 15000, "<a" + " a" * 35000,
                                  "https://" * 9000, "[" * 70000, "<a b=" + "'" * 69000, " " * 70000, "[a]:" + " " * 69000 + "x y"])
def test_hostile_markup_is_read_quickly(text):
    start = time.perf_counter()
    visible(text)
    assert time.perf_counter() - start < 1


def pr(title, body="", diff=""):
    return PR("1", "p", "a", "2026-10-31T10:00:00Z", title, body, diff)


def test_a_title_github_wrote_says_nothing_unless_there_is_more():
    for title in ("Update README.md", "Create main.yml", "Add files via upload", "Patch 1"):
        assert pr_text(pr(title)) == pr_text(pr(title, "<!-- template -->")) == ""
    assert pr_text(pr("Update README.md", "Adds my link")) and pr_text(pr("Update README.md", "", "+my link"))
    assert pr_text(pr("Update the README with my link"))


def test_links_are_named_by_site_and_on_code_hosts_by_repository():
    text = ("https://www.Spam.test/a?x=1 http://spam.test:8080/b https://github.com/Evil/Tool/releases "
            "<!-- https://hidden.test --> https://github.com/evil https://sp\u200bam2.test")
    assert links(text) == {"spam.test", "github.com/evil/tool", "spam2.test"}
    assert links("https://claude.com/claude-code http://localhost:3000/x https://github.com/user-attachments/assets/1") == set()


def test_only_whole_sentences_count_as_shared_text():
    text = "Short line.\nPlease look at our amazing new service for all users! Thanks\n<!-- one two three four five six seven eight nine -->"
    assert sentences(text) == {"please look at our amazing new service for all users"}


@pytest.mark.parametrize("text", ["https://" * 9000, "https://" + "a-" * 35000, "https://a" + "/b" * 34000, "a. " * 23000, "\n" * 70000,
                                  ("https://" + "a." * 20 + "\n") * 1400, "word " * 14000])
def test_hostile_text_cannot_slow_down_link_and_sentence_search(text):
    start = time.perf_counter()
    links(text), sentences(text)
    assert time.perf_counter() - start < 1

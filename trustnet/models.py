"""Plain data classes shared by every TrustNet module (the contract in docs/PLAN.md)."""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone


def parse_time(value):
    """Return an aware UTC datetime from a datetime or an ISO-8601 string.

    Timestamps are stored exactly as given (string or datetime) and parsed on use.
    A trailing 'Z' is accepted; a naive value is taken to be UTC.
    """
    if not isinstance(value, datetime):
        if not isinstance(value, str):
            raise ValueError(f"not a timestamp: {value!r}")
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"not an ISO-8601 timestamp: {value!r}") from exc
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    try:
        return value.astimezone(timezone.utc)
    except OverflowError as exc:  # year 1 or 9999 with a time zone
        raise ValueError(f"timestamp out of range: {value}") from exc


def handle_key(handle):
    """Comparison key for a handle: GitHub names ignore case, so 'BadGuy' and 'badguy' are one account."""
    return handle.strip().lstrip("@").casefold()


def is_link(value):
    """True for a web link. Evidence counts only if a person can open it."""
    return bool(value) and re.fullmatch(r"https?://[^\s/]+\S*", value.strip()) is not None


@dataclass
class Trust:
    """A project's trust in another project: weight 0..1, optional GitHub repository id."""
    project: str
    weight: float
    repo_id: int = None


@dataclass
class Vouch:
    handle: str
    date: str
    evidence_url: str = None


@dataclass
class Denounce:
    handle: str
    reason_code: str
    evidence_url: str = None
    date: str = None
    expires: str = None


@dataclass
class Project:
    id: str
    name: str
    trusts: list = field(default_factory=list)
    vouches: list = field(default_factory=list)
    denounces: list = field(default_factory=list)
    public_key: str = None  # Ed25519 key (hex) that verifies this project's advisories


@dataclass
class Account:
    handle: str
    created_at: str


@dataclass
class PR:
    id: str
    project: str
    author: str
    created_at: str
    title: str
    body: str
    diff_text: str


@dataclass
class Network:
    projects: dict = field(default_factory=dict)
    accounts: dict = field(default_factory=dict)
    prs: list = field(default_factory=list)


@dataclass
class Decision:
    """What one project (the viewer) should do with one author."""
    pr_id: str
    viewer: str
    author: str
    decision: str  # "ACCEPT" | "PROVISIONAL" | "HOLD"
    belief: float
    disbelief: float
    uncertainty: float
    reasons: list = field(default_factory=list)
    paths: list = field(default_factory=list)
    ignored: list = field(default_factory=list)
    in_campaign: bool = False
    next_steps: list = field(default_factory=list)  # what would move a PROVISIONAL author to ACCEPT


@dataclass
class Campaign:
    id: str
    pr_ids: list
    projects: list
    authors: list
    score: float
    flagged: bool
    evidence: list
    embedding_used: bool
    kind: str = "text"  # "text": near-identical PRs; "behavior": one new account across many projects

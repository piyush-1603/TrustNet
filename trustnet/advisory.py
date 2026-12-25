"""Campaign advisories: how projects exchange what they found, with no central server.

A project that detected a coordinated campaign writes an advisory file (accounts, PR ids, evidence) and
signs it with its own Ed25519 key. The matching public key sits in that project's public record, so
anyone can check who wrote the file and that nobody changed it. The engine then weighs it like a denounce
with evidence, by how much the importing project trusts the issuer (see trust.evaluate_author).
Only handles and evidence are published: no PR text, no personal data beyond the handle.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .loaders import parse_json
from .models import handle_key, parse_time

FORMAT = "trustnet-advisory/1"
CLOCK_SKEW = timedelta(hours=1)


def new_key():
    """Return a new (private key hex, public key hex) pair."""
    private = Ed25519PrivateKey.generate()
    return private.private_bytes_raw().hex(), private.public_key().public_bytes_raw().hex()


def write_private_key(path, private_hex):
    """Write the key readable by its owner only; refuse to overwrite, since a lost key cannot be recovered."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        handle.write(private_hex + "\n")


def _signed_bytes(advisory):
    """Everything except the signature, in one canonical form, so key order and spacing do not matter."""
    content = {key: value for key, value in advisory.items() if key != "signature"}
    return json.dumps(content, sort_keys=True, separators=(",", ":")).encode()


def sign(advisory, private_hex):
    """Return a copy of the advisory with its signature."""
    try:
        key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_hex.strip()))
    except ValueError as exc:
        raise ValueError("not a TrustNet private key (expected 64 hex characters)") from exc
    return {**advisory, "signature": key.sign(_signed_bytes(advisory)).hex()}


def problem(advisory, public_hex, now, max_age_days):
    """Why this advisory must not be used, or None if it is authentic and recent enough."""
    if not public_hex:
        return "issuer publishes no public key"
    if not advisory.get("signature"):
        return "not signed"
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(
            bytes.fromhex(advisory["signature"]), _signed_bytes(advisory))
    except (InvalidSignature, TypeError, ValueError, RecursionError):
        return "signature does not match the issuer's key"
    if now - parse_time(advisory["issued_at"]) > timedelta(days=max_age_days):
        return f"older than {max_age_days} days"
    return None


def build_advisory(issuer, campaigns, policy_hash, now=None):
    """Unsigned advisory dict for the flagged campaigns in `campaigns`, issued by project `issuer`."""
    now = now or datetime.now(timezone.utc)
    return {
        "format": FORMAT, "issuer": issuer, "issued_at": now.isoformat(), "policy_hash": policy_hash,
        "campaigns": [{"id": c.id, "kind": getattr(c, "kind", "text"), "authors": sorted(c.authors), "pr_ids": list(c.pr_ids),
                       "projects": list(c.projects), "score": round(c.score, 4),
                       "evidence": list(c.evidence), "embedding_used": c.embedding_used}
                      for c in campaigns if c.flagged],
    }


def lists(campaign, handle):
    """True if an advisory's campaign entry names this handle."""
    return handle_key(handle) in {handle_key(author) for author in campaign["authors"]}


def load_advisory(path):
    """Read an advisory file and check its shape; raise ValueError naming the file and field.

    The signature is checked later, by the engine, which knows the issuer's public key.
    """
    path = Path(path)
    try:
        data = parse_json(path.read_text())
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path.name}: cannot read advisory: {exc}") from exc
    return parse_advisory(data, path.name)


def parse_advisory(data, source):
    """Check an advisory's shape; `source` names the file in error messages."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"{source}: not a {FORMAT} file")
    if not isinstance(data.get("issuer"), str) or not data["issuer"].strip() or not data["issuer"].isprintable():
        raise ValueError(f"{source}: 'issuer' must be a non-empty string")
    campaigns = data.get("campaigns")
    if not isinstance(campaigns, list):
        raise ValueError(f"{source}: 'campaigns' must be a list")
    for i, campaign in enumerate(campaigns):
        if (not isinstance(campaign, dict) or not isinstance(campaign.get("id"), str) or not campaign["id"].isprintable()
                or not isinstance(campaign.get("authors"), list)
                or not all(isinstance(a, str) for a in campaign["authors"])):
            raise ValueError(f"{source}: campaigns[{i}] needs a string 'id' and a list of string 'authors'")
    try:
        issued = parse_time(data.get("issued_at"))
    except ValueError as exc:
        raise ValueError(f"{source}: 'issued_at': {exc}") from exc
    if issued > datetime.now(timezone.utc) + CLOCK_SKEW:  # otherwise a far-future date would never expire
        raise ValueError(f"{source}: 'issued_at' is in the future")
    return data

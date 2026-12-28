"""Read a network folder and the policy file, checking input at the trust boundary.

Layout (see docs/PLAN.md): <dir>/projects/<id>.json, <dir>/accounts.json, <dir>/prs.json.
labels.json (simulator ground truth) is never read here.
"""

import hashlib
import json
import math
from pathlib import Path

from .models import Account, Denounce, Network, PR, Project, Trust, Vouch, handle_key, parse_time

_HERE = Path(__file__).resolve().parent
POLICY_PATH = next((p for p in (_HERE / "policy.json", _HERE.parent / "policy.json") if p.exists()),  # installed, or a checkout
                   _HERE.parent / "policy.json")

# section -> key -> (min, max, integer?); min is exclusive for "decay" and "vouch_weight" via MIN_EXCLUSIVE.
_RULES = {
    "trust": {"decay": (0, 1, False), "max_hops": (1, 10, True), "min_trust": (0, 1, False),
              "vouch_weight": (0, 1, False), "top_k": (1, 100, True), "no_evidence_factor": (0, 1, False),
              "flagged_endorser_factor": (0, 1, False), "vouch_fresh_days": (1, 10**5, False),
              "stale_vouch_factor": (0, 1, False)},
    "decision": {"hold_threshold": (0, 1, False), "accept_threshold": (0, 1, False)},
    "campaigns": {"similarity_threshold": (0, 1, False), "embedding_threshold": (0, 1, False), "min_prs": (1, 10**6, True),
                  "min_projects": (1, 10**6, True), "fanout_min_projects": (1, 10**6, True), "window_hours": (0, 10**4, False),
                  "slow_window_hours": (0, 10**4, False), "slow_factor": (1, 100, False),
                  "min_young_share": (0, 1, False), "min_young_authors": (1, 10**6, True), "young_days": (0, 10**4, False),
                  "flag_threshold": (0, 1, False), "size_scale": (1, 10**6, False),
                  "projects_scale": (1, 10**6, False), "size_weight": (0, 1, False),
                  "projects_weight": (0, 1, False), "young_weight": (0, 1, False)},
    "advisory": {"max_age_days": (0, 10**4, False)},
}
_MIN_EXCLUSIVE = {"decay", "vouch_weight"}


def _number(value):
    # json.loads accepts NaN and Infinity, and every comparison with NaN is false: reject them here.
    # A whole number can be too big for isfinite, but then every range check rejects it.
    return not isinstance(value, bool) and (isinstance(value, int) or isinstance(value, float) and math.isfinite(value))


def parse_json(text):
    """json.loads for files other people wrote: anything unreadable is a ValueError."""
    try:
        return json.loads(text)
    except RecursionError:
        raise ValueError("nested too deeply") from None


def load_policy(path=None):
    """Return (policy dict, 12-hex hash of its canonical JSON). The hash goes in every output."""
    path = Path(path) if path else POLICY_PATH
    try:
        policy = parse_json(path.read_text())
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: cannot read policy: {exc}") from exc
    if not isinstance(policy, dict):
        raise ValueError(f"{path}: must be an object")
    for section, keys in _RULES.items():
        block = policy.get(section)
        if not isinstance(block, dict):
            raise ValueError(f"{path}: missing section '{section}'")
        for key, (low, high, integer) in keys.items():
            value = block.get(key)
            if not _number(value) or (integer and int(value) != value):
                raise ValueError(f"{path}: {section}.{key} must be a {'whole ' if integer else ''}number")
            below = value <= low if key in _MIN_EXCLUSIVE else value < low
            if below or value > high:
                raise ValueError(f"{path}: {section}.{key}={value} is out of range")
    canonical = json.dumps(policy, sort_keys=True, separators=(",", ":"))
    return policy, hashlib.sha256(canonical.encode()).hexdigest()[:12]


def _read(path):
    try:
        return parse_json(path.read_text())
    except (OSError, ValueError) as exc:  # ValueError: bad JSON or not UTF-8
        raise ValueError(f"{path.name}: cannot read: {exc}") from exc


def _rows(data, where):
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise ValueError(f"{where}: must be a list of objects")
    return data


def _text(row, key, where):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: '{key}' must be a non-empty string")
    if not value.isprintable():  # e.g. terminal escape codes that could fake a decision on screen
        raise ValueError(f"{where}: '{key}' contains control characters")
    return value


def _handle(row, key, where):
    return handle_key(_text(row, key, where))


def _body(row, key, where):
    """PR text: any string, with null or a missing key read as empty."""
    value = row.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{where}: '{key}' must be a string or null")
    return value or ""


def _optional(row, key, where):
    value = row.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{where}: '{key}' must be a string or null")
    return value or None


def _time(row, key, where, required=False):
    value = row.get(key)
    if value is None:
        if required:
            raise ValueError(f"{where}: '{key}' is required")
        return None
    try:
        parse_time(value)
    except ValueError as exc:
        raise ValueError(f"{where}: '{key}': {exc}") from exc
    return value


def _project(path):
    project = parse_project(_read(path), path.name)
    if project.id != path.stem:
        raise ValueError(f"{path.name}: id '{project.id}' must match the file name")
    return project


def parse_project(data, source):
    """Project from its JSON object; `source` names the file in error messages."""
    if not isinstance(data, dict):
        raise ValueError(f"{source}: must be an object")
    pid = _text(data, "id", source)
    trusts, vouches, denounces = [], [], []
    for i, row in enumerate(_rows(data.get("trusts", []), f"{source}: trusts")):
        where = f"{source}: trusts[{i}]"
        weight = row.get("weight")
        if not _number(weight) or not 0 <= weight <= 1:
            raise ValueError(f"{where}: 'weight' must be a number from 0 to 1")
        rid = row.get("id")
        if rid is not None and (isinstance(rid, bool) or not isinstance(rid, int) or rid <= 0):
            raise ValueError(f"{where}: 'id' must be a positive integer")
        trusts.append(Trust(project=_text(row, "project", where), weight=weight, repo_id=rid))
    for i, row in enumerate(_rows(data.get("vouches", []), f"{source}: vouches")):
        where = f"{source}: vouches[{i}]"
        vouches.append(Vouch(handle=_handle(row, "handle", where), date=_time(row, "date", where),
                             evidence_url=_optional(row, "evidence_url", where)))
    for i, row in enumerate(_rows(data.get("denounces", []), f"{source}: denounces")):
        where = f"{source}: denounces[{i}]"
        denounces.append(Denounce(handle=_handle(row, "handle", where), reason_code=_text(row, "reason_code", where),
                                  evidence_url=_optional(row, "evidence_url", where),
                                  date=_time(row, "date", where), expires=_time(row, "expires", where)))
    name = _text(data, "name", source) if data.get("name") else pid
    return Project(id=pid, name=name, trusts=trusts, vouches=vouches, denounces=denounces,
                   public_key=_optional(data, "public_key", source))


def load_network(path):
    """Load and validate a network folder; raise ValueError naming the file and field on bad input."""
    root = Path(path)
    files = sorted((root / "projects").glob("*.json"))
    if not files:
        raise ValueError(f"{root}: no projects/*.json files found")
    projects = {p.id: p for p in map(_project, files)}
    accounts = {}
    for i, row in enumerate(_rows(_read(root / "accounts.json"), "accounts.json")):
        where = f"accounts.json[{i}]"
        handle = _handle(row, "handle", where)
        if handle in accounts:
            raise ValueError(f"{where}: duplicate handle '{handle}'")
        accounts[handle] = Account(handle=handle, created_at=_time(row, "created_at", where, required=True))
    prs, seen = [], set()
    for i, row in enumerate(_rows(_read(root / "prs.json"), "prs.json")):
        where = f"prs.json[{i}]"
        pr_id = _text(row, "id", where)
        if pr_id in seen:
            raise ValueError(f"{where}: duplicate PR id '{pr_id}'")
        seen.add(pr_id)
        prs.append(PR(id=pr_id, project=_text(row, "project", where), author=_handle(row, "author", where),
                      created_at=_time(row, "created_at", where, required=True),
                      title=_body(row, "title", where), body=_body(row, "body", where),
                      diff_text=_body(row, "diff_text", where)))
    return Network(projects=projects, accounts=accounts, prs=prs)

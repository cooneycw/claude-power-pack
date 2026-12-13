"""Check that a ruling record's cited comment is a current owner ruling (#1889 B2b-2b, item 1).

:func:`probe_authority.validate` proves only that a record matches the run.
This module asks GitHub about the comment the record cites:

- it is a comment on issue #1889 in this repository;
- its author is the repository owner account (author association OWNER);
- its body carries exactly one ruling line that restates the record's run,
  reviewed head, lane, operations and end of validity;
- no later comment by that account on #1889 rules again on, or revokes, the
  same run.

The ruling line, one line in the owner's comment::

    AGY-PROBE-RULING: run=<run> head=<40-hex> lane=<lane> operations=<op,op> valid_until=<ISO 8601>

and a revocation, which supersedes any earlier ruling for that run::

    AGY-PROBE-REVOKE: run=<run>

LIMIT, stated in every verdict: this proves the owner's ACCOUNT posted the
comment, not that the owner typed it. Anything holding that account's token
(including an agent session's ``gh``) could post one, so agents never post
ruling comments; that is a procedure, not something this check can see.

GitHub unreachable, an unreadable answer or an unexpected shape is UNKNOWN,
never verified. Reasons are fixed text; nothing from a comment is echoed.
Stdlib only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping
from typing import Any

from .probe_authority import ISSUE, Binding, Decision, Verdict

REPOSITORY = "cooneycw/claude-power-pack"
OWNER = REPOSITORY.split("/", 1)[0]
RULING_PREFIX = "AGY-PROBE-RULING:"
REVOKE_PREFIX = "AGY-PROBE-REVOKE:"
VERIFIED = "record validated; cited comment verified as posted by the owner account"

ISSUE_API_URL = f"https://api.github.com/repos/{REPOSITORY}/issues/{ISSUE}"
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_COMMENT_ID = re.compile(r"#issuecomment-(\d{1,20})\Z")
_FIELD = re.compile(r"(\w+)=(\S+)")

# fetch(endpoint, paginate) -> parsed JSON; raises FetchError when GitHub
# cannot be asked or answers with something that is not JSON.
Fetch = Callable[[str, bool], Any]


class FetchError(Exception):
    pass


def gh_fetch(endpoint: str, paginate: bool) -> Any:
    gh = shutil.which("gh")
    if gh is None:
        raise FetchError("gh not installed")
    # Pinned to github.com: an inherited GH_HOST (an Enterprise server) must
    # never answer for a github.com ruling reference.
    argv = [gh, "api", "--hostname", "github.com", endpoint]
    if paginate:
        argv += ["--paginate", "--slurp"]
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GH_DEBUG") and key not in ("GH_HOST", "GH_ENTERPRISE_TOKEN")}
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=60,
                                check=False, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as error:
        # UnicodeDecodeError: gh printed bytes that are not UTF-8 (pass-3 F3).
        raise FetchError(type(error).__name__) from None
    if result.returncode != 0:
        raise FetchError(f"gh api exited {result.returncode}")
    try:
        data = json.loads(result.stdout)
    except (json.JSONDecodeError, RecursionError, ValueError):
        raise FetchError("gh api answer is not JSON") from None
    if paginate:
        if not isinstance(data, list) or not all(isinstance(page, list) for page in data):
            raise FetchError("paginated answer is not a list of pages")
        data = [item for page in data for item in page]
    return data


def _lines(body: Any, prefix: str) -> list[dict[str, str]]:
    if not isinstance(body, str):
        return []
    found = []
    for line in body.splitlines():
        line = line.strip().strip("`").strip()
        if line.startswith(prefix):
            found.append(dict(_FIELD.findall(line[len(prefix):])))
    return found


def _unknown(reason: str) -> Decision:
    return Decision(Verdict.UNKNOWN, reason)


def _refuse(reason: str) -> Decision:
    return Decision(Verdict.REFUSED, reason)


def _examinable(comment: Mapping[str, Any]) -> bool:
    """Every field supersession depends on is present and well-formed."""
    user = comment.get("user")
    created = comment.get("created_at")
    comment_id = comment.get("id")
    return (isinstance(comment.get("body"), str) and isinstance(user, dict)
            and isinstance(user.get("login"), str) and isinstance(comment.get("author_association"), str)
            and isinstance(created, str) and _TIMESTAMP.fullmatch(created) is not None
            and isinstance(comment_id, int) and not isinstance(comment_id, bool))


def _is_owner(comment: Mapping[str, Any]) -> bool:
    user = comment.get("user")
    return (isinstance(user, dict) and user.get("login") == OWNER
            and comment.get("author_association") == "OWNER")


def verify(record: Mapping[str, Any], binding: Binding, fetch: Fetch = gh_fetch) -> Decision:
    """Verify the comment a VALIDATED record cites. Call only after validate()."""
    reference = record.get("reference")
    match = _COMMENT_ID.search(reference) if isinstance(reference, str) else None
    if match is None:
        return _refuse("reference names no comment id")
    comment_id = match.group(1)
    try:
        comment = fetch(f"repos/{REPOSITORY}/issues/comments/{comment_id}", False)
    except FetchError:
        return _unknown("cited comment could not be read from GitHub")
    if not isinstance(comment, dict):
        return _unknown("cited comment answer has an unexpected shape")
    if comment.get("issue_url") != ISSUE_API_URL:
        return _refuse("cited comment is not on issue #1889")
    if not _examinable(comment):
        return _unknown("cited comment has unexaminable author, body or creation time")
    if not _is_owner(comment):
        return _refuse("cited comment was not posted by the owner account")
    rulings = _lines(comment.get("body"), RULING_PREFIX)
    if len(rulings) != 1:
        return _refuse("cited comment does not carry exactly one ruling line")
    ruling = rulings[0]
    expected = {
        "run": record.get("run"),
        "head": record.get("reviewed_head"),
        "lane": record.get("lane"),
        "valid_until": record.get("valid_until"),
    }
    for key, value in expected.items():
        if ruling.get(key) != value:
            return _refuse(f"cited comment's ruling line does not match the record's {key}")
    operations = record.get("operations")
    if not isinstance(operations, list) or set(ruling.get("operations", "").split(",")) != set(operations):
        return _refuse("cited comment's ruling line does not match the record's operations")
    created = comment.get("created_at")
    if not isinstance(created, str):
        return _unknown("cited comment has no creation time")
    try:
        later = fetch(f"repos/{REPOSITORY}/issues/{ISSUE}/comments?per_page=100", True)
    except FetchError:
        return _unknown("issue comments could not be read to check supersession")
    if not isinstance(later, list):
        return _unknown("issue comments answer has an unexpected shape")
    cited_key = (created, int(comment_id))
    cited_seen = False
    for other in later:
        if not isinstance(other, dict):
            return _unknown("issue comments answer has an unexpected shape")
        if not _examinable(other):
            # A comment we cannot read fully could be a later revocation.
            return _unknown("an issue comment has an unexaminable id, author, body or creation time")
        other_id, other_created = other["id"], other["created_at"]
        if other_id == int(comment_id):
            if other.get("body") != comment.get("body") or other_created != created:
                return _refuse("cited comment changed between the two reads")
            cited_seen = True
            continue
        # GitHub timestamps are fixed-width UTC (YYYY-MM-DDTHH:MM:SSZ): text order is
        # time order; ids break a same-second tie (they increase with creation).
        if (other_created, other_id) < cited_key or not _is_owner(other):
            continue
        named = _lines(other.get("body"), RULING_PREFIX) + _lines(other.get("body"), REVOKE_PREFIX)
        if any(entry.get("run") == binding.run for entry in named):
            return _refuse("a later owner comment supersedes or revokes this run's ruling")
    if not cited_seen:
        # The listing is not the population the check needs: deleted, or incomplete.
        return _unknown("issue comment listing does not contain the cited comment")
    return Decision(Verdict.AUTHORIZED, VERIFIED, reference)

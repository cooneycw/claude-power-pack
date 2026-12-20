#!/usr/bin/env python3
"""Read-only, informational review yield and fix provenance report (#1865).

No result gates monthly creation. Fixture mode performs no GitHub calls.
Canonical answer spellings are loaded from the closing-report contract.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import runpy
import subprocess
import tarfile
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
REPOS = ("cooneycw/kyle", "cooneycw/skillc", "cooneycw/claude-power-pack")


class ReadError(Exception):
    """A source is unavailable or incomplete, never an empty observation."""


def is_fix_title(title):
    """Match case-sensitive conventional fix prefixes, with an optional scope."""
    return re.match(r"^fix(?:\([^)]+\))?!?:", title) is not None


def gh_api(args):
    try:
        done = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=120, check=False)
        if done.returncode:
            raise ReadError(f"GitHub API exited {done.returncode}: {args[0]}")
        return json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ReadError(f"GitHub API unreadable: {args[0]}") from exc


def pages(api, endpoint):
    rows = []
    for page in range(1, 1001):
        value = api([f"{endpoint}{'&' if '?' in endpoint else '?'}per_page=100&page={page}"])
        if not isinstance(value, list):
            raise ReadError(f"non-list page: {endpoint}")
        rows.extend(value)
        if len(value) < 100:
            return rows
    raise ReadError(f"pagination bound reached: {endpoint}")


def gh_archive(repo, commit):
    """Fetch one immutable archive, never one request per receipt."""
    try:
        done = subprocess.run(["gh", "api", f"repos/{repo}/tarball/{commit}"],
                              capture_output=True, timeout=120, check=False)
        if done.returncode:
            raise ReadError(f"pinned archive unavailable: {commit}")
        return done.stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReadError(f"pinned archive unreadable: {commit}") from exc


def archive_receipts(content, entries):
    """Read regular receipt members in memory; never extract archive paths."""
    try:
        with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
            members = {}
            prefix = None
            for member in archive:
                path = PurePosixPath(member.name)
                if path.is_absolute() or ".." in path.parts or not path.parts:
                    raise ReadError("unsafe pinned archive member name")
                if prefix is None:
                    prefix = path.parts[0]
                if path.parts[0] != prefix:
                    raise ReadError("pinned archive has multiple roots")
                relative = "/".join(path.parts[1:])
                if relative in members:
                    raise ReadError("duplicate pinned archive member")
                members[relative] = member
            blobs = []
            for entry in entries:
                member = members.get(entry["path"])
                if member is None or not member.isfile():
                    raise ReadError(f"pinned receipt missing or not regular: {entry['path']}")
                stream = archive.extractfile(member)
                if stream is None:
                    raise ReadError(f"pinned receipt unreadable: {entry['path']}")
                blob = stream.read()
                oid = hashlib.sha1(b"blob " + str(len(blob)).encode() + b"\0" + blob,
                                   usedforsecurity=False).hexdigest()
                if oid != entry["sha"]:
                    raise ReadError(f"pinned receipt blob mismatch: {entry['path']}")
                blobs.append(blob)
            return blobs
    except (OSError, EOFError, tarfile.TarError, ValueError, TypeError) as exc:
        raise ReadError("pinned archive unreadable") from exc


def closed_issues(api, repo, number):
    owner, name = repo.split("/")
    cursor = None
    result = []
    for _ in range(1000):
        query = '''query($owner:String!,$name:String!,$number:Int!,$cursor:String){
 repository(owner:$owner,name:$name){pullRequest(number:$number){
 closingIssuesReferences(first:100,after:$cursor){nodes{number repository{nameWithOwner}}
 pageInfo{hasNextPage endCursor}}}}}'''
        args = ["graphql", "-f", f"query={query}", "-f", f"owner={owner}", "-f", f"name={name}",
                "-F", f"number={number}"]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        value = api(args)
        try:
            if value.get("errors"):
                raise ReadError("GraphQL returned errors")
            connection = value["data"]["repository"]["pullRequest"]["closingIssuesReferences"]
            result.extend(connection["nodes"])
            info = connection["pageInfo"]
            if not info["hasNextPage"]:
                return result
            if not info["endCursor"] or info["endCursor"] == cursor:
                raise ReadError("closing issue cursor did not advance")
            cursor = info["endCursor"]
        except (KeyError, TypeError, AttributeError) as exc:
            raise ReadError("closing issues unreadable") from exc
    raise ReadError("closing issue pagination bound reached")


def collect_repo(api, repo, since, until, *, archive_reader=None):
    result = {"prs": None, "receipts": None, "errors": []}
    try:
        query = quote(f"repo:{repo} is:pr is:merged merged:{since}..{until}", safe="")
        candidates = []
        for page in range(1, 11):
            listing = api([f"search/issues?q={query}&per_page=100&page={page}"])
            if (not isinstance(listing, dict) or listing.get("incomplete_results") is not False
                    or not isinstance(listing.get("total_count"), int) or listing["total_count"] > 1000
                    or not isinstance(listing.get("items"), list)):
                raise ReadError("merged PR search incomplete or beyond 1000-result bound; narrow period")
            candidates.extend(listing["items"])
            if len(candidates) >= listing["total_count"]:
                break
            if not listing["items"]:
                raise ReadError("merged PR search ended before total_count")
        result["prs"] = []
        for candidate in candidates:
            if (not isinstance(candidate, dict) or not isinstance(candidate.get("title"), str)
                    or type(candidate.get("number")) is not int):
                result["prs"].append(None)  # Retain the unclassifiable candidate in the denominator.
                result["errors"].append("merged PR candidate unreadable; fix classification incomplete")
                continue
            if not is_fix_title(candidate["title"]):
                continue
            pr = {"number": candidate["number"], "title": candidate["title"], "issues": None}
            result["prs"].append(pr)
            try:
                details = api([f"repos/{repo}/pulls/{pr['number']}"])
                pr["merged_at"] = details["merged_at"]
                refs = closed_issues(api, repo, pr["number"])
                pr["issues"] = []
                for ref in refs:
                    target = ref["repository"]["nameWithOwner"]
                    number = ref["number"]
                    issue = {"repo": target, "number": number, "body": None, "comments": None}
                    pr["issues"].append(issue)
                    body = api([f"repos/{target}/issues/{number}"])
                    comments = pages(api, f"repos/{target}/issues/{number}/comments")
                    issue.update(body=body["body"] or "", comments=[row["body"] for row in comments])
            except (ReadError, KeyError, TypeError) as exc:
                result["errors"].append(f"PR #{pr['number']}: {exc}")
    except (ReadError, KeyError, TypeError) as exc:
        result["errors"].append(f"PR listing: {exc}")
    try:
        # Pin the entire observation to one committed main tree, not moving contents URLs.
        commit = api([f"repos/{repo}/commits/main"])
        tree = api([f"repos/{repo}/git/trees/{commit['sha']}?recursive=1"])
        if tree.get("truncated") is not False or not isinstance(tree.get("tree"), list):
            raise ReadError("main tree incomplete")
        entries = [row for row in tree["tree"] if row["path"].startswith("docs/measurements/counter-model/")
                   and row["path"].endswith(".json") and row["type"] == "blob"]
        if not entries:
            raise ReadError("no committed counter-model receipt files")
        blobs = archive_receipts((archive_reader or gh_archive)(repo, commit['sha']), entries)
        result["receipts"] = []
        for entry, blob in zip(entries, blobs):
            try:
                receipt = json.loads(blob.decode("utf-8"))
                result["receipts"].append(receipt)
            except (ReadError, ValueError, KeyError, UnicodeError) as exc:
                result["receipts"].append(None)
                result["errors"].append(f"receipt {entry['path']}: {exc}")
        result["receipt_head"] = commit["sha"]
    except (ReadError, KeyError, TypeError) as exc:
        result["receipt_source_failed"] = True
        result["errors"].append(f"Receipt listing: {exc}")
    return result


def answer_lists(contract):
    lists = []
    for marker in ("defect-origin-answers", "defect-missed-answers"):
        match = re.search(rf"<!-- {marker} -->(.*?)<!-- /{marker} -->", contract, re.S)
        answers = re.findall(r"^- `([^`]+)`", match[1], re.M) if match else []
        if not answers:
            raise ReadError(f"canonical answer lists missing/unreadable: {marker}")
        lists.append(answers)
    return lists


def classify(value, answers):
    for answer in answers:
        pattern = re.escape(answer).replace(re.escape("<number>"), r"[1-9][0-9]*")
        pattern = pattern.replace(re.escape("<what was tried>"), r"\S.*")
        if re.fullmatch(pattern, value):
            return answer
    return None


def day(timestamp):
    if not isinstance(timestamp, str):
        raise ValueError("missing timestamp")
    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return parsed.astimezone(timezone.utc).date().isoformat()


def provenance(issue, lists):
    if (not isinstance(issue, dict) or not isinstance(issue.get("body"), str)
            or not isinstance(issue.get("comments"), list)
            or not all(isinstance(comment, str) for comment in issue["comments"])):
        raise ReadError("issue body/comments unreadable")
    text = "\n".join([issue["body"], *issue["comments"]]).replace("\r\n", "\n").replace("\r", "\n")
    values = []
    missing, invalid = [], []
    for label, answers in zip(("Origin", "Missed because"), lists):
        found = set(re.findall(rf"^{label}:[ \t]*([^\n]*)", text, re.M))
        if not found or found == {""}:
            missing.append(label)
            values.append(None)
        elif len(found) != 1 or (category := classify(next(iter(found)), answers)) is None:
            invalid.append(label)
            values.append(None)
        else:
            values.append(category)
    state = f"MISSING {', '.join(missing)}" if missing else "recorded"
    if invalid:
        state = f"INVALID {', '.join(invalid)}" + (f"; {state}" if missing else "")
    return state, values


def _load_run_id_validator():
    try:
        fn = runpy.run_path(str(Path(__file__).with_name("counter-model-receipt.py")))["is_valid_run_id"]
        if callable(fn):
            return fn
    except (OSError, ImportError, KeyError):
        pass
    pattern = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{7,127}")
    return lambda value: isinstance(value, str) and not isinstance(value, bool) and bool(pattern.fullmatch(value))


def select_runs(receipts):
    """Identify cumulative updates per branch by run_id (or legacy runtime session evidence)."""
    valid_run_id = _load_run_id_validator()
    by_issue = defaultdict(list)
    for receipt in receipts:
        by_issue[str(receipt["issue"])].append(receipt)
    selected, omitted, ambiguous = [], 0, []
    for issue, rows in by_issue.items():
        if len(rows) == 1:
            row = rows[0]
            if "run_id" in row and not valid_run_id(row.get("run_id")):
                branch = row.get("branch") if isinstance(row.get("branch"), str) and row.get("branch") else None
                if branch:
                    ambiguous.append(
                        f"UNKNOWN: ambiguous run identity (invalid run_id) for issue #{issue}, "
                        f"branch {branch} (1 receipt(s))"
                    )
                else:
                    ambiguous.append(
                        f"UNKNOWN: ambiguous run identity (invalid run_id) for issue #{issue} (1 receipt(s))"
                    )
                continue
            selected.extend(rows)
            continue
        if any(not isinstance(row.get("branch"), str) or not row["branch"] for row in rows):
            ambiguous.append(f"UNKNOWN: ambiguous run identity for issue #{issue} ({len(rows)} receipts)")
            continue
        branches = defaultdict(list)
        for row in rows:
            branches[row["branch"]].append(row)
        for branch, snapshots in branches.items():
            if any("run_id" in row and not valid_run_id(row.get("run_id")) for row in snapshots):
                ambiguous.append(
                    f"UNKNOWN: ambiguous run identity (invalid run_id) for issue #{issue}, "
                    f"branch {branch} ({len(snapshots)} receipt(s))"
                )
                continue
            if len(snapshots) == 1:
                selected.extend(snapshots)
                continue
            runs = defaultdict(list)
            for row in snapshots:
                if "run_id" in row:
                    runs[("run_id", row["run_id"])].append(row)
                    continue
                evidence = row.get("implementer_evidence", {})
                identity = None
                if isinstance(evidence, dict) and isinstance(evidence.get("runtime"), str):
                    identity = evidence.get("session_id") or evidence.get("thread_id")
                if not isinstance(identity, str) or not identity.strip():
                    break
                runs[(evidence.get("runtime"), identity)].append(row)
            else:
                for updates in runs.values():
                    selected.append(max(updates, key=lambda row: (
                        datetime.fromisoformat(row["recorded_at"].replace("Z", "+00:00")),
                        row["passes"] if isinstance(row.get("passes"), int)
                        and not isinstance(row.get("passes"), bool) else 0,
                    )))
                    omitted += len(updates) - 1
                continue
            ambiguous.append(f"UNKNOWN: ambiguous run identity for issue #{issue}, branch {branch} "
                             f"({len(snapshots)} receipts)")
    return selected, omitted, ambiguous


def selected_kind_rows(receipts):
    """Read the canonical optional field without interpreting it as cumulative."""
    try:
        reader = runpy.run_path(str(Path(__file__).with_name("counter-model-receipt.py")))[
            "selected_report_kind_counts"]
    except (OSError, ImportError, KeyError):
        reader = None
    measured, carried, rows = 0, 0, []
    for receipt in receipts:
        carried += "counts_by_kind" in receipt
        kinds = reader(receipt) if reader is not None else None
        label = (f"- Receipt {receipt['recorded_at']} issue #{receipt['issue']} "
                 f"({receipt.get('branch', 'unknown branch')})")
        if kinds is None:
            rows.append(f"{label}: selected-report kinds: UNKNOWN")
        else:
            measured += 1
            values = "; ".join(f"{kind}: {count}" for kind, count in kinds.items())
            record = receipt["counts_by_kind"]["report_record"]
            rows.append(f"{label}, report_record {record}: selected-report kinds: {values}")
    return [f"Selected-report kinds coverage: {measured}/{len(receipts)} measured; "
            f"{carried}/{len(receipts)} carry counts_by_kind",
            *rows, "Cumulative kinds: UNKNOWN (selected reports do not measure all passes)"]


def render(data, since, until, contract):
    lines = [f"# Review yield and fix provenance: {since}..{until}", "",
             "Observation only; missing provenance is not proof of an escaped defect.",
             "Independent runs are summed; cumulative updates require matching branch "
             "and run ID (or legacy implementer session evidence).", ""]
    try:
        lists = answer_lists(contract)
    except ReadError as exc:
        return "\n".join([*lines, f"UNKNOWN: canonical answer lists - {exc}", ""])
    if not isinstance(data, dict) or not isinstance(data.get("repos"), dict) or not data["repos"]:
        return "\n".join([*lines, "UNKNOWN: no readable repositories", ""])
    for name, repo in data["repos"].items():
        lines += [f"## {name}", ""]
        if not isinstance(repo, dict):
            lines += ["UNKNOWN: repository unreadable", ""]
            continue
        errors = list(repo.get("errors", [])) if isinstance(repo.get("errors", []), list) else ["errors unreadable"]
        prs = repo.get("prs")
        readable, total = 0, len(prs) if isinstance(prs, list) else "unknown"
        tallies = [Counter(), Counter()]
        missing_count = earlier = 0
        if isinstance(prs, list):
            for pr in prs:
                try:
                    if not isinstance(pr, dict):
                        raise ReadError("PR record malformed")
                    if "merged_at" in pr and not since <= day(pr["merged_at"]) <= until:
                        continue
                    if not isinstance(pr.get("title"), str):
                        raise ReadError("PR title unreadable")
                    if not is_fix_title(pr["title"]):
                        continue
                    number = pr["number"]
                    if "merged_at" not in pr:
                        raise ReadError(f"PR #{number} merge date unreadable")
                    issues = pr.get("issues")
                    if not isinstance(issues, list):
                        raise ReadError(f"PR #{number} closing issues unreadable")
                    observations = [(issue, *provenance(issue, lists)) for issue in issues]
                    readable += 1
                    if not issues:
                        missing_count += 1
                        lines.append(f"- #{number}: MISSING linked closing issue - {pr['title']}")
                    for issue, state, values in observations:
                        lines.append(f"- #{number}: {state} ({issue['repo']}#{issue['number']}) - {pr['title']}")
                        if state != "recorded":
                            missing_count += 1
                        for tally, value in zip(tallies, values):
                            if value:
                                tally[value] += 1
                        if values[0] == lists[0][0] and values[1] and values[1] != lists[1][-1]:
                            earlier += 1
                except (ReadError, ValueError, KeyError, TypeError) as exc:
                    errors.append(str(exc))
        else:
            errors.append("merged PR listing unreadable")
        lines += [f"PRs readable: {readable}/{total} (listed candidates; period fix PRs only in numerator)",
                  f"Missing/invalid provenance records observed: {missing_count}",
                  f"Earlier-work origins: {earlier} observed; total escapes UNKNOWN when provenance is incomplete."]
        if prs == []:
            lines.append("No merged fix(...) PRs in period.")
        for label, tally in zip(("Origin", "Missed because"), tallies):
            lines.append(f"{label} tallies: " + ("; ".join(f"{key}: {count}" for key, count in sorted(tally.items()))
                                               or "none observed"))
        receipts = repo.get("receipts")
        good, skipped, in_period = 0, 0, []
        if isinstance(receipts, list):
            for receipt in receipts:
                try:
                    if not isinstance(receipt, dict):
                        raise ValueError("receipt not an object")
                    recorded = day(receipt.get("recorded_at"))
                    if receipt.get("status") not in ("ran", "skipped"):
                        raise ValueError("receipt status invalid")
                    if receipt["status"] == "ran":
                        counts = receipt.get("counts")
                        if (not isinstance(counts, dict) or not all(type(counts.get(k)) is int and counts[k] >= 0
                                                                  for k in ("accepted", "rejected", "deferred"))
                                or type(receipt.get("passes")) is not int or receipt["passes"] < 1
                                or not str(receipt.get("issue", "")).isdigit()):
                            raise ValueError("receipt counts/passes/issue invalid")
                    good += 1
                    if not since <= recorded <= until:
                        continue
                    if receipt["status"] == "skipped":
                        skipped += 1
                        continue
                    in_period.append(receipt)
                except (ValueError, TypeError) as exc:
                    errors.append(f"receipt unreadable: {exc}")
            selected, older, ambiguous = select_runs(in_period)
            errors.extend(ambiguous)
            sums, pass_counts = Counter(), Counter()
            for receipt in selected:
                sums.update(receipt["counts"])
                pass_counts[str(receipt["issue"])] += receipt["passes"]
            lines.extend(selected_kind_rows(selected))
            for issue, passes in sorted(pass_counts.items()):
                lines.append(f"- Issue #{issue}: {passes} passes")
            yield_line = "; ".join(f"{key}: {sums[key]}" for key in ("accepted", "rejected", "deferred"))
            lines += [f"Review yield: {yield_line}",
                      f"Receipts readable: {good}/{len(receipts)}; {skipped} skipped; "
                      f"{older} older snapshot(s) omitted"]
        else:
            lines += ["Review yield: UNKNOWN", "Receipts readable: 0/unknown"]
            errors.append("receipt source unavailable or not adopted")
        if repo.get("receipt_head"):
            lines.append(f"Receipt main snapshot: {repo['receipt_head']}")
        if errors:
            lines += ["UNKNOWN: partial observation; totals above are readable records only.",
                      *[f"- Could not read: {error}" for error in errors]]
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", required=True, type=date.fromisoformat)
    parser.add_argument("--until", required=True, type=date.fromisoformat)
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--repo", action="append", help="owner/name; repeatable (default: kyle, skillc, CPP)")
    args = parser.parse_args(argv)
    if args.since > args.until:
        parser.error("--since must not follow --until")
    since, until = args.since.isoformat(), args.until.isoformat()
    try:
        contract = (ROOT / "docs/agents/closing-report-contract.md").read_text(encoding="utf-8")
        if args.fixture:
            data = json.loads(args.fixture.read_text(encoding="utf-8"))
        else:
            data = {"repos": {repo: collect_repo(gh_api, repo, since, until) for repo in (args.repo or REPOS)}}
        print(render(data, since, until, contract))
        if any(repo.get("receipt_source_failed") for repo in data.get("repos", {}).values()
               if isinstance(repo, dict)):
            return 1
    except (OSError, ValueError) as exc:
        print(f"UNKNOWN: report input unreadable ({type(exc).__name__})")
    return 0  # Other partial observations remain informational.


if __name__ == "__main__":
    raise SystemExit(main())

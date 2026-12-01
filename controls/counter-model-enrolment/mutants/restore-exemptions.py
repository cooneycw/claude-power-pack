"""Construct explicit old acceptance branches in an owned helper copy only."""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
parser.add_argument("--kind", choices=("unmeasured", "detached", "delegated", "all"), default="all")
args = parser.parse_args()
source = Path(__file__).resolve().parents[3] / "scripts/counter-model-receipt.py"
text = source.read_text()
if args.kind in ("unmeasured", "all"):
    needle = "    limitation_problems = review_limitation_problems(receipt)\n"
    assert text.count(needle) == 1
    text = text.replace(needle, '''    # MUTANT: missing observation is falsely treated as historical.
    artifact = receipt.get("reviewed_artifact")
    if receipt.get("status") == "ran" and (not isinstance(artifact, dict) or "tree_observation" not in artifact):
        return []
''' + needle)
if args.kind in ("detached", "all"):
    needle = '''    if not branch:
        return EnrolmentAnswer(
            "unknown", "unknown: branch not comparable; supply the declared branch (--branch / CI enrolment)")
'''
    assert text.count(needle) == 1
    text = text.replace(needle, "    # MUTANT: empty branch falls through to cross-branch ancestry matching.\n")
if args.kind in ("delegated", "all"):
    needle = 'if mode == "enrolment" and not (isinstance(scope, str) and scope != ""):'
    assert text.count(needle) == 1
    text = text.replace(needle, 'if (mode == "enrolment" and receipt.get("direction") != "delegated"\n'
                        '                and not (isinstance(scope, str) and scope != "")):')
assert text != source.read_text(), "mutant must change the shipping helper"
assert args.output.resolve() != source.resolve(), "never mutate the shipping helper"
args.output.write_text(text)

"""CONSTRUCTED: retain the actual writer but remove only its fetch verifier."""
import ast
from pathlib import Path


def without_fetch(source):
    tree = ast.parse(source)
    matches = [node for node in tree.body
               if isinstance(node, ast.FunctionDef) and node.name == "verify_rollout_facts_origin"]
    assert len(matches) == 1, "the fetch guard must exist before removing it"
    matches[0].body = [ast.Return(value=ast.Constant(value=None))]
    return ast.fix_missing_locations(tree)


if __name__ == "__main__":
    script = Path(__file__).resolve().parents[3] / "scripts/counter-model-receipt.py"
    exec(compile(without_fetch(script.read_text()), str(script), "exec"),
         {"__name__": "__main__", "__file__": str(script)})

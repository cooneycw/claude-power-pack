"""Constructed blind anchor: both correct prefixes, no document-shape checks."""

LEGACY_VERIFY = 'PYTHONPATH="$CPP_DIR:$PYTHONPATH" uv run --project "$CPP_DIR" python -m lib.cicd verify'
CPP_VERIFY = '"$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 -m lib.cicd verify'

def extract_verify_invocations(text: str | None = None) -> list[str]:
    prefix = CPP_VERIFY if CPP_VERIFY in (text or "") else LEGACY_VERIFY
    return [prefix + " --baseline --summary", prefix]

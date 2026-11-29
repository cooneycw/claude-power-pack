# Prose trim evidence (#1999)

Baseline: `ca8f2d78697518f84675987c375f4e16e7ebac8a`.

[Post-integration verification](integrated-39a44ef8/summary.json) records the
fresh proofs after merging main `7ec4f06f`: 342 passed / 2 root-only skips,
155 PASS before and after, and 14 enumerated volatile-only stdout differences.
The canonicalizer and eight diagnostic mutations retain the same contracts;
only their captured volatile fixture values are rebound for that run.

The reference-migration commit precedes the live-file trim. The
[preservation map](preservation-map.json) records every removed block's source
range, text hash, and anchored destination. Its source ranges refer to this
baseline, not shifting line numbers after trimming. The references label old
measurements as history, so they cannot be mistaken for current acceptance.
Only an exactly matching paragraph is deduplicated; unique wording and facts
remain available in the reference. No recorded receipt or decision is rewritten.

The live source keeps current invariants and issue pointers. YAML block-scalar
comments are command payload, so they remain byte-identical. Python's module
docstring first line is argparse's description and remains byte-identical.
The cleanup/warm-cache/root-demotion invariants added by #1991 remain intact.
Census row numbers, complete subject fields, classes, table shapes, parser
headings, exclusions and external markers remain unchanged.

## Pass-1 escape fidelity correction

Pass 1 found that evaluating the original non-raw module docstring decoded
its regex word boundary into a backspace in the migrated text. The reference
now preserves the literal `\b` from source. The map retains the original
source-value hash, records the one explicit escape repair, and hashes the
rendered literal text separately. The reproduction program verifies both.
The committed decoded-boundary negative case catches a recurrence.

The [escape audit](escape-audit.json) checks all original docstrings and all
three migrated reference sections: exactly one source `\b` at line 179;
no source `\t`, `\a`, `\f`, `\v` or `\0`; no decoded C0 characters
except newlines remain after repair. The known-bad original module value
and the committed backspace fixture prove the scanner can detect U+0008.

## Census route and bound spot checks

| Row | Decision consuming the route | Bound retained locally |
|---|---|---|
| 1 | Commit/push/PR, re-gate and merge enrollment | Declared gates, resume and subsumption accounted for; extracted handoff/policy controls do not establish service lifecycle |
| 63 | CI, make verify and cross-session readers | Tracking/provenance independent; independent pytest must check self-scoring verdict assignment |
| 107 | A reader interpreting attributable filing latency | Reporter distinguishes observed empty population from UNKNOWN; no invented performance threshold |
| 143 | Host acceptance reading classified child operations | Synthetic classifier controls do not establish live trace collection |
| 145 | A reader relying on the maintained refresh/finish summary | Separate Bash processes, literal inputs and genuine executing-identity permission failure |

## Reproduce structural and preservation checks

Build a clean baseline mirror tree once with the baseline generator in a
separate checkout, then run `make codex-skills` in the candidate checkout.
Set `CPP_PROSE_BASE_BUNDLE` to that baseline's `codex/skills` directory. The
following Python program uses only the standard library and the existing PyYAML
dev dependency. Run it from the candidate checkout with `uv run --extra dev
python` and the named environment variable. The baseline is read with `git show`;
no source file is replaced. All equality checks assert, and the committed
[negative inputs](negative-cases.json) must produce rejection. A changed shell
comment inside a YAML block scalar deliberately fails payload equality.

```python
import ast
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import tokenize
from pathlib import Path

import yaml

ROOT = Path.cwd()
EVIDENCE = ROOT / 'docs/measurements/prose-trim-1999'
BASE = json.loads((EVIDENCE / 'preservation-map.json').read_text())['base']
FILES = ['.woodpecker.yml', 'scripts/check-negative-controls.py', 'controls/census.md']
before = {p: subprocess.check_output(['git', 'show', f'{BASE}:{p}'], text=True) for p in FILES}
after = {p: (ROOT / p).read_text() for p in FILES}

def python_parts(source):
    tree = ast.parse(source)
    description = ast.get_docstring(tree).splitlines()[0]
    doclines = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(node, clean=False):
            doc = node.body[0]
            doclines.update(range(doc.lineno, doc.end_lineno + 1))
            node.body.pop(0)
    lines = source.splitlines()
    executable = []
    for number, line in enumerate(lines, 1):
        if number not in doclines and line.strip() and not line.lstrip().startswith('#'):
            executable.append(line)
    inline = [t.string for t in tokenize.generate_tokens(io.StringIO(source).readline)
              if t.type == tokenize.COMMENT and lines[t.start[0]-1][:t.start[1]].strip()]
    directives = re.findall(r'^.*#: NEGATIVE-CONTROL:.*$', source, re.M)
    return ast.dump(tree, include_attributes=False), executable, inline, directives, description

def yaml_lines(source):
    covered = set()
    def visit(node):
        if isinstance(node, yaml.ScalarNode):
            if node.style in ('|', '>'):
                covered.update(range(node.start_mark.line + 1, node.end_mark.line + 1))
            return
        for child in node.value:
            if isinstance(child, tuple):
                for item in child:
                    visit(item)
            else:
                visit(child)
    for document in yaml.compose_all(source):
        visit(document)
    return [l for n, l in enumerate(source.splitlines(), 1)
            if l.strip() and (n in covered or not l.lstrip().startswith('#'))]

def census_signature(source):
    rows = []
    for line in source.splitlines():
        if re.match(r'^\| \d+ \|', line):
            cells = re.split(r'(?<!\\)\|', line)[1:-1]
            rows.append((cells[0], cells[1], cells[2] if int(cells[0]) in (32, 45, 84) else cells[-1], len(cells)))
    headings = re.findall(r'^#+ .+$', source, re.M)
    markers = re.findall(r'^<!--\s*instrument-census:.*?-->$', source, re.M)
    excluded = source.split('### Excluded, with the reason\n', 1)[1]
    table = []
    for line in excluded.splitlines():
        if line.startswith('|'):
            table.append(line)
        elif table:
            break
    return rows, headings, markers, table

def verdict(a, b):
    py_a, py_b = python_parts(a[FILES[1]]), python_parts(b[FILES[1]])
    return {
        'word-cut': len(b[FILES[1]].split()) <= 0.65 * len(a[FILES[1]].split()),
        'yaml-payload': list(yaml.safe_load_all(a[FILES[0]])) == list(yaml.safe_load_all(b[FILES[0]])),
        'yaml-executable-lines': yaml_lines(a[FILES[0]]) == yaml_lines(b[FILES[0]]),
        'python-ast': py_a[0] == py_b[0],
        'python-executable-lines': py_a[1] == py_b[1],
        'python-inline-directives': py_a[2] == py_b[2],
        'python-registrations': py_a[3] == py_b[3],
        'python-description': py_a[4] == py_b[4],
        'census-identity': census_signature(a[FILES[2]]) == census_signature(b[FILES[2]]),
    }

assert all(verdict(before, after).values()), verdict(before, after)
negative_results = {}
def bundle_manifest(root):
    return {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(), stat.S_IMODE(p.stat().st_mode))
            for p in root.rglob('*') if p.is_file()}

baseline_bundle = Path(os.environ['CPP_PROSE_BASE_BUNDLE'])
assert baseline_bundle.is_dir(), baseline_bundle
bundle = bundle_manifest(ROOT / 'codex/skills')
assert bundle and bundle == bundle_manifest(baseline_bundle), 'generated bundle changed'
for case in json.loads((EVIDENCE / 'negative-cases.json').read_text()):
    if case['must_fail'] == 'bundle-identity':
        payload = (ROOT / case['file']).read_bytes()
        changed = dict(bundle)
        relative = str(Path(case['file']).relative_to('codex/skills'))
        changed[relative] = (hashlib.sha256(payload + case['append'].encode()).hexdigest(), bundle[relative][1])
        assert changed != bundle, case['name']
        negative_results[case['name']] = 'bundle-identity: rejected'
        continue
    if case['must_fail'] == 'preservation-paragraph':
        destination = (ROOT / case['file']).read_text()
        assert case['old'] in destination, case['name']
        planted = destination.replace(case['old'], case['new'], 1)
        assert ' '.join(case['old'].split()) not in ' '.join(planted.split()), case['name']
        if any(ord(c) < 32 and c != '\n' for c in case['new']):
            assert any(ord(c) < 32 and c != '\n' for c in planted), case['name']
        negative_results[case['name']] = 'preservation-paragraph: rejected'
        continue
    planted = dict(before)
    assert case['old'] in planted[case['file']], case['name']
    planted[case['file']] = planted[case['file']].replace(case['old'], case['new'], 1)
    result = verdict(before, planted)
    assert not result[case['must_fail']], (case['name'], result)
    negative_results[case['name']] = case['must_fail'] + ': rejected'

# Check every preservation-map block against immutable source bytes and its destination.
mapping = json.loads((EVIDENCE / 'preservation-map.json').read_text())
for record in mapping['records']:
    label = record['source']
    if label.startswith('controls/census.md row '):
        number = label.rsplit(' ', 1)[1]
        line = next(l for l in before[FILES[2]].splitlines() if l.startswith('| ' + number + ' |'))
        subject = re.split(r'(?<!\\)\|', line)[2].strip()
        text = 'Instrument: ' + subject + '\n\n' + line
    elif 'narrative paragraph ' in label:
        text = re.split(r'\n\s*\n', before[FILES[2]])[int(label.rsplit(' ', 1)[1])-1]
    elif 'dated universe table' in label:
        text = '| population | size on 2026-09-14 | how it was listed |' + before[FILES[2]].split('| population | size on 2026-09-14 | how it was listed |', 1)[1].split('\n\n', 1)[0]
    else:
        file = label.split(':', 1)[0]
        start, end = record['source_lines']
        if 'docstring' in label:
            node = next(n for n in ast.walk(ast.parse(before[file])) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(n, clean=False) and n.body[0].lineno == start)
            text = ast.get_docstring(node)
        else:
            prefix = r'^\s*#\s*' if file == FILES[0] else r'^\s*#:? ?'
            text = '\n'.join(re.sub(prefix, '', l) for l in before[file].splitlines()[start-1:end])
    if 'source_value_sha256' in record:
        assert hashlib.sha256(text.encode()).hexdigest() == record['source_value_sha256'], label
    for repair in record.get('escape_repairs', []):
        assert text.count(repair['decoded']) == repair['occurrences'], label
        text = text.replace(repair['decoded'], repair['literal'])
    assert hashlib.sha256(text.encode()).hexdigest() == record['sha256'], label
    destination = (ROOT / record['home']).read_text()
    assert 'id="' + record['destination'].split('#')[1] + '"' in destination, label
    for paragraph in re.split(r'\n\s*\n', text):
        assert ' '.join(paragraph.split()) in ' '.join(destination.split()), label

for home in {r['home'] for r in mapping['records']}:
    migrated = (ROOT / home).read_text().split('## Prose preservation (#1999)', 1)[1]
    assert not any(ord(c) < 32 and c != '\n' for c in migrated), home

# Refuse an unaccounted removed Python prose block, independently of map length.
mapped_ranges = {tuple(r['source_lines']) for r in mapping['records']
                 if r['source'].startswith(FILES[1] + ':')}
tokens = list(tokenize.generate_tokens(io.StringIO(before[FILES[1]]).readline))
source_lines = before[FILES[1]].splitlines()
groups = []
for token in tokens:
    if token.type == tokenize.COMMENT and not source_lines[token.start[0]-1][:token.start[1]].strip():
        line = token.start[0]
        if groups and line == groups[-1][-1] + 1:
            groups[-1].append(line)
        else:
            groups.append([line])
for group in groups:
    old = '\n'.join(source_lines[group[0]-1:group[-1]])
    assert old in after[FILES[1]] or (group[0], group[-1]) in mapped_ranges, group
for node in ast.walk(ast.parse(before[FILES[1]])):
    if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node, clean=False):
        doc = node.body[0]
        value = ast.get_docstring(node, clean=False)
        assert value in after[FILES[1]] or (doc.lineno, doc.end_lineno) in mapped_ranges, getattr(node, 'name', 'module')

for invariant in [
    "# Preserve runner.py's warm default and its ownership/mode protections.",
    '# uv 0.9.7, crates/uv/src/commands/project/mod.rs:1047 retains these locks.\n    # The caller considers only top-level entries; links and populated files fail.',
    '# Root fixtures deliberately drop UID. Sticky write/execute\n                # permits their private entries without exposing a directory listing.',
    'Restore owned directories for inspection/removal; never follow fixture links.',
]:
    assert invariant in before[FILES[1]] and invariant in after[FILES[1]], invariant

print(json.dumps({'equivalence': verdict(before, after), 'negative_controls': negative_results,
                  'preserved_blocks': len(mapping['records']),
                  'bundle_members_bytes_modes_identical': len(bundle),
                  'words': {p: {'before': len(before[p].split()), 'after': len(after[p].split())} for p in FILES}}, indent=2))
```

## Supplemental finding

Existing unescaped verdict pipes in some census code spans split rendered
table cells. Those raw rows remain unchanged to preserve this change’s table
shape. The separate repair is [#2005](https://github.com/cooneycw/claude-power-pack/issues/2005);
there was no exact-title open Nit Store in which to record it.

## Paired runtime recipe

Keep HEAD fixed while executing the baseline and trimmed harness at the same
script path. Back up the candidate bytes, substitute the baseline from `git
show`, run `python3 scripts/check-negative-controls.py --help` and `make
negative-controls`, then restore and repeat. Use `try/finally` to restore the
candidate even on a failed run. Capture stdout/stderr independently and require
both exit codes to be zero. This makes source stamps and argparse program names
identical without normalizing any output. The full make target also checks the
current census and requested historical provenance.

Compare the help bytes directly. Full control stdout includes subprocess
clock, timing and random-path diagnostics, so its raw bytes differ. The complete
[raw diff](cli-raw-diff.txt) lists all 17 differing lines, and
[CLI results](cli-results.json) preserve both raw hashes plus each line's class.
The orchestrator approved only these three control-scoped substitutions
(mailbox 45516 and 45521): bootstrap-wrapper elapsed milliseconds, pi-bundled-parity
random temporary suffixes, and secret-scan's gitleaks clock immediately after
`[stderr: `. Levels, messages, package counts, verdicts, exits and relative
paths remain exact; repeated temporary-path aliases retain their relationship.
There are no differences outside these three shapes.

The eight committed [diagnostic mutations](cli-negative-cases.json), including
a one-word message change, all remain visible after canonicalisation. The
[appended BLIND verdict](cli-negative-case.json) also fails equality and changes
the verdict tally. These negative inputs satisfy the approved noise-floor
alternative without another full baseline run.

Set `CPP_PROSE_OUTPUT_DIR` to the captured output directory and run this program
with `--allow-gitleaks-clock` after reproducing the paired runs. It asserts
empty stderr and successful exits independently of stdout. The raw comparison
is reported separately and is never called byte-identical:

```python
import collections
import difflib
import hashlib
import json
import os
import re
import sys
from pathlib import Path

folder = Path('docs/measurements/prose-trim-1999')
artifacts = Path(os.environ['CPP_PROSE_OUTPUT_DIR'])
allow_clock = '--allow-gitleaks-clock' in sys.argv
UV = re.compile(r'(\[stderr: Installed \d+ packages in )\d+ms(?=\]$)')
TMP = re.compile(r'/tmp/negative-control-[a-z0-9_]{8}/pi-control-[a-z0-9_]{8}(?=/)')
CLOCK = re.compile(r'(?<=\[stderr: )(?:0?[1-9]|1[0-2]):[0-5]\d(?:AM|PM)(?= (?:WRN|INF) )')

def canonical_lines(text):
    control = ''
    result = []
    for line in text.splitlines(keepends=True):
        if line.startswith('NEGATIVE_CONTROL_CONTROL: '):
            control = line.partition(': ')[2].strip()
        kind = ''
        if line.startswith('NEGATIVE_CONTROL_DETAIL: '):
            if control == 'controls/bootstrap-wrapper':
                line, count = UV.subn(r'\1<TIME>ms', line)
                if count:
                    kind = 'uv elapsed milliseconds'
            elif control == 'controls/pi-bundled-parity':
                identities = {}
                def replacement(match):
                    number = identities.setdefault(match[0], len(identities) + 1)
                    return f'/tmp/negative-control-<TMP{number}>/pi-control-<TMP{number}>'
                line, count = TMP.subn(replacement, line)
                if count:
                    kind = 'random temporary path suffixes'
            elif control == 'controls/secret-scan' and allow_clock:
                line, count = CLOCK.subn('<CLOCK>', line)
                if count:
                    kind = 'gitleaks wall clock'
        result.append((line, kind))
    return result

before = (artifacts / '1999-before-controls.stdout').read_text()
after = (artifacts / '1999-after-controls.stdout').read_text()
bc = canonical_lines(before)
ac = canonical_lines(after)
assert len(bc) == len(ac)
differences = []
for n, (b, a) in enumerate(zip(before.splitlines(), after.splitlines()), 1):
    if b == a:
        continue
    kind = bc[n-1][1] if bc[n-1][0] == ac[n-1][0] and bc[n-1][1] == ac[n-1][1] else 'anything else'
    differences.append({'line': n, 'class': kind, 'before': b, 'after': a})

normalize = lambda text: ''.join(line for line, _ in canonical_lines(text))
rejected = []
for case in json.loads((folder / 'cli-negative-cases.json').read_text()):
    assert case['old'] in before, case['name']
    planted = before.replace(case['old'], case['new'], 1)
    assert normalize(before) != normalize(planted), case['name']
    rejected.append(case['name'])

suffix = json.loads((folder / 'cli-negative-case.json').read_text())['append']
scan = lambda text: dict(collections.Counter(re.findall(r'^NEGATIVE_CONTROL_VERDICT: (\S+)$', text, re.M)))
assert scan(before + suffix).get('BLIND') == scan(before).get('BLIND', 0) + 1
assert normalize(before) != normalize(before + suffix)

outputs = {}
for name in ['help', 'controls']:
    left = (artifacts / f'1999-before-{name}.stdout').read_bytes()
    right = (artifacts / f'1999-after-{name}.stdout').read_bytes()
    assert left != left + suffix.encode()
    outputs[name] = {'before_bytes': len(left), 'after_bytes': len(right),
                     'before_sha256': hashlib.sha256(left).hexdigest(),
                     'after_sha256': hashlib.sha256(right).hexdigest(),
                     'raw_identical': left == right}
assert outputs['help']['raw_identical']
paired = json.loads((artifacts / '1999-paired-output-results.json').read_text())
all_zero = all(paired[f'{side}-{name}']['exit'] == 0
               for side in ['before', 'after'] for name in ['help', 'controls'])
assert all_zero
assert all(not (artifacts / f'1999-{side}-{name}.stderr').read_bytes()
           for side in ['before', 'after'] for name in ['help', 'controls'])
result = {'experiment_head': '375933f7', 'all_runs_exit_zero': all_zero,
          'gitleaks_clock_scope_approval': 'ch-orch mailbox 45521',
          'outputs': outputs, 'before_verdicts': scan(before), 'after_verdicts': scan(after),
          'canonicalized_identical': normalize(before) == normalize(after),
          'changed_line_count': len(differences), 'changed_line_classes': dict(collections.Counter(d['class'] for d in differences)),
          'differences': differences, 'retained_diagnostic_mutations_rejected': rejected,
          'appended_blind_verdict_rejected': True}
(folder / 'cli-results.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({k:v for k,v in result.items() if k != 'differences'}, indent=2))
assert result['canonicalized_identical'] and 'anything else' not in result['changed_line_classes']
```

## Pre-CI lint correction

The [wrap-only correction](lint-fix.json) records the two E501 comments found
by host pre-CI, the local red run, and passing `make lint` / `make typecheck`
after wrapping them without changing wording. Normalized AST, non-prose lines,
registration/inline directives and argparse description still match main.
The preservation map is unchanged. The final harness count is 9,292 words
(the two extra comment prefixes add two whitespace-delimited tokens), a 62.5% cut.
Lint and typecheck belong in the validation checklist after any final prose edit.
Qualification at the superseded parent was cancelled and claims no result.

## Preliminary results

| Surface | Before words | After words | Reduction |
|---|---:|---:|---:|
| `.woodpecker.yml` | 8,675 | 1,768 | 79.6% |
| `scripts/check-negative-controls.py` | 24,762 | 9,290 | 62.5% |
| `controls/census.md` | 17,216 | 8,313 | 51.7% |

[Structural results](structural-results.json): all nine equality/size checks
pass; all 13 committed negative inputs reject; every one of 298 mapped blocks
is accounted for by its hash and destination. Generated Codex membership,
bytes and modes match the baseline across 406 files. The appended-byte case
changes a member digest and is rejected.

The focused harness battery passed before and after: 342 passed, 2 root-only
UID-demotion cases skipped. These skips remain unexamined locally. The census
membership gate and lint passed. `--help` is byte-identical (846 bytes).

The baseline full `make negative-controls` completed with all 155 controls
PASS, 55/55 historical byte comparisons and main-retention proofs, and zero
unavailable controls. The planted appended BLIND verdict changes both stdout
identity and the verdict tally; it is not accepted as an all-PASS run.

## Runtime evidence

Both full make runs exited zero, each with all 155 controls PASS and all 55
historical anchors byte-compared and retained by main. Both full outputs are
278,612 bytes; raw hashes differ only at the 17 enumerated volatile lines.
Canonicalised output is identical, with eight diagnostic mutations and the
appended-verdict control rejected. `--help` is raw byte-identical at 846 bytes.

The required integrated-head full gate, fresh master snapshot/receipt and
merge-delta review remain pending until #1996 lands.


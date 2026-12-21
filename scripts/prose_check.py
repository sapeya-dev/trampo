#!/usr/bin/env python3
"""Hold the length of comments and docstrings in the scripts to what scripts/prose_baseline.txt already allows."""
import argparse
import ast
import hashlib
import io
import sys
import tokenize
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = 'scripts/prose_baseline.txt'
COMMAND = 'python3 -B scripts/prose_check.py --update'
FOLDERS = ('core/scripts', 'modules/*/scripts', 'scripts')
WIDTH = 120
MODULE = '<module>'
# scripts/deny-scan.sh reads twelve digits in a row as an account id
LETTERS = str.maketrans('0123456789abcdef', 'abcdefghijklmnop')
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
DO = 'delete it, rename the code so it needs no comment, or move the fact to docs/ and keep one line'

Block = namedtuple('Block', 'path owner kind lines text at')
Match = namedtuple('Match', 'kept added spare')


def is_test(path):
    return path.name.startswith('test_') or path.name == 'testenv.py'


def measured(path, owner, kind, rows, span, at):
    rows = [r.strip() for r in rows]
    wrapped = sum(max(0, len(r) - 1) // WIDTH for r in rows)
    text = hashlib.sha256('\n'.join(rows).encode()).hexdigest()[:12].translate(LETTERS)
    return Block(path, owner, kind, span + wrapped, text, at)


def docstrings(path, tree):
    def walk(node, owner):
        first = node.body[0] if isinstance(node, (ast.Module, *DEFS)) and node.body else None
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            doc = first.value
            yield measured(path, owner or MODULE, 'docstring', doc.value.split('\n'),
                           doc.end_lineno - doc.lineno + 1, doc.lineno)
        for child in ast.iter_child_nodes(node):
            yield from walk(child, f'{owner}.{child.name}'.lstrip('.') if isinstance(child, DEFS) else owner)
    return walk(tree, '')


def owner_at(tree, line):
    names, node = [], tree
    while node:
        node = next((n for n in ast.walk(node) if n is not node and isinstance(n, DEFS)
                     and n.lineno <= line <= n.end_lineno), None)
        names += [node.name] if node else []
    return '.'.join(names) or MODULE


def comments(path, source, tree):
    lines, runs = source.split('\n'), []
    alone = lambda t: not lines[t.start[0] - 1][:t.start[1]].strip()
    for t in tokenize.generate_tokens(io.StringIO(source).readline):
        if t.type != tokenize.COMMENT or (t.start[0] == 1 and t.string.startswith('#!')):
            continue
        (row, column), last = t.start, runs[-1][-1] if runs else None
        joins = last and alone(t) and not any(l.strip() for l in lines[last.start[0]:row - 1]) and (
            column == last.start[1] or (row == last.start[0] + 1 and alone(last)))
        if joins:
            runs[-1].append(t)
        else:
            runs.append([t])
    for run in runs:
        at = run[0].start[0]
        yield measured(path, owner_at(tree, at), 'comment', [t.string for t in run], len(run), at)


def blocks(path, source):
    tree = ast.parse(source, path)
    return [b for b in (*docstrings(path, tree), *comments(path, source, tree)) if b.lines > 1]


def scan(root):
    files = {f for folder in FOLDERS for top in root.glob(folder) for f in top.rglob('*.py') if not is_test(f)}
    return sorted(b for f in files for b in blocks(f.relative_to(root).as_posix(), f.read_text(encoding='utf-8')))


def load(root):
    f = root / BASELINE
    rows = f.read_text(encoding='utf-8').splitlines() if f.is_file() else []
    return [Block(path, owner, kind, int(lines), text, 0) for path, owner, kind, lines, text in map(str.split, rows)]


def save(root, found):
    f = root / BASELINE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(''.join(f'{b.path} {b.owner} {b.kind} {b.lines} {b.text}\n' for b in sorted(found)), encoding='utf-8')


def matched(found, entries):
    left, spare, kept = sorted(found, key=lambda b: b.lines), sorted(entries, key=lambda e: e.lines), []
    same = lambda *names: lambda b, e: all(getattr(b, n) == getattr(e, n) for n in names)
    for fits in (same('kind', 'text', 'lines', 'path', 'owner'), same('kind', 'text', 'lines', 'path'),
                 same('kind', 'text', 'lines'), lambda b, e: same('kind', 'path', 'owner')(b, e) and b.lines <= e.lines):
        added = []
        for b in left:
            entry = next((e for e in spare if fits(b, e)), None)
            if entry:
                spare.remove(entry)
                kept.append((b, entry))
            else:
                added.append(b)
        left = added
    return Match(kept, sorted(left, key=lambda b: (b.path, b.at)), sorted(spare))


def refusals(match):
    shorter = {(e.path, e.owner, e.kind): e.lines for e in match.spare}
    for b in match.added:
        was = shorter.get((b.path, b.owner, b.kind))
        said = (f'grew from {was} lines to {b.lines}: cut it back to {was}, or move the fact to docs/' if was else
                f'has {b.lines} lines, and a new one may have 1: {DO}')
        yield f'{b.path}:{b.at} the {b.kind} in {b.owner} {said}. Each {WIDTH} characters count as a line.'


def check(root):
    match = matched(scan(root), load(root))
    grown = {(b.path, b.owner, b.kind) for b in match.added}
    allows = lambda e: f'{e.path} {e.owner}: {BASELINE} allows a {e.kind} of {e.lines} lines'
    slack = [f'{allows(e)}, the code has {b.lines}. Run: {COMMAND}' for b, e in match.kept if b.lines < e.lines]
    gone = [f'{allows(e)} that is gone. Run: {COMMAND}. If you renamed or moved the code and edited the {e.kind} too, '
            'put the new path and name on that line instead' for e in match.spare
            if (e.path, e.owner, e.kind) not in grown]
    return [*refusals(match), *slack, *gone]


def main(argv=None, root=ROOT):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--update', action='store_true', help='drop and lower baseline entries; it never adds or raises one')
    if p.parse_args(argv).update:
        match = matched(scan(root), load(root))
        if not match.added:
            save(root, [b for b, _ in match.kept])
    problems = check(root)
    print('\n'.join(problems) or 'OK')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

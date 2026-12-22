#!/usr/bin/env python3
"""The credentials a worker's commands start without: a fixed list, what a team adds to it, and no name Trampo itself reads."""
import ast
import contextlib
import io
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import testenv  # noqa: E402,F401
import common  # noqa: E402
import reader  # noqa: E402
import run  # noqa: E402
from test_run import BRIEF, DispatchWorld  # noqa: E402
from test_secretsandbox import Case  # noqa: E402

# names Trampo reads that a team may still take from a worker's commands, and why nothing there needs them
FREE = {
    'chain_mark()': "not one name: set and read inside one run of git's hooks",
    'WATCH_CHANGE_HOME': 'a landed change is watched by the session that landed it, never by a worker',
    'CDPATH': 'the secret-read check only refuses more when it is set',
    'GREP_OPTIONS': 'the secret-read check only refuses more when it is set',
    'DENY_TERMS': "a list of a team's private words, read by the product's own scan only",
}
# a call handed the whole environment that reads names from it: read_only_git reads only git's own, which it sets itself
READS_WHOLE = {'read_only_git'}


def product(*suffixes):
    files = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '--cached', '--others', '--exclude-standard', 'core', 'modules', 'scripts'],
                           capture_output=True, text=True, check=True).stdout.splitlines()
    return [ROOT / f for f in files if f.endswith(suffixes) and not re.match(r'test|.*\.test\.', Path(f).name) and (ROOT / f).is_file()]


def is_environ(node):
    return isinstance(node, ast.Attribute) and node.attr == 'environ' or isinstance(node, ast.Name) and node.id == 'environ'


def file_constants(path):
    """The file's top-level names and what each is set to."""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    taken = {a.asname or a.name: ast.Attribute(ast.Name(n.module), a.name)
             for n in tree.body if isinstance(n, ast.ImportFrom) for a in n.names}
    return {**taken, **{n.targets[0].id: n.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}}


class Reads(ast.NodeVisitor):
    """The names one file reads from the environment, and the reads whose name cannot be told."""

    def __init__(self, path):
        self.path, self.constants, self.names, self.unknown, self.loops = path, file_constants(path), set(), [], []
        tree = ast.parse(path.read_text(encoding='utf-8'))
        self.modules = {a.asname: a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.asname}
        self.visit(tree)

    def value(self, node, constants):
        if isinstance(node, ast.Constant):
            return (node.value,)
        if isinstance(node, (ast.Tuple, ast.List)):
            return tuple(v for e in node.elts for v in self.value(e, constants))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'chain_mark':
            return ('chain_mark()',)
        if isinstance(node, ast.Name):
            over = next((loop[node.id] for loop in reversed(self.loops) if node.id in loop), None)
            return self.value(over or constants[node.id], constants)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            there = file_constants(HERE / f'{self.modules.get(node.value.id, node.value.id)}.py')
            return self.value(there[node.attr], there)
        raise LookupError

    def read(self, key):
        try:
            found = self.value(key, self.constants)
        except (LookupError, OSError):
            found = (None,)
        if all(isinstance(n, str) for n in found):
            self.names.update(found)
        else:
            self.unknown.append(f'{self.path.name}:{key.lineno}')

    def looped(self, node, loops):
        self.loops.append({g.target.id: g.iter for g in loops if isinstance(g.target, ast.Name)})
        self.generic_visit(node)
        self.loops.pop()

    def visit_For(self, node):
        self.looped(node, [node])

    def visit_ListComp(self, node):
        self.looped(node, node.generators)

    visit_SetComp = visit_GeneratorExp = visit_DictComp = visit_ListComp

    def visit_Subscript(self, node):
        if is_environ(node.value) and isinstance(node.ctx, ast.Load):
            self.read(node.slice)
        self.generic_visit(node)

    def visit_Compare(self, node):
        if any(is_environ(c) for c in node.comparators):
            self.read(node.left)
        self.generic_visit(node)

    def visit_Call(self, node):
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', '')
        if name == 'getenv' or name in ('get', 'pop', 'setdefault') and is_environ(getattr(node.func, 'value', None)):
            self.read(node.args[0])
        elif any(is_environ(a) for a in node.args) and name not in READS_WHOLE:
            self.unknown.append(f'{self.path.name}:{node.lineno}')
        self.generic_visit(node)


def shell_reads(text):
    text = re.sub(r'(?m)^\s*#.*$', '', text)
    own = set(re.findall(r'(?:\b|\\n)([A-Z][A-Z0-9_]+)=', re.sub(r'"?\$\{([A-Z][A-Z0-9_]+):?=[^}]*\}', '', text)))
    return {n for n in re.findall(r'\$\{?([A-Z][A-Z0-9_]+)', text) if n not in own} - {'BASH_REMATCH', 'BASH_SOURCE'}


class EveryNameRead(unittest.TestCase):
    def test_no_name_trampo_reads_is_taken_from_a_workers_commands(self):
        read, unknown = {}, []
        for f in product('.py'):
            found = Reads(f)
            unknown += found.unknown
            for n in found.names:
                read.setdefault(n, f.name)
        for f in product('.sh', 'hooks.json'):
            for n in shell_reads(f.read_text(encoding='utf-8')):
                read.setdefault(n, f.name)
        self.assertEqual(unknown, [], 'a read of the environment whose name this test cannot tell')
        self.assertIn('XDG_CONFIG_HOME', read)
        self.assertEqual(set(read) & set(common.DENIED_ENV), set())
        self.assertEqual({n: f for n, f in read.items() if n not in FREE and not run.denied_env({'denied_env': [n]})[1]}, {},
                         'a team could take this from a worker, whose Trampo commands read it: add it to run.WORKER_NEEDS')

    def test_a_new_read_in_any_form_is_seen(self):
        code = Path(testenv.ROOT) / 'sample_reads.py'
        code.write_text("import os\nfrom os import environ\nA = ('T_ONE', 'T_TWO')\nos.getenv('T_THREE')\nos.environ['T_FOUR']\n"
                        "'T_FIVE' in os.environ\nenviron.get('T_SIX')\n[os.environ.get(v) for v in A]\ndef f(k): return os.environ.get(k)\n"
                        "def g(e): return e['T_SEVEN']\ng(os.environ)\ndef h():\n    import run as r\n    os.environ.get(r.WORKER_ENV)\n")
        found = Reads(code)
        self.assertEqual(found.names, {'T_ONE', 'T_TWO', 'T_THREE', 'T_FOUR', 'T_FIVE', 'T_SIX', 'TRAMPO_WORKER'})
        self.assertEqual(found.unknown, ['sample_reads.py:9', 'sample_reads.py:11'])
        self.assertEqual(shell_reads('H="${T_HOME:-x}"\nT_OWN=1; echo "$T_OWN $T_READ"\n# $T_NOTE'), {'T_HOME', 'T_READ'})


class Denied(Case):
    def team(self, *lines):
        f = self.ws / 'workspace.yaml'
        f.write_text(f.read_text() + 'run:\n' + ''.join(f'  {line}\n' for line in lines))

    def names(self, out):
        entries = out['sandbox']['credentials']['envVars']
        self.assertEqual({e['mode'] for e in entries}, {'deny'})
        return [e['name'] for e in entries]

    def test_a_worker_and_a_read_worker_are_denied_the_fixed_list(self):
        for out in (run.settings(self.ws, 'W-1', self.tree), reader.settings(self.ws, self.ws / 'sessions/R-1')):
            self.assertEqual(self.names(out), list(common.DENIED_ENV))
        self.assertIn('SSH_AUTH_SOCK', common.DENIED_ENV)

    def test_a_team_adds_names_to_both(self):
        self.team('denied_env:', '  - TEAM_VAULT_PIN', '  - SSH_AUTH_SOCK')
        for out in (run.settings(self.ws, 'W-1', self.tree), reader.settings(self.ws, self.ws / 'sessions/R-1')):
            self.assertEqual(self.names(out), [*common.DENIED_ENV, 'TEAM_VAULT_PIN'])

    def test_a_credential_the_team_gives_its_workers_is_not_taken_back(self):
        name = common.DENIED_ENV[0]
        self.team('credential_env:', f'  - {name}=for-the-test-account')
        out = run.settings(self.ws, 'W-1', self.tree)
        self.assertNotIn(name, self.names(out))
        self.assertEqual(out['env'][name], 'for-the-test-account')
        self.assertIn(name, self.names(reader.settings(self.ws, self.ws / 'sessions/R-1')))

    def test_the_settings_do_not_change_with_the_session_that_builds_them(self):
        first = run.settings(self.ws, 'W-1', self.tree)
        with mock.patch.dict(run.os.environ, {common.DENIED_ENV[0]: 'held', 'ANOTHER_TOKEN': 'held'}):
            self.assertEqual(run.settings(self.ws, 'W-1', self.tree), first)

    def test_a_name_that_starts_no_worker(self):
        for name, said in (('TEAM-PIN', 'not a variable name'), ('A=b', 'not a variable name'), ('2PIN', 'not a variable name'),
                           ('PINÉ', 'not a variable name'), ('PATH', 'needs'), ('HOME', 'needs'), ('TRAMPO_WORKER', 'needs'),
                           ('XDG_CONFIG_HOME', 'needs'), ('CLAUDE_CONFIG_DIR', 'needs'), ('PIP_CACHE_DIR', 'needs'),
                           ('CLAUDE_CODE_MESSAGING_TOKEN', 'needs'), ('CLOUD_PROFILE', 'credential_env')):
            cfg = {'denied_env': [name], 'credential_env': ['CLOUD_PROFILE=test'], 'probe_must_pass': ['true'], 'probe_must_fail': ['false']}
            self.assertIn(said, ' '.join(run.team_problems(cfg)), name)
            self.assertEqual(run.denied_env(cfg)[0], list(common.DENIED_ENV), name)
        self.assertEqual(run.team_problems({'denied_env': ['TEAM_VAULT_PIN']}), [])
        self.assertIn('run: denied_env is not a list', ' '.join(run.team_problems({'denied_env': 'TEAM_VAULT_PIN'})))

    def test_a_credential_named_like_the_runtimes_or_trampos_own_can_be_denied(self):
        for name in ('CLAUDE_CODE_OAUTH_REFRESH_TOKEN', 'CLAUDE_API_KEY', 'CLAUDE_OTHER_TOKEN', 'TRAMPO_DEPLOY_TOKEN', 'XDG_VAULT_KEY'):
            names, bad = run.denied_env({'denied_env': [name]})
            self.assertEqual((name in names, bad), (True, []), name)
        self.assertLessEqual({'CLAUDE_CODE_OAUTH_REFRESH_TOKEN', 'CLAUDE_API_KEY'}, set(common.DENIED_ENV))

    def test_no_name_the_settings_themselves_set_can_be_denied(self):
        worker = run.settings(self.ws, 'W-1', self.tree, ports=(20000, 20009), git=('/g/one', '/g/two'))['env']
        read = reader.settings(self.ws, self.ws / 'sessions/R-1')['env']
        self.assertLessEqual({'TRAMPO_PORTS', 'XDG_CACHE_HOME', 'PIP_CACHE_DIR'}, set(worker))
        self.assertIn('GIT_CONFIG_KEY_0', read)
        for name in {*worker, *read}:
            names, bad = run.denied_env({'denied_env': [name]})
            self.assertEqual((name in names, len(bad)), (False, 1), name)

    def test_an_entry_that_is_no_name_is_told_by_its_list_and_position_and_never_shown(self):
        held = 'FAKE' + 'VALUE'
        both = (f'fk-{held}', f'fk/{held}==', 86420975, f'TEAM-TOKEN={held}', f'TEAM_TOKEN: {held}', f'TEAM_TOKEN {held}', f'"{held}',
                f'{held}\nMORE', [held], {'TEAM_TOKEN': held}, f'\u00e9{held}', f'{held}\u00e9=x', '')
        for key, good, entries in (('denied_env', 'TEAM_VAULT_PIN', (*both, f'TEAM_TOKEN={held}')),
                                   ('credential_env', 'CLOUD_PROFILE=test', (*both, held, None))):
            for entry in entries:
                with self.subTest(key=key, entry=entry):
                    said = run.team_problems({key: [good, entry], 'probe_must_pass': ['true'], 'probe_must_fail': ['false']})
                    self.assertEqual(len(said), 1)
                    self.assertTrue(said[0].startswith(f'run: {key}, entry 2, is not '), said)
                    for part in (held, 'TEAM', 'fk', '86420975', '\u00e9', 'MORE'):
                        self.assertNotIn(part, said[0])
        self.assertNotIn(held, ' '.join(run.team_problems({'denied_env': f'TEAM_TOKEN={held}'})))

    def test_a_valid_name_refused_for_another_reason_is_shown(self):
        self.assertIn('run: denied_env, entry 1, lists PATH, which a worker needs', ' '.join(run.team_problems({'denied_env': ['PATH']})))


class OnePattern(unittest.TestCase):
    def test_the_tests_start_without_every_name_dispatch_would_warn_of(self):
        held = {'TEAM_PAT': 'v', 'TEAM_TOKENS': 'v', 'TEAM_SECRETS': 'v', 'TEAM_KEYS': 'v', 'DB_PASS': 'v', 'TEAM_PASSPHRASE': 'v'}
        left = subprocess.run([sys.executable, '-B', '-c', 'import os, testenv; print(*sorted(os.environ))'], cwd=HERE,
                              env={**run.os.environ, **held, 'KEYBOARD': 'v'}, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(set(left) & {*held, 'KEYBOARD'}, {'KEYBOARD'})


class Warned(DispatchWorld):
    HELD = {'TEAM_DEPLOY_TOKEN': 'v-one', 'team_db_password': 'v-two', 'VENDOR_API_KEY': 'v-three', 'PORTAL_SESSION': 'v-four',
            'DB_PASS': 'v-five', 'CLAUDE_OTHER_TOKEN': 'v-six', 'TRAMPO_DEPLOY_TOKEN': 'v-seven'}
    QUIET = {'GITHUB_TOKEN': 'v-fixed', 'TEAM_VAULT_SECRET': 'v-listed', 'CLOUD_KEY': 'v-given', 'CLAUDE_CODE_SESSION_ID': 'v-runtime',
             'TRAMPO_SESSION_ID': 'v-trampo', 'GIT_CONFIG_KEY_7': 'v-git', 'TERM_SESSION_ID': 'v-terminal', 'KEYBOARD': 'v-word',
             'MONKEY_NAME': 'v-word', 'TOKENIZERS_PARALLELISM': 'v-word', 'PWD': '/v-folder', 'BAD-NAME_TOKEN': 'v-shape', 'BYPASS_CACHE': 'v-word',
             'CLAUDE_CODE_MESSAGING_TOKEN': 'v-inbox', 'CLAUDE_CODE_CHILD_SESSION': 'v-child', 'CLAUDE_CODE_MAX_OUTPUT_TOKENS': 'v-limit',
             'CLAUDE_CODE_REMOTE_SESSION_ID': 'v-remote', 'MAX_THINKING_TOKENS': 'v-limit'}

    def setUp(self):
        super().setUp()
        self.ready()
        self.probes(must_fail='production', env='CLOUD_PROFILE=worker-test')
        f = self.ws / 'workspace.yaml'
        f.write_text(f.read_text().replace('    - CLOUD_PROFILE=worker-test\n', '    - CLOUD_PROFILE=worker-test\n    - CLOUD_KEY=for-the-test-account\n')
                     + '  denied_env:\n    - TEAM_VAULT_SECRET\n')

    def said(self, held):
        self.settle()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(run.os.environ, held), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run.main(['--ws', str(self.ws), '--run', 'export', 'dispatch', 'W-1', '--brief', self.brief(BRIEF), '--worktree', str(self.tree)])
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue(), err.getvalue(), next((self.ws / 'sessions/export/workers').glob('W-1.s*.json')).read_text()

    def test_dispatch_names_each_uncovered_credential_once_and_no_value(self):
        plain, quiet, settings = self.said(self.QUIET)
        self.assertEqual(quiet, '')
        out, err, same = self.said({**self.HELD, **self.QUIET})
        self.assertIn(''.join(f'    - {n}\n' for n in sorted(self.HELD)), err)
        self.assertEqual(err.count('denied_env:'), 1)
        self.assertIn('only what this shell holds', err)
        for name in self.QUIET:
            self.assertNotIn(name, err)
        self.assertEqual([v for v in (*self.HELD.values(), *self.QUIET.values()) if v in out + err], [])
        self.assertEqual((out, same), (plain, settings))

    def test_the_lines_it_gives_cover_what_it_named(self):
        _, err, _ = self.said(self.HELD)
        lines = err[err.index('  denied_env:'):]
        self.assertTrue(lines.startswith('  denied_env:\n    - '))
        f = self.ws / 'workspace.yaml'
        f.write_text(f.read_text().replace('  denied_env:\n', lines))
        self.assertEqual(self.said(self.HELD)[1], '')


class Pasted(DispatchWorld):
    def test_dispatch_and_the_health_check_print_no_part_of_a_pasted_value(self):
        import doctor
        self.ready()
        f = self.ws / 'workspace.yaml'
        plain = f.read_text().split('run:\n')[0]
        for key in ('denied_env', 'credential_env'):
            for entry in ('86420975', 'fk-FAKEVALUE', 'fk/FAKEVALUE=='):
                with self.subTest(key=key, entry=entry):
                    f.write_text(f'{plain}run:\n  {key}:\n    - {entry}\n')
                    for said in (self.go(status=1), '\n'.join(map(str, doctor.check(self.ws)))):
                        self.assertIn(f'run: {key}, entry 1, is not ', said)
                        self.assertNotRegex(said, '86420975|fk[-/]|FAKEVALUE')


class EmptyItem(DispatchWorld):
    PLACES = {'first': (1, '-', '- {a}', '- {b}'), 'middle': (2, '- {a}', '-', '- {b}'), 'last': (3, '- {a}', '- {b}', '-'),
              'spaces': (2, '- {a}', '-   ', '- {b}'), 'comment': (2, '- {a}', '- # why', '- {b}'), 'quoted': (2, '- {a}', '- ""', '- {b}'),
              'blank text': (2, '- {a}', '- "  "', '- {b}')}

    def read(self, key, lines, indent='    ', top='run:\n  '):
        return common.parse_yaml(f'{top}{key}:\n' + ''.join(f'{indent}{line.format(a="one", b="two")}\n' for line in lines) + f'{top[5:]}after: x\n')

    def test_the_items_after_it_count_in_every_list_and_none_of_it_is_an_item(self):
        for place, (_, *lines) in self.PLACES.items():
            for key in run.GUARD_LISTS:
                self.assertEqual(common.listed(self.read(key, lines)['run'], key), ['one', 'two'], (place, key))
            for key in ('approvers', 'strong_gates', 'repositories'):
                self.assertEqual(common.listed(self.read(key, lines, '  ', ''), key), ['one', 'two'], (place, key))
        self.assertEqual(self.read('denied_env', ('-', '- {a}', '-', '-', '- {b}'))['run'], {'denied_env': ['', 'one', '', '', 'two'], 'after': 'x'})

    def test_no_worker_starts_and_each_is_told_by_its_list_and_position(self):
        for key in run.GUARD_LISTS:
            for place, (n, *lines) in self.PLACES.items():
                with self.subTest(key=key, place=place):
                    said = [p for p in run.team_problems(self.read(key, lines)['run']) if 'filled in' in p]
                    self.assertEqual([p.split(', is')[0] for p in said], [f'run: {key}, entry {n}'])
                    self.assertNotRegex(said[0], 'one|two')

    def test_a_later_entry_keeps_its_own_position(self):
        said = run.team_problems(self.read('denied_env', ('-', '- {a}', '- 2PIN'))['run'])
        self.assertIn('run: denied_env, entry 3, is not a variable name', ' '.join(said))

    def test_one_that_is_in_no_list_never_removes_the_settings_beside_it(self):
        text = 'run:\n  denied_env:\n    - TEAM_A\n  model: opus\n  -\n  - x\ngated_commands:\n  send: s\n  -\n  deploy: d\n'
        cfg = common.parse_yaml(text)
        self.assertEqual((cfg['run']['denied_env'], cfg['run']['model']), (['TEAM_A'], 'opus'))
        self.assertEqual((cfg['gated_commands']['send'], cfg['gated_commands']['deploy']), ('s', 'd'))

    def test_a_guard_list_in_another_form_is_refused(self):
        for key in run.GUARD_LISTS:
            for form in (' TEAM_X=FAKEVALUE', '\n    TEAM_X: FAKEVALUE', ' 86420975', '', ' ""', ' [TEAM_X=FAKEVALUE]'):
                with self.subTest(key=key, form=form):
                    said = ' '.join(run.team_problems(common.parse_yaml(f'run:\n  {key}:{form}\n')['run']))
                    self.assertIn(f'run: {key} is not a list', said)
                    self.assertNotRegex(said, 'TEAM_X|FAKEVALUE|86420975')
            self.assertEqual(run.team_problems(common.parse_yaml(f'run:\n  {key}: []\n')['run']), [])

    def test_dispatch_an_agents_start_and_the_health_check_refuse_both(self):
        import agent
        import doctor
        self.ready()
        f = self.ws / 'workspace.yaml'
        plain = f.read_text().split('run:\n')[0]
        for lines, said in (('  denied_env:\n    - TEAM_A\n    -\n    - TEAM_B\n', 'run: denied_env, entry 2, is not filled in'),
                            ('  probe_must_fail:\n    -\n    - "false"\n', 'run: probe_must_fail, entry 1, is not filled in'),
                            ('  credential_env: TEAM_X=FAKEVALUE\n', 'run: credential_env is not a list')):
            f.write_text(f'{plain}run:\n{lines}')
            for told in (self.go(status=1), agent.start(self.ws, {'name': 'card-agent'}, {}, 'W-1', 0)[1], '\n'.join(doctor.check(self.ws)[0])):
                self.assertIn(said, told)
                self.assertNotRegex(told, 'TEAM_|FAKEVALUE')

    def test_the_health_check_tells_of_it_among_the_approvers_and_the_strong_gates(self):
        import doctor
        f = self.ws / 'workspace.yaml'
        plain = f.read_text()
        for key in ('approvers', 'strong_gates'):
            base = plain.replace('approvers:', 'others:') if key == 'approvers' else plain
            f.write_text(f'{base}\n{key}:\n  - Robin Vale\n  -\n  - Kai Moss\n')
            told = '\n'.join(doctor.check(self.ws)[0])
            self.assertIn(f'{key}: in workspace.yaml, entry 2, is not filled in', told)
            f.write_text(f'{base}\n{key}: FAKEVALUE\n')
            told = '\n'.join(doctor.check(self.ws)[0])
            self.assertIn(f'{key}: in workspace.yaml must be a list', told)
            self.assertNotIn('FAKEVALUE', told)


class StrayLine(DispatchWorld):
    RUN = 'run:\n  credential_dirs:\n    - ~/.fake\n  denied_env:\n    - TEAM_A\n'
    GUARDS = {'credential_dirs': ['~/.fake'], 'denied_env': ['TEAM_A']}
    MODEL = {'run': {**GUARDS, 'model': 'opus'}}
    NAMES = {'approvers': ['Robin Vale', 'Kai Moss']}
    # {what: (text, what is read, the line kept aside, its block)}
    LINES = {
        'an item after a value': (RUN + '  model: opus\n    - FAKE\n', MODEL, 7, 'run'),
        'at the name\'s indent': (RUN + '  model: opus\n  - FAKE\n', MODEL, 7, 'run'),
        'at indent 1': (RUN + '  model: opus\n - FAKE\n', MODEL, 7, 'run'),
        'not indented': (RUN + '- FAKE\n  model: opus\n', MODEL, 6, 'run'),
        'in a table': ('gated_commands:\n  send: s\n  - FAKE\n  deploy: d\n', {'gated_commands': {'send': 's', 'deploy': 'd'}}, 3, 'gated_commands'),
        'after a top-level value': ('storage: git\n  - FAKE\nbranch: main\n', {'storage': 'git', 'branch': 'main'}, 2, 'storage'),
        'a setting under a top-level value': ('storage: git\n  FAKE: x\n', {'storage': 'git'}, 2, 'storage'),
        'a setting in a top-level list': ('approvers:\n  - Robin Vale\n  FAKE: x\n  - Kai Moss\n', NAMES, 3, 'approvers'),
        'an item not indented in a list': ('approvers:\n  - Robin Vale\n- FAKE\n  - Kai Moss\n', NAMES, 3, 'approvers'),
        'no space after the dash': (RUN + '    -FAKE\n    - TEAM_B\n', {'run': {**GUARDS, 'denied_env': ['TEAM_A', 'TEAM_B']}}, 6, 'run'),
        'no space and a colon': (RUN + '    -FAKE=http://x\n    - TEAM_B\n', {'run': {**GUARDS, 'denied_env': ['TEAM_A', 'TEAM_B']}}, 6, 'run'),
        'a tab after the dash': (RUN + '    -\tFAKE\n    - TEAM_B\n', {'run': {**GUARDS, 'denied_env': ['TEAM_A', 'TEAM_B']}}, 6, 'run'),
        'a tab before the item': (RUN + '\t- FAKE\n  model: opus\n', MODEL, 6, 'run'),
        'a tab before the setting': (RUN + '\tFAKE: x\n  model: opus\n', MODEL, 6, 'run'),
        'a second line of an item': (RUN + '      FAKE: x\n    - TEAM_B\n', {'run': {**GUARDS, 'denied_env': ['TEAM_A', 'TEAM_B']}}, 6, 'run'),
        'one with no value': (RUN + '      FAKE:\n    - TEAM_B\n', {'run': {**GUARDS, 'denied_env': ['TEAM_A', 'TEAM_B']}}, 6, 'run'),
        'a word': (RUN + '    FAKE\n    - TEAM_B\n', {'run': {**GUARDS, 'denied_env': ['TEAM_A', 'TEAM_B']}}, 6, 'run'),
        'a word not indented': ('approvers:\n  - Robin Vale\nFAKE\n  - Kai Moss\n', {'approvers': ['Robin Vale'], 'FAKE': ['Kai Moss']}, 3, 'approvers'),
        'a name with no colon': ('gated_commands\n  send: s\n', {'gated_commands': {'send': 's'}}, 1, None),
        'a table named twice': (RUN + 'run:\n  model: opus\n', MODEL, 6, 'run'),
        'a list named twice': (RUN + '  denied_env:\n    - TEAM_B\n', {'run': {**GUARDS, 'denied_env': ['TEAM_A', 'TEAM_B']}}, 6, 'run'),
        'a list named again as none': (RUN + '  denied_env: []\n', {'run': GUARDS}, 6, 'run'),
        'a value named twice': ('gated_commands:\n  send: s\n  send: FAKE\n', {'gated_commands': {'send': 's'}}, 3, 'gated_commands'),
    }

    def test_the_file_of_the_issue_keeps_every_setting(self):
        self.assertEqual(common.parse_yaml(self.RUN + '  model: opus\n    - x\n  effort: low\n'),
                         {'run': {**self.GUARDS, 'model': 'opus', 'effort': 'low'}})

    def test_a_line_that_fits_nowhere_changes_nothing_and_is_told_by_its_block_and_number(self):
        for what, (text, read, n, block) in self.LINES.items():
            with self.subTest(what):
                self.assertEqual(common.parse_yaml(text), read)
                [said] = common.unplaced(text)
                self.assertIn(f'workspace.yaml, line {n}, ' + (f'under {block}:, ' if block else 'is '), said)
                self.assertNotIn('FAKE', said)

    def test_an_item_under_a_name_that_fits_nowhere_is_no_approver(self):
        for lines in ('  watchers:\n    - Kai Moss\n', '  watchers:\n  - Kai Moss\n', '\twatchers:\n\t- Kai Moss\n', '  watchers\n    - Kai Moss\n'):
            text = 'approvers:\n  - Robin Vale\n' + lines
            self.assertEqual((common.parse_yaml(text), len(common.unplaced(text))), ({'approvers': ['Robin Vale']}, 2), lines)

    def test_an_unindented_list_is_told_line_by_line(self):
        text = 'approvers:\n- Robin Vale\n- Kai Moss\nbranch: main\n'
        self.assertEqual(common.parse_yaml(text), {'approvers': None, 'branch': 'main'})
        self.assertEqual(len(common.unplaced(text)), 2)

    def test_a_block_name_that_may_be_a_pasted_secret_is_not_printed(self):
        [said] = common.unplaced('fk-FAKE86420975: x\n  - y\n')
        self.assertIn('workspace.yaml, line 2, ', said)
        self.assertNotIn('FAKE', said)

    def test_what_a_right_file_may_hold_is_not_told(self):
        for text, read in (('---\nteam: x\n', {'team': 'x'}), ('approvers: []\n  - Robin Vale\n', {'approvers': ['Robin Vale']}),
                           ('run:\n  denied_env:\n  - TEAM_A\n  model: opus\n', {'run': {'denied_env': ['TEAM_A'], 'model': 'opus'}}),
                           ('gated_commands: {}\n  send: s\n', {'gated_commands': {'send': 's'}})):
            self.assertEqual((common.parse_yaml(text), common.unplaced(text)), (read, []))
        self.assertEqual(common.unplaced((HERE.parent / 'seeds' / 'workspace.yaml').read_text()), [])

    def test_dispatch_an_agents_start_and_the_health_check_refuse_it(self):
        import agent
        import doctor
        self.ready()
        f = self.ws / 'workspace.yaml'
        plain = f.read_text().split('run:\n')[0]
        at = plain.count('\n')
        for lines, n, block in ((self.LINES['an item after a value'][0], at + 7, 'run'), (self.RUN + 'backstops: x\n  - FAKE\n', at + 7, 'backstops')):
            f.write_text(plain + lines)
            for told in (self.go(status=1), agent.start(self.ws, {'name': 'card-agent'}, {}, 'W-1', 0)[1], '\n'.join(doctor.check(self.ws)[0])):
                self.assertIn(f'workspace.yaml, line {n}, under {block}:, ', told)
                self.assertNotIn('FAKE', told)


if __name__ == '__main__':
    unittest.main()

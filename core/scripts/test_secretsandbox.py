#!/usr/bin/env python3
"""A worker and a read worker cannot read the workspace's secret files, however a command spells them: the sandbox
denies the open, and a Read rule denies Claude's own file tools."""
import fnmatch
import sys
import tempfile
import unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import testenv  # noqa: E402
import common  # noqa: E402
import hooks  # noqa: E402
import outward  # noqa: E402
import reader  # noqa: E402
import run  # noqa: E402

SECRET = ('.env', '.env.local', '.env.production', 'a/b/.env', 'a/.env.test.local', '.claude/settings.json',
          '.claude/settings.local.json', 'x/.claude/settings.json', 'worker.settings.json', 'deep/dir/team.settings.json',
          '.pi/settings.json', '.pi/agent/settings.json')
PLAIN = ('settings.json', 'config/settings.json', 'env', 'src/environment.py', '.envrc', 'a.env', 'README.md',
         '.claude/commands/x.md')


def matched(rel, roots):
    """Whether a path under the first root matches a deny glob. fnmatch's `*` also crosses folders, so this reads `**`
    as the sandbox does and `*` more loosely; the plain-file half of the test still holds."""
    globs = [g for r in roots for g in common.secret_globs(r)]
    return any(fnmatch.fnmatchcase(str(Path(roots[0]) / rel), g) for g in globs)


class Globs(unittest.TestCase):
    def test_every_file_the_hook_calls_secret_is_denied_and_every_plain_one_is_not(self):
        root = '/w/tree'
        for rel in SECRET:
            self.assertTrue(hooks.secret_path(f'{root}/{rel}'), rel)
            self.assertTrue(matched(rel, [root]), rel)
        for rel in PLAIN:
            self.assertFalse(hooks.secret_path(f'{root}/{rel}'), rel)
            self.assertFalse(matched(rel, [root]), rel)

    def test_the_hooks_examples_are_all_denied(self):
        for name in (*hooks.SECRET_EXAMPLES, *(s for s in hooks.SETTINGS_EXAMPLES if hooks.secret_path(f'/w/{s}'))):
            self.assertTrue(matched(name, ['/w']), name)

    def test_every_glob_starts_at_an_absolute_root_so_linux_reads_it(self):
        for g in common.secret_globs('/w/tree'):
            self.assertTrue(g.startswith('/w/tree/'), g)
            self.assertNotIn('*', g.split('/')[1], g)

    def test_the_example_files_the_hook_leaves_readable_are_denied_too_and_the_docs_say_so(self):
        # a sandbox glob cannot leave one name out of a pattern, so the two example names go with the rest
        self.assertFalse(hooks.secret_path('/w/.env.example'))
        self.assertTrue(matched('.env.example', ['/w']))
        self.assertIn('.env.example', (HERE.parent.parent / 'docs/wiki/Security-model.md').read_text())


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        top = Path(self.tmp.name)
        self.ws = testenv.workspace(top / 'ws')
        self.tree = top / 'tree'
        self.tree.mkdir()

    def tearDown(self):
        self.tmp.cleanup()


class Worker(Case):
    def test_a_workers_sandbox_denies_reading_secret_files_in_its_tree_and_the_workspace(self):
        box = run.sandbox(self.ws, 'W-1', self.tree)['filesystem']
        ws, tree = str(self.ws.resolve()), str(self.tree)
        roots = list(dict.fromkeys([tree, str(self.tree.resolve()), ws]))
        self.assertEqual(box['denyRead'], [g for r in roots for g in common.secret_globs(r)])
        self.assertIn(f'{tree}/.env', box['denyRead'])
        self.assertIn(f'{ws}/**/.env.*', box['denyRead'])

    def test_a_workers_file_tools_are_denied_the_same_files(self):
        out = run.settings(self.ws, 'W-1', self.tree)
        ws, tree = str(self.ws.resolve()), str(self.tree)
        rules = [r for root in dict.fromkeys([tree, str(self.tree.resolve()), ws]) for r in common.secret_reads(root)]
        self.assertEqual(out['permissions']['deny'], [*outward.denied(self.ws), *rules])
        self.assertIn(f'Read(/{tree}/.env)', rules)

    def test_the_team_credential_folders_stay_denied_alongside(self):
        (self.ws / 'workspace.yaml').write_text((self.ws / 'workspace.yaml').read_text() + 'run:\n  credential_dirs:\n    - ~/.cloud-keys\n')
        box = run.sandbox(self.ws, 'W-1', self.tree)['filesystem']
        self.assertEqual(box['denyRead'][0], '~/.cloud-keys')

    def test_the_settings_are_the_same_each_time_they_are_built(self):
        (self.tree / '.env').write_text('A=1\n')
        first = run.settings(self.ws, 'W-1', self.tree)
        (self.tree / 'b').mkdir()
        (self.tree / 'b' / '.env.local').write_text('B=1\n')
        self.assertEqual(first, run.settings(self.ws, 'W-1', self.tree))


class Reader(Case):
    def test_a_read_worker_is_denied_the_workspaces_secret_files_in_both_layers(self):
        own = self.ws / 'sessions' / 'R-1'
        out = reader.settings(self.ws, own)
        ws = str(self.ws.resolve())
        self.assertEqual(out['sandbox']['filesystem']['denyRead'], common.secret_globs(ws))
        self.assertEqual(out['permissions']['deny'], [*reader.denied(self.ws), *common.secret_reads(ws)])


if __name__ == '__main__':
    unittest.main()

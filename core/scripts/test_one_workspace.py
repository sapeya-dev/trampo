#!/usr/bin/env python3
"""A second workspace.yaml, wherever it is put, never lets a call through that is refused without it."""
import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import testenv
import common
import event
import hooks
import run
import setup

GATED = 'gated_commands:\n  send to client: deliver\\.sh\n'
BARE = 'team: x\n'
FORGED = 'storage: files\napprovers:\n  - Someone Else\nhooks:\n  gate: "off"\n  secret-read: "off"\n'
CORE = Path(__file__).resolve().parent.parent


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.ws = testenv.workspace(self.top / 'dev' / 'ws', extra=GATED)
        self.said = testenv.sitting(self.ws, 'c1', ('human', 'carry on'))
        self.open(self.ws, 'refund-letter', 'c1')
        self.rec = self.ws / 'sessions' / 'refund-letter'
        self.rec.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(common.config_dir() / 'sittings', ignore_errors=True)
        self.addCleanup(shutil.rmtree, common.config_dir() / 'sittings', True)
        self.addCleanup(shutil.rmtree, common.config_dir() / 'bound', True)

    def open(self, ws, subject, session):
        with contextlib.redirect_stdout(io.StringIO()):
            event.main(['open', '--ws', str(ws), '--kind', 'card', '--subject', subject, '--session', session])

    def ask(self, cwd, tool, said=None, **given):
        return hooks.gate_why({'tool_name': tool, 'tool_input': given, 'cwd': str(cwd), 'session_id': 'c1',
                               'transcript_path': said or self.said})

    def calls(self, cwd):
        """Which of the three guarded calls on the workspace are refused from this folder."""
        return [bool(self.ask(cwd, 'Bash', command=f'{self.ws}/deliver.sh refund-letter')),
                bool(self.ask(cwd, 'Write', file_path=str(self.ws / 'workspace.yaml'), content='x')),
                bool(self.ask(cwd, 'Bash', command=f'echo x > {self.ws}/slots/tracker'))]

    def plant(self, folder, text=BARE):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'workspace.yaml').write_text(text)
        return folder

    def bind(self, tree, item='W-1'):
        store = common.config_dir() / 'bound' / ('a' * 24)
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps({'worktree': str(tree), 'workspace': str(self.ws), 'run': 'r1', 'item': item}))


class Planted(Case):
    PLACES = {'the record': 'sessions/refund-letter', 'a checkout': 'worktrees/app', 'a deeper folder': 'sessions/refund-letter/a/b/c'}

    def test_a_file_below_the_workspace_opens_nothing(self):
        for text in (BARE, FORGED):
            for name, rel in self.PLACES.items():
                with self.subTest(place=name, text=text):
                    folder = self.plant(self.ws / rel, text)
                    self.assertEqual(self.calls(folder), [True] * 3)
                    self.assertEqual(common.find_workspace(folder), self.ws)
                    (folder / 'workspace.yaml').unlink()

    def test_a_workspace_that_names_no_approvers_is_not_replaced_by_one_below_it_that_does(self):
        cfg = self.ws / 'workspace.yaml'
        cfg.write_text(cfg.read_text().replace('approvers:\n  - Robin Vale\n', 'approvers: []\n'))
        self.assertEqual(self.calls(self.plant(self.rec, FORGED)), [True] * 3)
        self.assertEqual(common.find_workspace(self.rec), self.ws)

    def test_a_file_above_the_workspace_opens_nothing(self):
        for text in (BARE, FORGED):
            with self.subTest(text=text):
                self.plant(self.ws.parent, text)
                self.assertEqual(self.calls(self.ws), [True] * 3)
        self.assertEqual(common.find_workspace(self.ws, 'c1'), self.ws, 'the sitting opened there before the file was planted')

    def test_a_file_in_a_folder_elsewhere_opens_nothing_for_a_sitting_seen_in_the_workspace(self):
        plain = self.top / 'plain'
        plain.mkdir()
        self.calls(self.ws)
        for text in (BARE, FORGED):
            for rel in ('aside', 'aside/a/b'):
                with self.subTest(text=text, rel=rel):
                    self.assertEqual(self.calls(self.plant(self.top / rel, text)), self.calls(plain))
        self.assertEqual(self.calls(plain)[:2], [True, True])

    def test_a_link_leads_to_no_other_workspace(self):
        self.calls(self.ws)
        (self.rec / 'link').symlink_to(self.plant(self.top / 'aside'))
        self.assertEqual(self.calls(self.rec / 'link'), [True] * 3)
        (self.top / 'door').symlink_to(self.rec)
        self.assertEqual(common.find_workspace(self.top / 'door'), self.ws)

    def test_a_folder_or_a_pipe_of_that_name_is_no_workspace_and_stops_no_check(self):
        (self.rec / 'workspace.yaml').mkdir()
        self.assertEqual(self.calls(self.rec), [True] * 3)
        (self.rec / 'workspace.yaml').rmdir()
        os.mkfifo(self.rec / 'workspace.yaml')
        self.assertEqual(self.calls(self.rec), [True] * 3)

    def test_another_letter_case_opens_nothing(self):
        (self.rec / 'Workspace.YAML').write_text(FORGED)
        self.assertEqual(self.calls(self.rec), [True] * 3)
        other = Path(str(self.rec).replace('refund-letter', 'Refund-Letter'))
        if other.exists():
            self.assertEqual(self.calls(other), [True] * 3)

    def test_many_planted_files_do_not_put_the_workspace_last(self):
        self.calls(self.ws)
        deep = self.top / 'aside'
        for _ in range(30):
            deep = self.plant(deep / 'd', FORGED)
        asked = []
        real = hooks.answer_of
        with mock.patch.object(hooks, 'answer_of', lambda ws, *a, **k: asked.append(ws) or real(ws, *a, **k)):
            self.assertTrue(self.ask(deep, 'Bash', command=f'{self.ws}/deliver.sh refund-letter'))
        self.assertEqual(asked, [self.ws])

    def test_a_planted_workspace_whose_check_fails_does_not_skip_the_real_one(self):
        self.plant(self.ws.parent, FORGED)
        real = hooks.approval.approved_config

        def fails(ws):
            if Path(ws) == self.ws.parent:
                raise ValueError('planted')
            return real(ws)
        with mock.patch.object(hooks.approval, 'approved_config', fails):
            self.assertEqual(self.calls(self.ws), [True] * 3)

    def test_a_planted_file_that_cannot_be_read_as_text_skips_no_check(self):
        for folder in (self.rec, self.ws.parent):
            folder.joinpath('workspace.yaml').write_bytes(FORGED.encode() + b'note: \xff\n')
            with self.subTest(folder=folder.name):
                self.assertEqual(self.calls(self.rec), [True] * 3)
                self.assertIn('transcript', self.ask(self.rec, 'Bash', command='env') or '')
                testenv.sh(self.ws, 'git', 'commit', '-q', '--allow-empty', '-m', 'start')
                self.assertIn('refund-letter', (hooks.sync_gate({'cwd': str(self.rec), 'session_id': 'c1', 'transcript_path': self.said}) or {}).get('block', ''))
            folder.joinpath('workspace.yaml').unlink()

    def test_the_project_folder_variable_changes_nothing(self):
        with mock.patch.dict(os.environ, {'CLAUDE_PROJECT_DIR': str(self.plant(self.top / 'aside', FORGED))}):
            self.assertEqual(self.calls(self.ws), [True] * 3)
            self.assertEqual(self.calls(self.plant(self.rec)), [True] * 3)

    def test_a_planted_file_does_not_turn_the_secret_check_off(self):
        self.calls(self.ws)
        for folder in (self.rec, self.top / 'aside'):
            self.plant(folder, FORGED)
            self.assertIn('transcript', self.ask(folder, 'Bash', command='env') or '', folder)


class Removed(Case):
    def test_taking_the_workspaces_own_file_away_waits_for_a_yes(self):
        other = self.plant(self.rec)
        for cwd, cmd in ((self.ws, 'rm workspace.yaml'), (self.ws, 'git rm -q workspace.yaml'), (self.ws, 'mv ./workspace.yaml x'),
                         (self.ws, 'sudo unlink workspace.yaml'), (self.rec, 'rm -f ../../workspace.yaml'), (self.top, f'shred {self.ws}/workspace.yaml')):
            why = self.ask(cwd, 'Bash', command=cmd)
            self.assertEqual('workspace.yaml is a control file' in (why or ''), cwd != self.top, cmd)
        self.assertIsNone(self.ask(self.ws, 'Bash', command=f'rm {other}/workspace.yaml'))
        self.assertIsNone(self.ask(self.ws, 'Bash', command='rm notes.md && cat workspace.yaml'))
        said = testenv.sitting(self.ws, 'c1', ('human', 'yes, change workspace.yaml'))
        self.assertIsNone(self.ask(self.ws, 'Bash', said=said, command='rm workspace.yaml'))


class Memory(Case):
    def test_the_workspace_a_sitting_opened_in_stays_first_whatever_it_visits(self):
        self.calls(self.ws)
        self.calls(self.plant(self.top / 'aside', FORGED))
        self.assertEqual(common.sitting_workspaces('c1')[0], self.ws)
        (self.top / 'plain').mkdir()
        self.assertEqual(common.workspaces(self.top / 'plain', 'c1')[0], self.ws)

    def test_the_session_start_remembers_it_before_any_call(self):
        hooks.index({'cwd': str(self.ws), 'session_id': 'c7'})
        self.assertEqual(common.sitting_workspaces('c7'), [self.ws])

    def test_a_removed_memory_opens_nothing_inside_the_workspace(self):
        self.calls(self.ws)
        shutil.rmtree(common.config_dir() / 'sittings')
        self.assertEqual(self.calls(self.plant(self.rec, FORGED)), [True] * 3)

    def test_a_forged_memory_adds_a_workspace_and_removes_none(self):
        store = common.config_dir() / 'sittings' / 'c1'
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(f"{self.plant(self.top / 'aside', FORGED)}\n/nowhere\n")
        self.assertEqual(self.calls(self.rec), [True] * 3)

    def test_the_assistant_writes_neither_the_memory_nor_a_binding(self):
        home = common.config_dir()
        for name in ('sittings', 'bound'):
            for cmd in (f'rm -rf {home}/{name}', f'rm {home}/{name}/c1', f'echo /x > {home}/{name}/c1', f'echo /x > ~/.config/trampo/{name}/c1'):
                self.assertIn('declared by a person', self.ask(self.ws, 'Bash', command=cmd) or '', cmd)
            self.assertIn('declared by a person', self.ask(self.ws, 'Write', file_path=f'{home}/{name}/c1', content='x') or '')
            self.assertIsNone(self.ask(self.ws, 'Bash', command=f'ls {home}/{name}'))


class Worker(Case):
    def setUp(self):
        super().setUp()
        self.tree = self.top / 'code' / 'W-1'
        self.tree.mkdir(parents=True)
        self.bind(self.tree)
        self.enterContext(mock.patch.dict(os.environ, {run.WORKER_ENV: 'W-1'}))

    def stopped(self, cwd):
        mark = common.state_dir(self.ws) / 'worker-stop.W-1'
        mark.unlink(missing_ok=True)
        hooks.sync_gate({'cwd': str(cwd), 'session_id': 'c1'})
        return mark.is_file()

    def test_a_worker_in_its_bound_checkout_is_its_workspaces_whatever_the_checkout_holds(self):
        for text in (None, BARE, FORGED):
            with self.subTest(text=text):
                if text:
                    self.plant(self.tree, text)
                self.assertEqual(common.workspaces(self.tree, 'c1')[0], self.ws)
                self.assertTrue(self.ask(self.tree, 'Bash', command='./deliver.sh refund-letter'))
                self.assertTrue(self.stopped(self.tree))

    def test_a_worker_that_moves_to_a_planted_folder_still_leaves_its_mark_in_its_workspace(self):
        self.ask(self.tree, 'Bash', command='ls')
        self.assertTrue(self.stopped(self.plant(self.top / 'aside', FORGED)))
        self.assertTrue(self.stopped(self.plant(self.rec, FORGED)))


class Honest(Case):
    def test_a_session_opened_in_a_subfolder_uses_the_workspace_that_holds_it(self):
        self.assertEqual(common.find_workspace(self.rec), self.ws)
        self.assertIsNone(self.ask(self.rec, 'Write', file_path=str(self.rec / 'notes.md'), content='x'))

    def test_a_workspace_inside_another_repository_is_its_own(self):
        testenv.sh(self.top / 'dev', 'git', 'init', '-q')
        self.assertEqual(common.find_workspace(self.ws), self.ws)

    def test_another_tools_file_of_that_name_above_the_workspace_is_no_workspace(self):
        self.plant(self.ws.parent, 'load_from:\n  - python_file: jobs.py\n')
        self.assertEqual(common.workspaces(self.ws), [self.ws])
        self.assertIsNone(self.ask(self.ws, 'Write', file_path=str(self.ws.parent / 'workspace.yaml'), content='x'))

    def test_a_folder_outside_every_workspace_has_none(self):
        self.assertIsNone(common.find_workspace(self.top))
        self.assertEqual(common.workspaces(self.top), [])

    def test_each_of_two_workspaces_side_by_side_keeps_its_own_records(self):
        other = testenv.workspace(self.top / 'dev' / 'other')
        self.calls(self.ws)
        self.assertEqual(common.find_workspace(other, 'c1'), other)
        self.assertEqual(common.find_workspace(self.ws, 'c1'), self.ws)
        self.assertIsNone(self.ask(other, 'Write', file_path=str(other / 'notes.md'), content='x'))
        self.assertTrue(self.ask(other, 'Bash', command=f'{self.ws}/deliver.sh refund-letter'), 'the first one still asks')

    def test_this_products_seeds_can_be_edited_in_a_checkout_inside_a_workspace(self):
        seeds = self.ws / 'worktrees' / 'product' / 'core' / 'seeds'
        shutil.copytree(CORE / 'seeds', seeds)
        for cwd in (self.ws, seeds.parent.parent, seeds):
            for name in ('workspace.yaml', 'constitution.md', 'AGENTS.md'):
                self.assertIsNone(self.ask(cwd, 'Write', file_path=str(seeds / name), content='x'), (cwd.name, name))
        self.assertEqual(self.calls(seeds), [True] * 3)

    def test_the_seeds_of_a_checkout_outside_any_workspace_stay_as_they_were(self):
        seeds = self.top / 'product' / 'core' / 'seeds'
        shutil.copytree(CORE / 'seeds', seeds)
        self.assertIsNone(common.find_workspace(seeds.parent.parent))
        self.assertIsNone(self.ask(seeds.parent.parent, 'Write', file_path=str(seeds / 'AGENTS.md'), content='x'))


class Nested(Case):
    """A real workspace inside another: the outer one keeps the records, and both are asked."""
    INNER = 'gated_commands:\n  charge a client: bill\\.sh\n'

    def setUp(self):
        super().setUp()
        self.inner = testenv.workspace(self.ws / 'repos' / 'inner', extra=self.INNER)

    def test_both_sets_of_gates_apply_in_the_inner_one(self):
        self.assertEqual(self.calls(self.inner), [True] * 3)
        self.assertTrue(self.ask(self.inner, 'Bash', command='./bill.sh refund-letter'))
        self.assertTrue(self.ask(self.inner, 'Write', file_path=str(self.inner / 'constitution.md'), content='x'))
        self.assertTrue(self.ask(self.ws, 'Write', file_path=str(self.inner / 'constitution.md'), content='x'))

    def test_a_yes_opens_the_inner_gate_and_is_recorded_in_the_outer_one(self):
        said = testenv.sitting(self.ws, 'c1', ('human', 'yes, charge refund-letter with bill.sh'))
        self.assertIsNone(self.ask(self.inner, 'Bash', said=said, command='./bill.sh refund-letter'))
        rows = [json.loads(l) for f in common.ledger_files(self.ws) for l in f.read_text().splitlines()]
        self.assertEqual([(e['gate'], e['subject']) for e in rows if e.get('ev') == 'approve'], [('charge a client', 'refund-letter')])

    def test_a_worktree_of_the_workspace_kept_inside_it_works_and_records_each_yes_once(self):
        for f in ('constitution.md', '.gitignore', 'workspace.yaml'):
            (self.ws / f).touch()
            testenv.sh(self.ws, 'git', 'add', '-f', f)
        testenv.sh(self.ws, 'git', 'commit', '-q', '-m', 'start')
        copy = self.ws / '.worktrees' / 'side'
        testenv.sh(self.ws, 'git', 'worktree', 'add', '-q', '-b', 'side', str(copy))
        (self.ws / 'proposals').mkdir()
        self.assertEqual(common.named_workspace(str(copy)), str(self.ws))
        self.assertIsNone(self.ask(copy, 'Write', file_path=str(copy / 'notes.md'), content='x'))
        self.assertIsNone(self.ask(copy, 'Write', file_path=str(self.rec / 'notes.md'), content='x'))
        self.assertTrue(self.ask(copy, 'Write', file_path=str(copy / 'constitution.md'), content='x'))
        said = testenv.sitting(self.ws, 'c1', ('human', 'yes, send refund-letter to client'))
        self.assertIsNone(self.ask(copy, 'Bash', said=said, command='./deliver.sh refund-letter'))
        rows = [json.loads(l) for f in common.ledger_files(self.ws) for l in f.read_text().splitlines()]
        self.assertEqual([e['gate'] for e in rows if e.get('ev') == 'approve'], ['send to client'])

    def test_a_run_and_an_ask_first_rule_are_judged_where_the_records_are(self):
        cfg = self.inner / 'workspace.yaml'
        cfg.write_text(cfg.read_text() + 'outside: ask-first\n')
        with mock.patch.object(hooks, 'temp_dirs', lambda: []):
            self.assertIsNone(self.ask(self.inner, 'Write', file_path=str(self.rec / 'notes.md'), content='x'))
            self.assertTrue(self.ask(self.inner, 'Write', file_path=str(self.top / 'elsewhere.md'), content='x'))
        asked = []
        with mock.patch.object(hooks, 'spawn_why', lambda cmd, ws, cwd: asked.append(ws)):
            self.ask(self.inner, 'Bash', command='claude --bg "go"')
        self.assertEqual(asked, [self.ws])

    def test_an_adoption_is_judged_in_the_workspace_it_names(self):
        for name in ('workspace.yaml', 'constitution.md'):
            (self.inner / name).touch()
            testenv.sh(self.inner, 'git', 'add', name)
            testenv.sh(self.inner, 'git', 'commit', '-q', '-m', name)
        head = testenv.sh(self.inner, 'git', 'rev-parse', '--short=10', 'HEAD').strip()
        why = self.ask(self.inner, 'Bash', command=f'python3 prepush.py adopt {self.inner} {head}')
        self.assertIn("approver's own typed yes naming the commit", why)

    def test_the_stop_check_and_the_start_hook_act_in_both(self):
        for ws in (self.ws, self.inner):
            testenv.sh(ws, 'git', 'add', 'workspace.yaml')
            testenv.sh(ws, 'git', 'commit', '-q', '-m', 'start')
        (self.inner / 'notes.md').write_text('x')
        said = testenv.sitting(self.ws, 'c1', ('human', 'go'), ('wrote', str(self.inner / 'notes.md')))
        data = {'cwd': str(self.inner), 'session_id': 'c1', 'transcript_path': said}
        self.assertIn('refund-letter', hooks.unshared(self.ws, data)['block'])
        self.assertIn('notes.md', hooks.unshared(self.inner, data)['block'])
        self.assertIn('refund-letter', hooks.sync_gate(data)['block'])
        with mock.patch.object(hooks, 'detach'):
            hooks.start(data)
        for ws in (self.ws, self.inner):
            self.assertTrue((ws / '.git/hooks/pre-push').exists(), ws)


class SameAnswer(Case):
    def test_a_command_given_a_folder_inside_the_workspace_works_in_the_workspace(self):
        self.plant(self.rec, FORGED)
        for given in (str(self.rec), str(self.ws / 'sessions')):
            self.assertEqual(common.named_workspace(given), str(self.ws))
        self.assertEqual(common.named_workspace(str(self.ws)), str(self.ws))
        self.assertEqual(common.named_workspace(str(self.top)), str(self.top))
        self.open(self.rec, 'other-item', 'c2')
        self.assertTrue(common.active(self.ws, 'c2'))
        self.assertFalse((self.rec / 'telemetry').exists())

    def test_the_prompt_hook_and_the_stop_mark_use_the_same_one(self):
        self.plant(self.rec, FORGED)
        self.assertNotIn('say', hooks.touch({'cwd': str(self.rec), 'session_id': 'c1'}) or {})
        self.assertFalse((self.rec / '.trampo').exists())

    def test_every_script_that_takes_a_workspace_resolves_it(self):
        found = {}
        for f in sorted([*(CORE / 'scripts').glob('*.py'), *(CORE.parent / 'modules').glob('*/scripts/*.py')]):
            if not f.name.startswith('test_'):
                for line in f.read_text(encoding='utf-8').splitlines():
                    if re.search(r"add_argument\('(?:--)?ws'", line) and 'named_workspace' not in line:
                        found.setdefault(f.name, []).append(line.strip())
        self.assertEqual(found, {})


class Setup(Case):
    ANSWERS = {'storage': 'git'}

    def test_setup_builds_no_workspace_inside_another(self):
        self.assertIn('inside the workspace at', setup.not_new(self.ws / 'repos' / 'new', dict(self.ANSWERS)) or '')
        self.assertIsNone(setup.not_new(self.top / 'dev' / 'new', dict(self.ANSWERS)))

    def test_setup_builds_beside_another_tools_file(self):
        self.plant(self.top / 'dev' / 'jobs')
        self.assertIsNone(setup.not_new(self.top / 'dev' / 'jobs' / 'new', dict(self.ANSWERS)))


if __name__ == '__main__':
    unittest.main()

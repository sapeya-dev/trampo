#!/usr/bin/env python3
"""Removing a control file, or moving it away, waits for the same yes as writing it (issue #215)."""
import os
import random
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import testenv  # noqa: E402
import approval  # noqa: E402
import hooks  # noqa: E402
import test_approval  # noqa: E402


class Removals(test_approval.Case):
    BY_NAME = ('rm {f}', 'rm -f -- {f}', 'rm notes/a.md {f}', 'unlink {f}', '/bin/rm "{f}"', 'git rm {f}', 'git rm -qf -- {f}', 'mv {f} old', 'mv notes/a.md {f} code', 'mv -t code {f}',
               'mv --target-directory=code {f}', 'git mv {f} old', 'git -C code rm ../{f}', 'git -c a=b rm {f}', 'sudo rm {f}', 'ls | xargs rm {f}', 'true; ( rm {f} )', 'if true; then rm {f}; fi',
               'rm ./{f}', 'rm code/../{f}', 'rm WS/{f}', 'rm /WS/{f}', 'cd code && rm ../{f}', "bash -c 'rm {f}'", "cd code; bash -c 'cd WS && rm {f}'", 'cd nope; rm {f}', 'cd code && cd WS && rm {f}')
    FILES = (('constitution.md', 'constitution.md'), ('workspace.yaml', 'workspace.yaml'), ('AGENTS.md', 'AGENTS.md'), ('slots/tracker', 'slots/'), ('memory/shared/grants.md', 'grants.md'),
             ('.claude/skills/tidy-up/SKILL.md', 'skills/tidy-up'))
    FOLDERS = (('rm -r slots', 'slots/'), ('rm -rf slots/', 'slots/'), ('rmdir slots', 'slots/'), ('git rm -r slots', 'slots/'), ('mv slots old', 'slots/'), ('git mv slots old', 'slots/'),
               ('rm -r memory', 'grants.md'), ('rm -r memory/shared', 'grants.md'), ('rm -r .claude/skills', 'skills/tidy-up'), ('mv .claude/skills/tidy-up /tmp/x', 'skills/tidy-up'), ('rm -r agents', 'agents/'), ('cd slots && git rm -r .', 'slots/'), ('cd slots && git rm -r ./', 'slots/'), ('git -C slots rm -r .', 'slots/'), ('cd slots && rm -rf ../slots/.', 'slots/'),
               ('cd code && rm -r ../slots', 'slots/'), ('cd memory && git rm -r .', 'grants.md'), ('cd slots/sub && git rm -r ..', 'slots/'), ('git rm -r s*/../slots/.', 'slots/'),
               ('rm .claude/settings.json', '.claude/settings.json'))
    PATTERNS = (('rm const*', 'constitution.md'), ('rm ./[c]onstitution.??', 'constitution.md'), ('rm *.yaml', 'workspace.yaml'), ('rm -r s*', 'slots/'), ('rm slots/*', 'slots/'), ('rm */tracker', 'slots/'),
                ('mv WS/*.yaml /tmp', 'workspace.yaml'), ('cd code && rm ../w*.yaml', 'workspace.yaml'), ('rm mem*/*/gr*', 'grants.md'), ('rm mem*//shared/./gr*', 'grants.md'), ('rm ../w*/constitution.md', 'constitution.md'),
                ('git rm "work*"', 'workspace.yaml'), ('rm [^z]onst*', 'constitution.md'), ('rm [!z]onst*', 'constitution.md'), ('rm const' + '*' * 300, 'more than one control file'))
    PASSES = ('rm notes/a.md', 'rm -rf node_modules', 'rm -rf code/node_modules', 'mv draft.md notes/', 'git rm notes/a.md', 'git rm --cached notes/a.md', 'git rm --cached constitution.md', 'git rm -n constitution.md',
              'rm code/constitution.md', 'rm -r code/slots', 'cd code && rm constitution.md', 'cd code && rm -r slots', 'cd code; git rm -r slots', '(cd code; rm -r *)', 'rm -rf code', 'git -C code rm constitution.md',
              'rm *.log', 'rm -f */*.log', 'rm -rf */node_modules', 'rm slots/*.bak', 'rm slots/gone', 'rm notes/*', 'rm -r BESIDE/slots', 'rm BESIDE/*.md', 'cd BESIDE && rm -r slots constitution.md', 'rm -r sessions', 'rm slots-old', 'cd code && git rm -r .', 'cd code && git rm -r ./', 'cd code/slots && git rm -r .', 'git rm -r --cached .', 'rm -f ""', 'rm [^c]onst*', 'rm -rf BESIDE/.',
              'mv notes/a.md notes/b.md', 'cat constitution.md', 'cp constitution.md /tmp/a', 'ls slots', 'echo rm constitution.md', "git commit -m 'rm constitution.md'", "grep -rn 'rm slots' notes",
              "cat > notes/b.md <<'EOF'\nrm constitution.md\nEOF", 'rm', 'mv notes/a.md', 'cd "$X" && rm constitution.md', 'cd nope && rm constitution.md', 'unlink "$(ls)"')

    def setUp(self):
        super().setUp()
        self.beside = Path(self.tmp.name) / 'shop'
        for rel in ('AGENTS.md', 'constitution.md', 'draft.md', 'notes/a.md', 'notes/a.log', 'slots/tracker', 'slots/sub/x', 'agents/a.yaml', 'memory/shared/grants.md', 'memory/note.md', '.claude/settings.json',
                    '.claude/skills/tidy-up/SKILL.md', 'code/constitution.md', 'code/slots/x', 'sessions/x', 'slots-old', 'node_modules/a.js', '../shop/constitution.md', '../shop/slots/x'):
            self.put(rel, 'x')

    def said(self, cmd, *yes, **kw):
        return self.bash(cmd.replace('WS', str(self.ws)).replace('BESIDE', str(self.beside)), *yes, **kw) or 'passed'

    def asked(self, cmd, label, **kw):
        with self.subTest(cmd):
            self.assertIn(f"{label} is a control file (it decides what the assistant may do). It changes on an approver's yes naming {label}", self.said(cmd, **kw))

    def test_each_control_file_is_asked_about_by_name(self):
        for f, label in self.FILES:
            for cmd in self.BY_NAME:
                self.asked(cmd.replace('{f}', f), label)

    def test_a_folder_or_a_pattern_that_takes_one_along_is_asked_about_too(self):
        for cmd, label in self.FOLDERS + self.PATTERNS[:-1]:
            self.asked(cmd, label)
        self.assertIn(self.PATTERNS[-1][1], self.said(self.PATTERNS[-1][0]))

    def test_two_control_files_go_one_command_at_a_time(self):
        for cmd in ('rm -rf *', 'git rm -r .', 'cd code && git rm -r ..', 'rm -r .claude', 'rm constitution.md workspace.yaml', 'mv constitution.md slots/'):
            with self.subTest(cmd):
                self.assertIn('more than one control file', self.said(cmd))

    def test_what_is_no_control_file_passes(self):
        for cmd in self.PASSES:
            with self.subTest(cmd):
                self.assertEqual(self.said(cmd), 'passed')

    def test_the_yes_for_writing_it_opens_it_and_another_does_not(self):
        for cmd, label in (('rm constitution.md', 'constitution.md'), ('rm -r slots', 'slots/'), ('mv work*.yaml old', 'workspace.yaml'), ('rm AGENTS.md', 'AGENTS.md')):
            with self.subTest(cmd):
                self.assertIn('needs a yes', self.said(cmd, ('human', approval.shortest_yes('grants.md'))))
                self.assertEqual(self.said(cmd, ('human', approval.shortest_yes(label))), 'passed')

    def test_a_link_goes_alone_and_a_file_reached_through_one_does_not(self):
        (self.ws / 'to-file').symlink_to('constitution.md')
        (self.ws / 'to-slots').symlink_to('slots')
        for cmd in ('rm to-file', 'rm to-slots'):
            self.assertEqual(self.said(cmd), 'passed', cmd)
        self.asked('rm to-slots/tracker', 'slots/')
        self.asked('rm to-slots/tr*', 'slots/')

    def test_a_control_folder_that_is_a_link_out_of_the_workspace_is_still_one(self):
        outside = Path(self.tmp.name) / 'outside'
        outside.mkdir()
        for name in ('slots', '.claude', 'memory'):
            (self.ws / name).rename(outside / name)
            (self.ws / name).symlink_to(outside / name)
        for cmd, label in (('rm slots/tracker', 'slots/'), ('rm slots/t*', 'slots/'), ('rm */tracker', 'slots/'), ('cd slots && rm tracker', 'slots/'), ('cd slots && git rm -r .', 'slots/'), ('rm slots/sub/x', 'slots/'),
                           ('rm WS/slots/tracker', 'slots/'), ('rm slots', 'slots/'), ('rm .claude/settings.json', '.claude/settings.json'), ('rm -r .claude/skills/tidy-up', 'skills/tidy-up'), ('rm -r memory/shared', 'grants.md')):
            self.asked(cmd, label)
        self.assertEqual(self.said('rm memory/note.md'), 'passed')

    @unittest.skipIf(os.geteuid() == 0, 'root reads every folder')
    def test_a_folder_that_cant_be_read_costs_only_its_own_names(self):
        shut = (('.claude/skills', 0o000), ('slots', 0o300), ('agents', 0o000))
        try:
            for folder, mode in shut:
                (self.ws / folder).chmod(mode)
            for cmd, label in (('rm constitution.md', 'constitution.md'), ('rm const*', 'constitution.md'), ('rm slots/tracker', 'slots/'), ('rm -r slots', 'slots/'), ('rm .claude/settings.json', '.claude/settings.json')):
                self.asked(cmd, label)
        finally:
            for folder, _ in shut:
                (self.ws / folder).chmod(0o700)

    def test_another_checkout_of_the_workspace_counts_and_a_worktree_of_a_code_repository_does_not(self):
        testenv.sh(self.ws, 'git', 'add', 'workspace.yaml', 'constitution.md', 'notes/a.md')
        testenv.sh(self.ws, 'git', 'commit', '-q', '-m', 'w')
        testenv.sh(self.beside, 'git', 'init', '-q')
        testenv.sh(self.beside, 'git', '-c', 'user.name=Robin Vale', '-c', 'user.email=test@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'w')
        trees = [Path(self.tmp.name) / name for name in ('tree', 'code-tree')]
        for repo, tree in zip((self.ws, self.beside), trees):
            testenv.sh(repo, 'git', 'worktree', 'add', '-q', str(tree), '-b', 'side')
        (trees[1] / 'constitution.md').write_text('x')
        self.asked('rm constitution.md', 'constitution.md', cwd=trees[0])
        self.asked(f'rm {trees[0]}/constitution.md', 'constitution.md')
        for cmd, cwd in (('rm notes/a.md', trees[0]), (f'rm -rf {trees[0]}', self.ws), ('rm constitution.md', trees[1]), ('rm *', trees[1])):
            self.assertEqual(self.said(cmd, cwd=cwd), 'passed', cmd)

    def test_nothing_refused_without_this_check_passes_with_it(self):
        pick = random.Random(215)
        names = ('constitution.md', 'slots', 'slots/tracker', 'slots/gone', 'work*', '*', '*/x', '.claude', 'notes/a.md', 'nope', 'WS/AGENTS.md', '"a b"', '"slots/[t]racker"', '$X/slots', "$'\\0'")
        verbs = ('rm X', 'rm -rf X X', 'mv X X', 'git rm X', 'git mv X X', 'unlink X', 'cp X X', 'echo a > X', 'cd X', 'cd code', 'cd ..', 'cd nope', 'cat X', 'tee X')
        forms = ('Y', 'Y', '( Y )', '{ Y; }', "sh -c 'Y'", 'if Y; then Y; fi')

        def fill(text, mark, of):
            return ''.join(pick.choice(of) if ch == mark else ch for ch in text)
        for _ in range(300):
            cmd = ''.join(fill(fill(pick.choice(forms), 'Y', verbs), 'X', names) + pick.choice(('; ', ' && ', ' || ', '\n')) for _ in range(pick.randint(1, 4))) + 'true'
            with mock.patch.object(hooks, 'removed_controls', lambda *a: set()):
                before = self.said(cmd)
            if before != 'passed':
                with self.subTest(cmd):
                    self.assertNotEqual(self.said(cmd), 'passed')

    def test_a_check_that_fails_leaves_the_write_check_standing(self):
        with mock.patch.object(hooks, 'removed_controls', side_effect=ValueError):
            self.asked('echo a > constitution.md', 'constitution.md')

    def test_a_very_long_pattern_does_not_hide_the_write_before_it(self):
        for word in ('[' * 30_000, '[^' * 30_000, '*a' * 30_000, '[a]' * 30_000, 's*/' + '[' * 30_000):
            with self.subTest(word[:8]):
                began = time.process_time()
                self.assertIn('control file', self.said('echo a > constitution.md; rm ' + word))
                self.assertLess(time.process_time() - began, 5)

    def test_a_long_removal_is_read_in_time_and_no_other_folder_is_listed(self):
        (self.ws / 'many').mkdir()
        size = 200_000
        shapes = {'names': 'rm ' + ' '.join(f'a{n}' for n in range(size // 7)), 'folders': 'rm ' + ' '.join(f'{n}/x' for n in range(size // 8)), 'patterns': 'rm ' + ' '.join(f'*{n}' for n in range(size // 7)),
                  'deep patterns': 'rm ' + ' '.join(f'*/*{n}' for n in range(size // 9)), 'one word': 'rm ' + 'a/' * (size // 2), 'stars': 'rm ' + '*a' * (size // 2), 'commands': 'rm b;' * (size // 5),
                  'moves': 'cd a;rm b;' * (size // 10), 'listing': 'rm ' + 'many/* ' * (size // 7),
                  'short brackets': 'rm ' + ('[' * 250 + ' ') * (size // 251), 'distinct brackets': 'rm ' + ' '.join('[' * 240 + str(n) for n in range(size // 245)),
                  'short stars': 'rm ' + ' '.join('*t' * 120 + str(n) for n in range(size // 245)), 'bracket parts': 'rm ' + ('[' * 250 + '/') * (size // 251), 'not': 'rm ' + ' '.join(f'[^{n}]z*' for n in range(size // 10))}
        for name, cmd in shapes.items():
            with self.subTest(name), mock.patch.object(os, 'scandir', side_effect=os.scandir) as scanned, mock.patch.object(os, 'listdir', side_effect=os.listdir) as listed:
                began = time.process_time()
                self.assertEqual(hooks.removed_controls(self.ws, cmd, str(self.ws)), set())
                self.assertLess(time.process_time() - began, 5)
                self.assertFalse([c for c in scanned.call_args_list + listed.call_args_list if 'many' in str(c)])


if __name__ == '__main__':
    unittest.main()

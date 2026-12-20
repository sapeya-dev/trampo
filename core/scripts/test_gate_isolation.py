#!/usr/bin/env python3
"""One gate check that raises is skipped alone: the checks after it still run and may refuse (#135)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import testenv  # noqa: E402
import hooks  # noqa: E402
import shellread  # noqa: E402
from test_approval import GATES, SEND, Case  # noqa: E402

# every check gate_why runs before the gated-action check, in its order
BEFORE_GATED = ('secret_why', 'read_only_why', 'declared_why', 'filed', 'gated', 'worker_reach_why', 'agent_launch_why',
                'records_why', 'ledger_why', 'transcripts_why', 'stub_why', 'spawn_why', 'control_why', 'team_copy_why',
                'journal_why', 'adopt_why', 'skip_close_why', 'review_yes_why')
SHELLREAD = ('push_bypass', 'piped_push')


def boom(*_a, **_k):
    raise RuntimeError('a check that breaks')


class OneCheckBreaks(Case):
    extra = GATES + 'outside: ask-first\n'

    def outside_write(self):
        return self.gate('Write', {'file_path': '/usr/local/elsewhere/notes.txt', 'content': 'x'})

    def test_the_gated_action_is_still_refused_when_any_earlier_check_raises(self):
        self.assertIn('needs a yes', self.bash(SEND))
        for name in BEFORE_GATED:
            with self.subTest(check=name), mock.patch.object(hooks, name, boom):
                self.assertIn('needs a yes', self.bash(SEND) or '')
        for name in SHELLREAD:
            with self.subTest(check=name), mock.patch.object(shellread, name, boom):
                self.assertIn('needs a yes', self.bash(SEND) or '')

    def test_a_write_outside_is_still_refused_when_any_earlier_check_raises(self):
        self.assertIn('outside the workspace', self.outside_write())
        for name in (*BEFORE_GATED, 'gated_why'):
            with self.subTest(check=name), mock.patch.object(hooks, name, boom):
                self.assertIn('outside the workspace', self.outside_write() or '')

    def test_a_skipped_check_is_logged_by_name_without_the_call(self):
        with mock.patch.object(hooks, 'control_why', boom):
            self.bash(SEND)
        rows = [json.loads(line) for line in (self.ws / '.trampo/state/hook-log.jsonl').read_text().splitlines()]
        skipped = [r for r in rows if r.get('skipped')]
        self.assertEqual(skipped, [{'ts': skipped[0]['ts'], 'hook': 'gate', 'skipped': 'control_why', 'error': 'RuntimeError'}])
        self.assertNotIn('deliver', json.dumps(skipped))

    def test_a_call_nothing_refuses_still_passes_when_a_check_raises(self):
        with mock.patch.object(hooks, 'records_why', boom):
            self.assertIsNone(self.bash('ls sessions'))

    def test_the_first_refusal_is_the_one_returned(self):
        with mock.patch.object(hooks, 'control_why', boom):
            why = self.bash('echo y > slots/evil; ' + SEND)
        self.assertIn('needs a yes', why)


class ThroughTheEntry(Case):
    """The hook runner's own entry, with one check made to raise in that process."""

    def test_the_gated_action_is_refused_with_exit_2(self):
        data = {'session_id': 'c1', 'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'tool_input': {'command': SEND},
                'cwd': str(self.ws), 'transcript_path': testenv.sitting(self.ws, 'c1')}
        prog = ('import sys; sys.path.insert(0, sys.argv[1]); import hooks\n'
                'def boom(*a, **k): raise RuntimeError("x")\n'
                'hooks.control_why = boom\nsys.exit(hooks.main(["gate"]))')
        r = subprocess.run([sys.executable, '-B', '-c', prog, str(HERE)], input=json.dumps(data), text=True,
                           capture_output=True, cwd=self.ws, timeout=60)
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn('needs a yes', r.stderr)


if __name__ == '__main__':
    unittest.main()

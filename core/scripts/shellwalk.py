#!/usr/bin/env python3
"""Which folder each command of a shell line runs in. A line it cannot read exactly is judged in more folders, not fewer."""
import os
import re
import shlex

import redirects
import shellread

EXPANDS = re.compile(r'[$*?\[{`~\\(]|^=')
QUOTE = re.compile(r'''"(?:\\.|[^"\\])*"|'[^']*\'''', re.S)
SETS_FOLDER_VARIABLE = re.compile(r'(?<!\w)(?:CDPATH|HOME|OLDPWD|PWD|DIRSTACK)\b\s*\+?=')
OPENERS = re.compile(r'''^(?:[(!]\s*|(?:\{|if|then|elif|else|while|until|do|time)(?=\s|$)\s*|(?:function\s+)?[\w-]+\s*\(\)\s*'''
                     r'''|function\s+[\w-]+\s*(?=\{)|(?:case\s+\S+\s+in\s+)?[^\s()'"]+\)\s+)+''')
MOVES = ('cd', 'chdir', 'pushd', 'popd')
NAMES_A_MOVE = re.compile(r'(?<![\w./-])(?:cd|chdir|pushd|popd)(?![\w./-])')
# each changes what a later word means, or runs text this reader does not see
NOT_READ = {'!', '[[', 'if', 'then', 'elif', 'else', 'fi', 'for', 'while', 'until', 'do', 'done', 'case', 'esac', 'select',
            'function', 'coproc', 'time', 'eval', 'source', '.', 'exec', 'alias', 'unalias', 'trap', 'shopt', 'setopt', 'enable',
            'disable', 'chdir', 'dirs', 'autoload'}
QUIET = {'', 'true', ':', 'pwd', 'exit', *MOVES}
PRINTS_ELSEWHERE = re.compile(r'/dev/(?!(?:null|stdin)\b)|\bstderr\b')
STDOUT_REDIRECTED = re.compile(r'(?<![2>])>(?!\s*/dev/null)')
# Python counts these as space and the shell does not
ODD_SPACE = re.compile(r'[^\S \t\n]')
NOWHERE = frozenset()


class Unread(Exception):
    pass


def command_words(text):
    """The words from the program on, past settings, `command` and `builtin`; None when a quote stays open."""
    try:
        toks = shlex.split(redirects.removed(text), comments=True)
    except ValueError:
        return None
    while toks and (re.fullmatch(r'\w+\+?=.*', toks[0], re.S) or toks[0] in ('command', 'builtin')):
        toks = toks[1:]
    return toks


def exact_line(text, i=0, close=None):
    """([(operator in front, [(text, group)])], the index after it), a group being (its bracket, its own line)."""
    line, stages, op, cur, escaped, group = [], [], ';', '', -1, None

    def end_stage():
        nonlocal cur, group, escaped
        toks = command_words(cur)
        program = toks[0] if toks else ''
        if toks is None or group and toks or not group and not cur.strip() \
                or program in NOT_READ or program != '[' and EXPANDS.search(program):
            raise Unread
        stages.append((cur.strip(), group))
        cur, group, escaped = '', None, -1

    def end_part(following):
        nonlocal stages, op
        end_stage()
        line.append((op, stages))
        stages, op = [], following

    while i < len(text):
        ch, two = text[i], text[i:i + 2]
        blank = not cur.strip() and not group
        redirecting = cur.endswith(('>', '<')) and len(cur) != escaped
        if two == '\\\n':
            i += 2
        elif ch == '\\':
            cur += two
            escaped = len(cur)
            i += 2
        elif ch in '"\'':
            m = QUOTE.match(text, i)
            if not m or ch == '"' and re.search(r'\$\(|`', m.group(0)):
                raise Unread
            cur, i = cur + m.group(0), m.end()
        elif ch == '`' or two in ('$(', '<(', '>(', '<<', "$'", '((', ';;', ';&'):
            raise Unread
        elif ch == '#' and (not cur or cur[-1].isspace() and len(cur) != escaped):
            i = text.find('\n', i) if '\n' in text[i:] else len(text)
        elif ch == '(' or ch == '{' and blank and text[i + 1:i + 2].isspace():
            if not blank:
                raise Unread
            inner, i = exact_line(text, i + 1, ')' if ch == '(' else '}')
            group, cur = (ch, inner), ''
        elif ch == ')' and close == ')' or ch == close == '}' and blank and re.match(r'[\s;&|)<>]|$', text[i + 1:]):
            break
        elif ch == ')':
            raise Unread
        elif two in ('&&', '||'):
            end_part(two)
            i += 2
        elif ch == '|' and not redirecting:
            end_stage()
            i += 1 + (two == '|&')
        elif ch == '&' and two != '&>' and not redirecting:
            raise Unread
        elif ch == ';' or ch == '\n' and not blank:
            end_part(';')
            i += 1
        else:
            cur += '' if ch == '\n' else ch
            i += 1
    if cur.strip() or group:
        end_part(';')
    elif stages or op != ';':
        raise Unread
    if close and (i >= len(text) or not line):
        raise Unread
    return line, i + 1


def pipelines(cmd):
    """The command as pipelines, each a list of stages, split only where the shell splits: outside quotes."""
    out, stages, cur, quote, i = [], [], '', None, 0
    while i < len(cmd):
        ch, nxt = cmd[i], cmd[i + 1:i + 2]
        if quote or ch in '"\'':
            quote = None if ch == quote else quote or ch
            cur += ch
        elif ch == '\\':
            cur, i = cur + cmd[i:i + 2], i + 1
        elif ch == '|' and nxt != '|' and not cur.endswith('>'):
            stages, cur = [*stages, cur], ''
            i += nxt == '&'
        elif ch in ';\n|' or ch == '&' and not (nxt == '>' or cur.endswith('>')):
            out, stages, cur = [*out, [*stages, cur]], [], ''
            i += ch == nxt and ch in '&|'
        else:
            cur += ch
        i += 1
    return [[s.strip() for s in p] for p in [*out, [*stages, cur]]]


def ungrouped(stage):
    """A stage of a flat line without the keyword or brackets around its command."""
    stage = OPENERS.sub('', stage if '#' in stage else stage.replace('\\\n', '').strip())
    while stage.endswith((')', ' }')) and (stage.endswith(' }') or stage.count(')') > stage.count('(')):
        stage = stage[:-1].rstrip()
    return stage


def prints_past_the_pipe(stage, group=None):
    """Whether a stage may print where the next one does not read. A search only mentions such a name."""
    return bool(STDOUT_REDIRECTED.search(shellread.UNQUOTED(stage))
                or not shellread.SEARCH.search(stage) and PRINTS_ELSEWHERE.search(stage)
                or group and any(prints_past_the_pipe(*s) for _, stages in group[1] for s in stages))


class Walk:
    """`found`: what `judge` says of an unmasked command. `everywhere`: each folder it may run in, None if unknown."""

    def __init__(self, cmd, folders, judge, is_mask, is_sink):
        self.judge, self.is_mask, self.is_sink = judge, is_mask, is_sink
        self.found, self.left, self.pushed = None, NOWHERE, False
        self.everywhere = frozenset(folders)
        self.lost = bool(SETS_FOLDER_VARIABLE.search(cmd) or os.environ.get('CDPATH'))
        try:
            if ODD_SPACE.search(cmd):
                raise Unread
            line, self.exact = exact_line(cmd)[0], True
        except (Unread, RecursionError):
            line, self.exact = [(';', [(ungrouped(s), None) for s in p]) for p in pipelines(cmd)], False
        # false once a program that may change files has run: a folder read now may not be the one the cd meets
        self.settled = True
        self.line(line, self.everywhere, False)

    def line(self, line, start, masked):
        """(the folders after it when its last command succeeds, the folders when it fails)."""
        ok, bad = start, NOWHERE
        for op, stages in line:
            here = {';': ok | bad, '&&': ok, '||': bad}[op]
            now_ok, now_bad = self.pipeline(stages, here or start, masked)
            if not here:
                now_ok = now_bad = NOWHERE
            ok, bad = now_ok | (ok if op == '||' else NOWHERE), now_bad | (bad if op == '&&' else NOWHERE)
        return ok, bad

    def pipeline(self, stages, here, masked):
        self.everywhere |= here
        last = len(stages) - 1
        sink = max((n for n, (text, group) in enumerate(stages) if n and not group and self.is_mask(text, here)), default=-1)
        if last and not stages[last][1] and self.is_sink(stages[last][0], here):
            sink = last
        ok = bad = here
        for n, (text, group) in enumerate(stages):
            until = sink if n < sink else last + 1 if masked else n
            covered = n == sink or n < until and not prints_past_the_pipe(text) \
                and not any(prints_past_the_pipe(*s) for s in stages[n + 1:until])
            before = self.left, self.pushed
            if group:
                ok, bad = self.line(group[1], here, covered)
            else:
                self.found = self.found or (None if covered else self.judge(text, here))
                ok, bad = self.command(text, here)
            if last or group and group[0] == '(':
                self.left, self.pushed = before
            if group and group[0] == '(':
                ok = bad = here
        if last:
            # bash runs the last stage in a shell of its own, zsh in this one
            ok = bad = here | ok | bad
        return ok, bad

    def command(self, text, here):
        toks = command_words(text)
        name = toks[0] if toks else ''
        if toks is None or name not in QUIET and ('/' in name or not shellread.ONLY_READS.search(text) or shellread.RUNS_INSIDE.search(text)) \
                or shellread.WRITES_FILE.search(shellread.UNQUOTED(text)) or shellread.OUTPUT_OPTION.search(text):
            self.settled = False
        if name in MOVES:
            # bash's `command cd` moves the shell, zsh's runs a program and does not
            self.settled = self.settled and 'command' not in text.split()
            return self.move('cd' if name == 'chdir' else name, toks[1:], text, here)
        if NAMES_A_MOVE.search(text) and not shellread.ONLY_READS.search(text):
            return here | self.everywhere, here | self.everywhere
        if name == 'exit' and self.exact:
            return NOWHERE, NOWHERE
        return here, here

    def move(self, name, args, text, here):
        sure = self.exact and self.settled
        while name == 'cd' and args and re.fullmatch(r'-[LPe@]+|--', args[0]):
            args = args[1:]
        if args == ['-'] and name == 'cd':
            targets = self.left or None
        elif name == 'popd' and not args:
            # with nothing left to pop the shell stays where it is
            targets = self.left | here if self.pushed else None
        else:
            targets = self.targets(name, args, text, here)
        if targets is None or None in targets:
            self.left |= here
            return here | {None}, here
        there = frozenset(t for t in targets if os.path.isdir(t) and os.access(t, os.X_OK))
        if not there:
            return (NOWHERE, here) if sure else (here | {None}, here)
        self.left |= here
        self.pushed = self.pushed or name == 'pushd'
        return (there, NOWHERE if there == targets else here) if sure else (here | there, here)

    def targets(self, name, args, text, here):
        """The folders the shell may move to, or None when the line does not say."""
        if len(args) > 1 or not args and name != 'cd' or args and args[0].startswith(('-', '+')):
            return None
        to = args[0] if args else '~'
        if to == '~' or to.startswith('~/'):
            if self.lost or args and not re.search(r'\s~(?:/|\s|$)', redirects.removed(text)):
                return None
            to = os.path.expanduser('~') + to[1:]
        if EXPANDS.search(to) or not to.startswith('/') and (self.lost or None in here):
            return None
        joined = {os.path.join(f or '/', to) for f in here}
        # the shell follows `..` by name, and by the disk when it is told to
        by_disk = {os.path.realpath(p) for p in joined} if '..' in to.split('/') else set()
        return frozenset({os.path.normpath(p) for p in joined} | by_disk)

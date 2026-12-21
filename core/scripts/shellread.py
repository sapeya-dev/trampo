#!/usr/bin/env python3
"""The one place that reads shell command text for the hooks.

It is a reader of typed text, not a shell. A command can reach a file, a program or a push in ways no reading of
its text shows: a script file, a name built at run time, another language. The hooks that use it are tripwires for
the forms an assistant reaches for, and the boundary that holds is elsewhere (git's own pre-push hook, the health
check). The known ways around are tests in test_shellread.py, class Ceilings, and a list in docs/decisions.md.
"""
import functools
import re
import shlex

SEPARATORS = ';&|\n'
# Two shapes of text that cannot run, and only when nothing in them executes: a heredoc with a quoted delimiter read
# by cat or tee on a line with no pipe, and the whole segment of a search command
INERT_HEREDOC = re.compile(r'''^[^\n|`]*?\b(?:cat|tee)\b[^\n|`]*?<<-?\s*(['"])(\w+)\1[^\n|`]*\n[\s\S]*?\n\2(?=\n|$)''', re.M)
# a search tool's pre-processor and git grep's pager each run a program of their own
RUNS_INSIDE = re.compile(r'\$\(|`|--pre\b|--open-files-in-pager|\s-O')
SEARCH = re.compile(r'^\s*(?:\w+=\S*\s+)*(?:\S*/)?(?:grep|egrep|fgrep|rg|git\s+(?:grep|log))\b')


def quoted(text, backticks=True):
    """([whether each character is quoted or escaped], whether the text ends inside a quote), by bash's rules: a backslash
    outside single quotes takes the next character, '...' takes everything to the next ', $'...' and "..." let a
    backslash take a quote, and a backtick, when `backticks`, runs to the next unescaped backtick."""
    mask, quote, i = [False] * len(text), None, 0
    opens = '"\'`' if backticks else '"\''
    while i < len(text):
        ch = text[i]
        if quote is None:
            if ch == '\\':
                mask[i:i + 2] = [True] * len(mask[i:i + 2])
                i += 2
                continue
            if ch == '$' and text[i + 1:i + 2] == "'":
                quote, mask[i:i + 2] = "$'", [True, True]
                i += 2
                continue
            if ch in opens:
                quote, mask[i] = ch, True
        else:
            mask[i] = True
            if ch == '\\' and quote != "'":
                mask[i + 1:i + 2] = [True] * len(mask[i + 1:i + 2])
                i += 2
                continue
            if ch == quote[-1]:
                quote = None
        i += 1
    return mask, quote is not None


def plain_quoted(text):
    """The older, simpler reading: ' and " only, no backslash. Kept beside quoted() so the reader never splits less or
    cuts a comment sooner than it did: what the two readings disagree on, the reader takes the reading that sees more."""
    mask, quote = [False] * len(text), None
    for i, ch in enumerate(text):
        if quote:
            mask[i], quote = True, (None if ch == quote else quote)
        elif ch in '"\'':
            mask[i], quote = True, ch
    return mask, quote is not None


def _splits(text):
    """The indexes of the separators segments() splits at: outside quotes by either reading. A backtick holds commands
    that run, so its text is split like any other."""
    bash, plain = quoted(text, backticks=False)[0], plain_quoted(text)[0]
    out, cur = [], ''
    for i, ch in enumerate(text):
        if (not bash[i] or not plain[i]) and ch in SEPARATORS \
                and not (ch in '|&' and cur.endswith(('>', '<')) and not cur.endswith(('\\>', '\\<'))):
            out.append(i)
            cur = ''
        else:
            cur += ch
    return out


def segments(text):
    """The command split at ; & | and line breaks that sit outside quotes."""
    out, start = [], 0
    for i in _splits(text):
        out.append(text[start:i])
        start = i + 1
    return [*out, text[start:]]


def feeds_a_pipe(text):
    """For each part segments() gives, whether its output goes into a pipe."""
    out, start = [], 0
    for i in _splits(text):
        out.append(text[i] == '|' and text[i + 1:i + 2] != '|' and not text[start:i].endswith('|'))
        start = i + 1
    return [*out, False]


def _comments(text, mask):
    return {i for i, ch in enumerate(text) if ch == '#' and not mask[i] and (i == 0 or text[i - 1].isspace() and not mask[i - 1])}


def comment_or_open_quote(text):
    """Whether either reading finds a comment, a # starting a word outside quotes, or an open quote at the end."""
    (bash, open_bash), (plain, open_plain) = quoted(text), plain_quoted(text)
    return bool(_comments(text, bash) or _comments(text, plain)) or open_bash or open_plain


def uncommented(seg):
    """The segment up to its comment. A shell starts one only at a # that begins a word outside quotes, so a # inside a
    word (a review id such as repo#7, or $#) is part of the word; the text is cut only at a # both readings call a
    comment, so it never loses words either reading keeps."""
    both = _comments(seg, quoted(seg)[0]) & _comments(seg, escaped_mask(seg))
    return seg[:min(both)] if both else seg


def escaped_mask(text):
    """plain_quoted() with a backslash outside single quotes taking the next character, as the comment rule always read."""
    mask, quote, i = [False] * len(text), None, 0
    while i < len(text):
        ch = text[i]
        if ch == '\\' and quote != "'":
            mask[i:i + 2] = [True] * len(mask[i:i + 2])
            i += 2
            continue
        if quote:
            mask[i], quote = True, (None if ch == quote else quote)
        elif ch in '"\'':
            mask[i], quote = True, ch
        i += 1
    return mask


def live(cmd):
    """The command without the text in it that cannot run. Anything that could still reach a shell stays in."""
    text = INERT_HEREDOC.sub(lambda m: m.group(0) if '$(' in m.group(0) else m.group(0).split('\n')[0], cmd)
    return '\n'.join(s for s in segments(text) if not (SEARCH.search(s) and not RUNS_INSIDE.search(s)))


INTERPRETER = re.compile(r'(?<![\w./-])(?:python[\d.]*|node|ruby|perl|osascript)\b')
WRITE_API = re.compile(r'''open\([^)]*,\s*(?:mode\s*=\s*)?['"](?:[wax]|r\+)|\.open\(\s*['"][wax]|write_(?:text|bytes)|'''
                       r'''(?:append|write|copy)File(?:Sync)?\b|createWriteStream|shutil\.(?:copy|move)|os\.(?:open|rename|replace)|'''
                       r'''\b(?:File|IO)\.(?:bin)?write\b|\bFile\.new\([^)]*,\s*['"][wa]|'''
                       r'''\bopen\s*\(?\s*(?:my\s+)?[$\w]+\s*,\s*['"](?:\+?>|\+<)''')
END = r'''["']?(?=$|[\s;&|)])'''
TOKEN = r'''["']?[^\s;&|<>"']*'''


def words(cmd):
    """The command as the arguments of each part, with the comments dropped: what a command line says it runs on, as
    opposed to every character in it."""
    out = []
    for seg in segments(cmd):
        try:
            toks = shlex.split(uncommented(seg))
        except ValueError:
            toks = []
            for t in seg.split():
                if t.startswith('#'):
                    break
                toks.append(t.strip('"\''))
        if toks:
            out.append(toks)
    return out


READS = ('--get', '--get-all', '--get-regexp', '--list', '-l', '--get-urlmatch')
GIT_VALUE_OPTIONS = ('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--config-env')
WRAPPERS = ('env', 'nohup', 'timeout', 'command', 'exec', 'nice', 'time', 'setsid', 'caffeinate')
SHELL = re.compile(r'(?:ba|da|z|k)?sh')


def unwrapped(toks):
    """The words from the program on, past variable settings and the wrappers a program is commonly started behind."""
    at = 0
    while at < len(toks) and (re.fullmatch(r'\w+=.*|-\w+|\d+[smhd]?', toks[at]) or toks[at].rsplit('/', 1)[-1] in WRAPPERS):
        at += 2 if toks[at] == '-u' else 1  # env -u NAME
    return toks[at:]


def sets_git_name(cmd):
    """Whether the command sets, adds or removes the git user name: the one place a person's identity is read from on
    a git workspace. A courtesy check on the form an assistant reaches for, not a guard: a file written by another
    route, or a name given in an environment variable the hook never sees, passes."""
    for toks in words(live(cmd)):
        at = next((i for i, t in enumerate(toks) if t.rsplit('/', 1)[-1] == 'git'), None)
        if at is None:
            continue
        i = at + 1
        while i < len(toks) and toks[i].startswith('-'):
            i += 2 if toks[i] in GIT_VALUE_OPTIONS else 1
        rest = toks[i + 1:] if i < len(toks) and toks[i] == 'config' else []
        if 'user.name' in rest and not any(r in READS for r in rest):
            after = rest[rest.index('user.name') + 1:]
            if after or any(r.startswith(('--unset', '--add', '--replace')) for r in rest):
                return True
        if any(r in ('--unset', '--unset-all') for r in rest) and 'user.name' in rest:
            return True
    return False


# A name git reads as, or resolves before, a ref under refs/remotes/ or refs/replace/: a short origin/<branch> is looked
# up under refs/origin/, refs/tags/ and refs/heads/ first. Case is ignored: a disk that ignores it opens the same file.
TEAM_REF = re.compile(r'(?i)^\+?(?:refs/)?(?:(?:heads/|tags/)?origin/|remotes/|replace/)')
# where origin is, what a fetch from it updates, and a file that may say either
TEAM_CONFIG = re.compile(r'(?i)(?:^|\W)(?:remote\.|url\.|include\.|includeif\.|branch\.\S+\.(?:remote|merge)\b)')
REMOTE_CHANGES = ('add', 'set-url', 'rename', 'remove', 'rm', 'set-head', 'set-branches')
CONFIG_WRITES = ('--add', '--unset', '--unset-all', '--replace-all', '--rename-section', '--remove-section')
TAKES_VALUE = {
    'branch': ('-u', '--set-upstream-to', '--contains', '--no-contains', '--merged', '--no-merged', '--points-at', '--format', '--sort'),
    'tag': ('-m', '--message', '-F', '--file', '-u', '--local-user', '--contains', '--no-contains', '--merged', '--no-merged',
            '--points-at', '--format', '--sort', '--cleanup'),
    'config': ('-f', '--file', '--blob', '--type', '--default', '--comment', '--value', '--url'),
    'update-ref': ('-m',), 'symbolic-ref': ('-m',), 'notes': ('--ref',),
    'checkout': ('-b', '-B', '--orphan'), 'switch': ('-c', '-C', '--create', '--force-create', '--orphan'), 'worktree': ('-b', '-B'),
    'fetch': ('-o', '--server-option', '--depth', '--deepen', '--shallow-since', '--shallow-exclude', '-j', '--jobs',
              '--upload-pack', '--negotiation-tip', '--refmap'),
    'pull': ('-o', '--server-option', '--depth', '--deepen', '--shallow-since', '--shallow-exclude', '-j', '--jobs',
             '--upload-pack', '--negotiation-tip', '--refmap', '-s', '--strategy', '-X', '--strategy-option'),
    'push': ('-o', '--push-option'),
}
LISTS = {'branch': ('-l', '--list', '-a', '--all', '-r', '--remotes', '--contains', '--no-contains', '--merged', '--no-merged',
                    '--points-at', '--show-current', '-v', '--verbose'),
         'tag': ('-l', '--list', '-n', '--contains', '--no-contains', '--merged', '--no-merged', '--points-at', '-v', '--verify')}
DELETES = {'branch': ('-d', '-D', '--delete', '-m', '-M', '--move', '-c', '-C', '--copy'), 'tag': ('-d', '--delete')}


def options(args, takes):
    """({option: its value or ''}, operands) of a git subcommand's words, as git's own option parser splits them: a
    bundle of short options one by one, and the value an option in `takes` has attached, after `=` or in the next word."""
    opts, ops, i = {}, [], 0
    while i < len(args):
        a, i = args[i], i + 1
        if a == '--':
            return opts, ops + args[i:]
        if a.startswith('--'):
            name, eq, value = a.partition('=')
            if name in takes and not eq and i < len(args):
                value, i = args[i], i + 1
            opts[name] = value
        elif a.startswith('-') and len(a) > 1:
            for n, ch in enumerate(a[1:], 2):
                opts['-' + ch] = ''
                if '-' + ch in takes:
                    opts['-' + ch] = a[n:]
                    if not a[n:] and i < len(args):
                        opts['-' + ch], i = args[i], i + 1
                    break
        else:
            ops.append(a)
    return opts, ops


def git_move(verb, args):
    """What this git subcommand does to the team copy, or None."""
    opts, ops = options(args, TAKES_VALUE.get(verb, ()))
    has = set(opts).intersection
    if verb in ('fast-import', 'filter-branch') or verb == 'replace' and (ops and not has(('-l', '--list')) or set(opts) - {'-l', '--list', '--format'}):
        return f'git {verb} rewrites objects or refs'
    if verb == 'remote' and ops[:1] and ops[0] in REMOTE_CHANGES:
        return f'git remote {ops[0]} changes where origin is or what a fetch from it updates'
    if verb == 'config':
        sub, keys = (ops[0], ops[1:]) if ops[:1] and ops[0] in ('set', 'unset', 'get', 'list', 'edit', 'rename-section', 'remove-section') else (None, ops)
        if sub == 'edit' or has(('-e', '--edit')):
            return 'git config --edit can change where origin is'
        writes = sub in ('set', 'unset', 'rename-section', 'remove-section') or (not sub and (has(CONFIG_WRITES) or not has(READS) and len(keys) > 1))
        if writes and any(TEAM_CONFIG.match(k) for k in keys[:2 if sub == 'rename-section' or has(('--rename-section',)) else 1]):
            return 'git config changes where origin is or what a fetch from it updates'
    named = []
    if verb == 'update-ref':
        if has(('--stdin',)):
            return 'git update-ref --stdin moves refs the command line does not show'
        named = ops[:1]
    if verb == 'symbolic-ref' and (len(ops) > 1 or has(('-d', '--delete'))):
        named = ops
    if verb in DELETES:
        named = ops if has(DELETES[verb]) else [] if has(LISTS[verb]) else ops[:1]
    if verb in ('checkout', 'switch') or verb == 'worktree' and ops[:1] == ['add']:
        named = [opts[o] for o in TAKES_VALUE[verb] if o in opts]
    if verb == 'notes':
        named = [opts.get('--ref', '')]
    if verb == 'push':
        named = [o.partition(':')[2] for o in ops if ':' in o]
    if any(TEAM_REF.match(n) for n in named):
        return f'git {verb} writes a ref named {shlex.quote(next(n for n in named if TEAM_REF.match(n)))}'
    if verb in ('fetch', 'pull'):
        specs = [] if has(('--all', '--multiple')) else ops[1:]
        if has(('--refmap',)) or any(s.partition(':')[2] for s in specs):
            return f'git {verb} names the ref it fetches into'
    return None


def moves_team_copy(cmd):
    """What the command does to origin's branch as this checkout knows it, or to where that comes from, or None: a ref
    under refs/remotes/ or refs/replace/ or one named origin/..., a replace object, a remote, the config that says where
    origin is (also set for one command with -c, --config-env or GIT_CONFIG_KEY_<n>), a fetch into a named ref. Read
    behind quotes, git's own options, variable settings, wrappers and `sh -c`; a script or another language is not."""
    for toks in words(live(cmd)):
        rest = unwrapped(toks)
        env = dict(t.split('=', 1) for t in toks[:len(toks) - len(rest)] if re.fullmatch(r'\w+=.*', t))
        prog = rest[0].rsplit('/', 1)[-1] if rest else ''
        if (SHELL.fullmatch(prog) and '-c' in rest[1:-1]) or prog == 'eval':
            found = moves_team_copy(rest[rest.index('-c') + 1] if prog != 'eval' else ' '.join(rest[1:]))
            if found:
                return found
        if prog != 'git':
            continue
        keys, i = [v for k, v in env.items() if re.fullmatch(r'GIT_CONFIG_KEY_\d+', k)], 1
        while i < len(rest) and rest[i].startswith('-'):
            a = rest[i]
            if a in ('-c', '--config-env') and i + 1 < len(rest):
                keys.append(rest[i + 1].partition('=')[0])
            elif a.startswith('--config-env='):
                keys.append(a.partition('=')[2].partition('=')[0])
            i += 2 if a in GIT_VALUE_OPTIONS else 1
        if any(TEAM_CONFIG.match(k) for k in keys) or TEAM_CONFIG.search(env.get('GIT_CONFIG_PARAMETERS', '')):
            return 'it sets where origin is, or what a fetch from it updates, for this command'
        if TEAM_REF.match(env.get('GIT_NOTES_REF', '')):
            return 'it writes notes into a ref named ' + shlex.quote(env['GIT_NOTES_REF'])
        verb = rest[i] if i < len(rest) else ''
        if verb in ('fetch', 'pull', 'remote') and set(env) & {'GIT_CONFIG', 'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_SYSTEM'}:
            return f'git {verb} reads where origin is from a config file it names'
        found = git_move(verb, rest[i + 1:])
        if found:
            return found
    return None


def shell_write(cmd, names, raw=False, by_target=False):
    """Whether the command writes onto a file with one of these names, in a form an assistant reaches for: a
    redirect, tee, an in-place edit, a copy or move onto it, truncate, or an interpreter that names it and a write
    call. A variable assigned the name counts as the name. Reads pass. `raw` takes the names as patterns.
    `by_target` is for saying who wrote a file, not for a gate: an interpreter counts only when the name is a whole
    string of its own, so a script that writes prose mentioning the path does not count as writing it."""
    return any(write_rules(cmd, names, raw, by_target))


def text_only(cmd, names, raw=False):
    """Whether shell_write holds the command only because a script with a write call shares its line and the name sits
    in other text, never as a string of its own the script could open."""
    form, interpreter = write_rules(cmd, names, raw)
    return interpreter and not form and not write_rules(cmd, names, raw, by_target=True)[1]


DOWNLOADER = re.compile(r'(?<![\w-])(curl|wget)\b')
JOINED_OUTPUT = {'curl': re.compile(r'(?<=\s)(-[a-zA-Z]*?o)(?=\S)'), 'wget': re.compile(r'(?<=\s)(-[a-zA-Z]*?[oO])(?=\S)')}
INERT_QUOTE = re.compile('\'[^\']*\'|"[^"`$]*"')


def joined_outputs_split(cmd):
    """The command with a download's output option and a value joined to it (`curl -sSLo<path>`) spaced apart, so a
    name that must start a word is seen as the target it is. A part changes from its first curl or wget outside a
    string that runs nothing: the same words in a message, an echo string or a search pattern are not a download."""
    if not DOWNLOADER.search(cmd):
        return cmd
    masked = INERT_QUOTE.sub(lambda q: ' ' * len(q.group(0)), cmd)
    out, start = [], 0
    for end in [*(m.start() for m in re.finditer(r'[;&|\n]', masked)), len(cmd)]:
        part = cmd[start:end]
        m = DOWNLOADER.search(masked, start, end)
        at = m.end() - start if m else 0
        out.append(part[:at] + JOINED_OUTPUT[m.group(1)].sub(r'\1 ', part[at:]) if m else part)
        out.append(cmd[end:end + 1])
        start = end + 1
    return ''.join(out)


class Split(str):
    """write_texts output: its downloads are already spelled out, and its word copies no longer show where a word ends."""


def write_rules(cmd, names, raw=False, by_target=False):
    cmd = cmd if isinstance(cmd, Split) else joined_outputs_split(cmd) + downloads_spelled_out(cmd)
    name = '(?:' + '|'.join(names if raw else map(re.escape, names)) + ')'
    if not re.search(name, cmd):
        return False, False
    held = re.findall(rf'(?:^|[\s;&(])(\w+)={TOKEN}{name}{END}', cmd)
    target = f'(?:{TOKEN}{name}{END}' + ''.join(rf'''|["']?\$\{{?{v}\}}?{END}''' for v in held) + ')'
    parts = re.split(r'[;&|\n]', cmd)

    def after(program, rest, option=None):
        for part in parts:
            m = re.search(rf'(?<![\w-])(?:{program})\b', part)
            tail = part[m.end():] if m else ''
            o = re.search(option, tail) if m and option else None
            if m and (not option or o) and re.search(rest, tail[o.end():] if o else tail):
                return True
        return False
    form = (any(re.search(f, cmd) for f in (rf'>>?\|?\s*{target}', rf'>&\s*{target}', rf'\s--outp[a-z-]*(?:=|\s+){target}'))
            or after('tee', rf'\s{target}') or after('truncate', rf'\s{target}')
            or after('sed|perl', rf'\s{target}', option=r'\s-\w*i')
            or after('cp|mv|install|rsync|ln|dd', rf'\s(?:of=)?{target}\s*(?:$|\))')
            or after('curl', rf'\s-[a-zA-Z]*o\s*{target}') or after('wget', rf'\s-[a-zA-Z]*[oO]\s*{target}'))
    named = re.search(rf'''["'][^\s"']*{name}["']''', cmd) if by_target else True
    return form, bool(named and INTERPRETER.search(cmd) and WRITE_API.search(cmd))


# ponytail: no parse ends the list of spellings (an alias, a pipe into a shell, another language's exec), so a line
# that names push and one of these words reads as a push that skips git's hooks, whatever it pushes
BYPASS_WORD = re.compile(r'--no-veri|hookspath|git_config|alias\.|claude_config_dir|pi_coding_agent_dir|(?<!\w)(?:home|xdg_config_home|git_dir|git_exec_path)=')
PUSH = re.compile(r'(?<![\w-])(?:git-)?push(?![\w-])')
RUNS_TEXT = re.compile(r'\$\(|`|<\(|>\(')
# what a search's output going to a file looks like to the gated-command and push checks: stderr kept in a log is not it
WRITES_STDOUT = re.compile(r'(?<![<>&\d])>{1,2}\s*(?!/dev/null|&)[^\s>&]')
WRITES_FILE = re.compile(r'(?<!>)>{1,2}\|?\s*(?!\s|/dev/null|&\s*(?:[\d-]|/dev/null))&?\s*[^\s>&|]')
# a quoted target is still a target: a quote is put in place of, not deleted with, what it holds
UNQUOTED = lambda seg: QUOTED.sub(lambda q: '/dev/null' if q.group(0)[1:-1] == '/dev/null' else 'q', seg)
SAYS = re.compile(r'^\s*(?:echo|printf)\b')
MESSAGE = re.compile(r'''\s(?:-[a-zA-Z]*m|--message)(?:\s+|=)(?:"[^"]*"|'[^']*'|\S+)''')
COMMIT = re.compile(r'^\s*git\s+(?:commit|tag)\b')

HEREDOC = re.compile(r"""^([^\n]*)<<-?\s*(['"]?)(\w+)\2([^\n]*)\n[\s\S]*?\n[ \t]*\3[ \t]*(?=\n|$)""", re.M)
QUOTED = re.compile(r""""[^"]*"|'[^']*'""")
# The few programs whose text is only recorded or printed: the event script's notes, a commit or tag message, and a
# part that reads or prints with its output going nowhere but the screen. Every other program is tested on all its words.
# The event script counts only where a program stands: after any variable assignments, an optional python and an
# optional path. A mention of its name further along is an argument of some other program.
EVENT = r"""\s*(?:\w+=\S*\s+)*(?:(?:\S*/)?python[\d.]*\s+(?:-[BIEsSuOqv]+\s+)*)?(?:\S*/)?event\.py\s"""
RECORDS = re.compile('^' + EVENT)
KEEPS_ITS_INPUT = re.compile(r'^\s*(?:cat|tee)\b|^' + EVENT + r'|^\s*git\s+(?:commit|tag)\b')
HANDS_ON = re.compile(r'(?<![\w./-])(?:(?:ba|z|da|k)?sh|eval|xargs|ssh)(?![\w.-])|\s-c(?=\s|$)')
# No variable may be set in front: GIT_EXTERNAL_DIFF, LESSOPEN and their kind make these programs run another.
ONLY_READS = re.compile(r'^\s*(?:\S*/)?(?:cat|head|tail|less|more|ls|wc|file|stat|diff|cmp|echo|printf|'
                        r'grep|egrep|fgrep|rg|git\s+(?:show|diff|status|blame|ls-files|grep|log))(?=\s|$)')
# what one part prints, another part of the same line may run
PIPED_TO_A_RUNNER = re.compile(r'\|\s*(?:\w+\s+)?(?:\S*/)?(?:(?:ba|z|da|k)?sh|xargs|python[\d.]*|node|ruby|perl)\b')


def run(cmd):
    """What the command runs, as (text, words) for each part: the text is what a gate pattern is tested against, the
    words are every argument of that part. Left out of the text: a part that only reads or prints and sends its output
    to no file, a commit or tag message, the quoted notes handed to the event script, and a heredoc body one of those
    keeps. A part that redirects its output is tested whole, the file it writes included."""
    def said(m):
        opener = m.group(1) + m.group(4)
        fed = segments(m.group(1))[-1] + m.group(4)
        return opener if KEEPS_ITS_INPUT.search(fed) and not re.search(r'\||\$\(|`', opener) and not HANDS_ON.search(opener) else m.group(0)

    fed, out = bool(PIPED_TO_A_RUNNER.search(cmd)), []
    for seg in segments(HEREDOC.sub(said, cmd)):
        writes = WRITES_STDOUT.search(UNQUOTED(seg))
        if not fed and not writes and ONLY_READS.search(seg) and not RUNS_INSIDE.search(seg):
            continue
        text = MESSAGE.sub(' ', seg) if COMMIT.search(seg) else seg
        if not fed and RECORDS.search(seg) and not HANDS_ON.search(QUOTED.sub('', seg)):
            text = QUOTED.sub(lambda q: q.group(0) if re.search(r'\$\(|`', q.group(0)) or not re.search(r'\s', q.group(0)) else ' ', text)
        toks, full = words(text), words(seg)
        if toks and full:
            out.append((' '.join(toks[0]), full[0]))
    return out


# what may stand on a line beside a heredoc that is kept as data: none of these runs text it is given
INERT_PART = re.compile(r'^\s*(?:cd|cat|tee|mkdir|echo|printf|ls|true)(?=\s|$)|^\s*$')
# quoting this reader does not model: a backslash before a quote or in a word, an ANSI-C string
UNMODELLED = re.compile(r"\\|\$'")
OUTPUT_OPTION = re.compile(r'\s--outp[a-z]*(?:=|\s)')


def heredoc_data(cmd):
    """A test of a HEREDOC match of cmd: whether its body is data that no program on the line runs."""
    bare = HEREDOC.sub(lambda m: m.group(1) + m.group(4), cmd)
    piped = bool(PIPED_TO_A_RUNNER.search(bare))
    inert = not UNMODELLED.search(bare) and not piped and not RUNS_TEXT.search(bare) and all(INERT_PART.search(s) for s in segments(bare))
    # a commit runs git's hooks, so its message is data only on a line that writes no file a hook could be
    message_only = (not piped and not RUNS_TEXT.search(bare) and len(HEREDOC.findall(cmd)) == 1
                    and all(INERT_PART.search(s) or COMMIT.search(s) for s in segments(bare))
                    and not any(WRITES_FILE.search(UNQUOTED(s)) or re.match(r'\s*tee\b', s) for s in segments(bare)))
    # an opener inside a string an earlier line opened is no heredoc, so that string's substitutions run
    masks = (quoted(cmd)[0], plain_quoted(cmd)[0])

    def data(m):
        body = m.group(0).split('\n')[1:-1]
        fed = segments(m.group(1))[-1] + m.group(4)
        at = m.start() + len(m.group(1))
        return (m.group(2) and re.match(r'(?:$|[\s<>|;&])', m.group(4)) and not re.search(r'''["'#]|<<|<$''', m.group(1))
                and not any(mask[at] for mask in masks) and not comment_or_open_quote(m.group(1) + m.group(4))
                and not any(line.strip() == m.group(3) for line in body)
                and (inert and re.search(r'^\s*(?:cat|tee)\b', fed) or message_only and COMMIT.search(fed)))
    return data


def split_heredocs(cmd):
    """(the command without its heredoc bodies, the bodies that heredoc_data does not read as data)."""
    data = heredoc_data(cmd)
    shell, bodies, at = [], [], 0
    for m in HEREDOC.finditer(cmd):
        shell += [cmd[at:m.start()], m.group(1) + m.group(4)]
        if not data(m):
            bodies.append(m.group(0).split('\n', 1)[1])
        at = m.end()
    return ''.join([*shell, cmd[at:]]), bodies


ANSI_C = re.compile(r"\$'((?:[^'\\]|\\.)*)'?", re.S)
BARE_RUN = re.compile(r'''[^\s;&|<>()'"`$\\#]+''')
PLAIN_WORDS = re.compile(r'''(?:[^\s;&|<>()'"`$\\#]+[ \t]+)+''')
DOUBLE_RUN = re.compile(r'[^"`$\\]+')
REDIRECT = re.compile(r'&>>?|[<>]+[|&]?')


def ansi_c(text):
    """What the inside of a $'...' string stands for."""
    try:
        return text.encode('latin-1', 'backslashreplace').decode('unicode_escape')
    except UnicodeDecodeError:
        return text


def commands(text):
    """The words of each command as bash quotes them, substitutions included, without comments and redirect files."""
    out, outer, i = [], [], 0
    toks, word, in_double, to_file = [], None, False, False

    def end_word():
        nonlocal word, to_file
        if word is not None:
            if not to_file:
                toks.append(''.join(word))
            word, to_file = None, False

    def end_command():
        nonlocal toks, to_file
        end_word()
        if toks:
            out.append(toks)
        toks, to_file = [], False

    def enter(opener):
        nonlocal toks, word, in_double, to_file
        outer.append((opener, toks, word, in_double, to_file))
        toks, word, in_double, to_file = [], None, False, False

    def leave():
        nonlocal toks, word, in_double, to_file
        end_command()
        _, toks, word, in_double, to_file = outer.pop()

    while i < len(text):
        ch, two = text[i], text[i:i + 2]
        if ch == '\\':
            if two != '\\\n':
                word = word or []
                word.append(two if in_double and two[1:] not in ('"', '`', '$', '\\') else two[1:])
            i += 2
        elif ch == '"':
            word, in_double, i = word or [], not in_double, i + 1
        elif ch == '`':
            if outer and outer[-1][0] == '`':
                leave()
            else:
                word = word or []
                word.append('$()')
                enter('`')
            i += 1
        elif two == '$(':
            word = word or []
            word.append('$()')
            enter('(')
            i += 2
        elif in_double:
            run = DOUBLE_RUN.match(text, i)
            word.append(run.group(0) if run else ch)
            i = run.end() if run else i + 1
        elif two == "$'":
            run = ANSI_C.match(text, i)
            word = word or []
            word.append(ansi_c(run.group(1)))
            i = run.end()
        elif ch == "'":
            end = text.find("'", i + 1)
            end = len(text) if end < 0 else end
            word = word or []
            word.append(text[i + 1:end])
            i = end + 1
        elif ch in '<>' or two == '&>':
            end_word()
            to_file, i = True, REDIRECT.match(text, i).end()
        elif ch == '(':
            end_word()
            to_file = False
            enter('(')
            i += 1
        elif ch == ')':
            if outer and outer[-1][0] == '(':
                leave()
            else:
                end_command()
            i += 1
        elif ch in SEPARATORS:
            end_command()
            i += 1
        elif ch.isspace():
            end_word()
            i += 1
        elif word is None and not to_file and (run := PLAIN_WORDS.match(text, i)):
            toks += run.group(0).split()
            i = run.end()
        elif ch == '#' and word is None:
            end = text.find('\n', i)
            i = len(text) if end < 0 else end
        else:
            run = BARE_RUN.match(text, i)
            if two != '$"':
                word = word or []
                word.append(run.group(0) if run else ch)
            i = run.end() if run else i + 1
    while outer:
        leave()
    end_command()
    return out


DOWNLOAD_PROGRAM = re.compile(r'(?:\S*/)?(curl|wget)')
BEFORE_PROGRAM = re.compile(r'(?s)\w+=.*|-.*|\d+[smhd]?|\{\}|[{!]|if|then|elif|else|while|until|do|(?:\S*/)?(?:sudo|doas|xargs|builtin|coproc|stdbuf|'
                            r'ionice|' + '|'.join(WRAPPERS) + ')')
# short options that take the rest of their word, or the next word, as their value
VALUED = {'curl': 'AbcCdDeEFHKmPQrtTuUwxXyYz', 'wget': 'aABDeiIlPQRtTUwX'}
OUTPUT_LETTERS = {'curl': 'o', 'wget': 'oO'}
OUTPUT = {p: re.compile(rf'(?s)-[^-{VALUED[p]}{o}]*[{o}](.*)') for p, o in OUTPUT_LETTERS.items()}
TAKES_NEXT = {p: re.compile(rf'-[^-{VALUED[p]}{o}]*[{VALUED[p]}]') for p, o in OUTPUT_LETTERS.items()}
LONG_OUTPUT = re.compile(r'(?s)--outp(?!ut-dir)[a-z-]*(?:=(.*))?')
RUN_TEXT_DEPTH = 3


def program_at(toks):
    """The index of the word that names the program a command runs."""
    at = 0
    while at < len(toks) and BEFORE_PROGRAM.fullmatch(toks[at]):
        at += 2 if toks[at] == '-u' else 1
    return at


def text_to_run(toks):
    """The text that eval or a shell's -c runs, or ''."""
    if toks[:1] == ['eval']:
        return ' '.join(toks[1:])
    if toks and SHELL.fullmatch(toks[0].rsplit('/', 1)[-1]):
        return next((text for option, text in zip(toks, toks[1:]) if re.fullmatch(r'-[a-z]*c', option)), '')
    return ''


def files_downloaded(text, depth=0):
    """(curl or wget, the file) for each output file of a download the text runs, however the shell's quotes spell it."""
    out = []
    for toks in commands(text):
        start = program_at(toks)
        inner = text_to_run(toks[start:])
        if inner and depth < RUN_TEXT_DEPTH:
            out += files_downloaded(inner, depth + 1)
        at = next((n for n, t in enumerate(toks) if DOWNLOAD_PROGRAM.fullmatch(t)), None)
        lead = '' if at is None else ' '.join(toks[start:at])
        if at is None or ONLY_READS.search(lead) or COMMIT.search(lead):
            continue
        program, args = DOWNLOAD_PROGRAM.fullmatch(toks[at]).group(1), iter(toks[at + 1:])
        for arg in args:
            if not arg.startswith('-'):
                continue
            found = LONG_OUTPUT.fullmatch(arg) or OUTPUT[program].fullmatch(arg)
            if found:
                out.append((program, found.group(1) or next(args, '')))
            elif TAKES_NEXT[program].fullmatch(arg):
                next(args, '')
    return out


@functools.lru_cache(maxsize=8)
def downloads_spelled_out(cmd):
    """A plain `curl -o <file>` line for each file the command downloads onto, to read beside the command."""
    bare = re.sub(r"""\\\n|["'\\]|\$(?=["'])""", '', cmd)
    if not re.search('curl|wget', bare) and "$'" not in cmd:
        return ''
    line, bodies = split_heredocs(cmd)
    found = [f for text in (line, *bodies) for f in files_downloaded(text)]
    return ''.join(f'\n{program} -o {name}' for program, name in dict.fromkeys(found) if name and not re.search(r'[\s;&|<>]', name))


def write_texts(cmd):
    """The command as a check on what it writes reads it: each part as typed and as the shell splits it into words,
    so a name spelled with quotes or backslashes inside it is still the name, and each heredoc body it keeps, whole.
    Left out: a part outside a heredoc body that only reads or prints to the screen and runs nothing, and the body of
    each heredoc heredoc_data reads as data."""
    piped = bool(PIPED_TO_A_RUNNER.search(HEREDOC.sub(lambda m: m.group(1) + m.group(4), cmd)))
    line, bodies = split_heredocs(cmd)
    downloads = downloads_spelled_out(cmd)
    if UNMODELLED.search(line) or comment_or_open_quote(line):
        cmd = joined_outputs_split(cmd)
        return Split(cmd + '\n' + '\n'.join(' '.join(w) for w in words(cmd)) + downloads)
    out = []
    for seg, into_pipe in zip(segments(line), feeds_a_pipe(line)):
        if piped or into_pipe or WRITES_FILE.search(UNQUOTED(seg)) or OUTPUT_OPTION.search(seg) or not ONLY_READS.search(seg) \
                or RUNS_INSIDE.search(seg) or RUNS_TEXT.search(seg):
            seg = joined_outputs_split(seg)
            out.extend([seg, *(' '.join(w) for w in words(seg))])
    return Split('\n'.join(out + [joined_outputs_split(b) for b in bodies]) + downloads)


def spoken(cmd):
    """The line as the push tripwire reads it. On a line that pipes nothing, substitutes nothing and writes no file,
    echo and printf text, a search pattern, a commit message and an inert heredoc only name words, so they are
    dropped. Any other line is read whole: whether something on it runs the text is the parse this does not do."""
    bare = re.sub(r'''"[^"]*"|'[^']*\'''', '', cmd)
    if RUNS_TEXT.search(cmd) or WRITES_STDOUT.search(bare) or re.search(r'(?<!\|)\|(?!\|)', bare):
        return cmd
    kept = []
    for s in segments(live(cmd)):
        if SAYS.search(s):
            continue
        kept.append(MESSAGE.sub(' ', s) if COMMIT.search(s) else s)
    return ' ; '.join(kept)


def push_bypass(cmd):
    """Whether the line pushes and names a way to skip git's hooks, where the boundary check runs, or the variable
    that moves the runtime's transcript folder or git's own configuration and programs."""
    flat = re.sub(r'''['"\\]''', '', spoken(cmd)).lower()
    return bool(PUSH.search(flat) and BYPASS_WORD.search(flat))


PIPED = re.compile(r'(?<![\w-])(?:git\s[^;&|\n]*?(?<![\w-])push|prepush\.py\s+run)(?![\w-])[^;&|\n]*\|(?!\|)')


def piped_push(cmd):
    """Whether the line pipes a push, or the pre-push check run by hand, into another program: the shell reports the last
    program's status, so a refusal does not show. A line that sets pipefail passes."""
    bare = re.sub(r'\|&', '|', re.sub(r'\d*>&\d*', ' ', QUOTED.sub('', spoken(cmd))))
    return bool(PIPED.search(bare)) and 'pipefail' not in cmd

#!/usr/bin/env python3
"""Stops a script under a Python older than 3.12. An older one runs this file and all that loads before it."""
import json
import os
import sys

LINE = 'Trampo needs Python 3.12 or later; this is %d.%d.%d at %s' % (*sys.version_info[:3], sys.executable)
HOOKS_LOAD = (3, 11)


def tell_once(ending):
    """At a typed prompt, since a resumed session fires no start hook. What the hook itself prints goes out in the same JSON."""
    import atexit
    import hashlib
    import io
    import tempfile
    try:
        given = sys.stdin.read()
        sys.stdin = io.StringIO(given)
        session = hashlib.sha256(json.loads(given)['session_id'].encode()).hexdigest()[:16]
        open(os.path.join(tempfile.gettempdir(), 'trampo-python-' + session), 'x').close()
    except FileExistsError:
        return
    except Exception:
        pass
    out, sys.stdout = sys.stdout, io.StringIO()
    atexit.register(lambda held=sys.stdout: print(json.dumps({'systemMessage': LINE + ending, 'hookSpecificOutput': {
        'hookEventName': 'UserPromptSubmit', 'additionalContext': held.getvalue()}}), file=out, flush=True))


if sys.version_info < (3, 12):
    started = os.path.basename(sys.argv[0])
    if started == 'prepare-commit-msg':
        print(LINE, file=sys.stderr)
    elif started != 'hooks.py':
        sys.exit(LINE)
    else:
        loads = sys.version_info >= HOOKS_LOAD
        if sys.argv[1:2] == ['touch']:
            tell_once(". The gates still work, but until that is fixed no script runs and this workspace isn't synced." if loads else
                      '. Until that is fixed the hooks check nothing: no gate asks, no secret file is guarded.')
        if not loads:
            sys.exit(0)

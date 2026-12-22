#!/usr/bin/env python3
"""Whether a workspace turned a part on: the first step of each part's skills.

  parts.py --ws WORKSPACE check PART

Exit 0 when PART is on, and whenever this cannot tell: no workspace.yaml there, one it cannot read (a link, over CAP,
not text), a name that is not a part's, a part this install does not ship, or no `parts:` list with a name in it.
Exit 1, printing what to tell the person, when `parts:` leaves PART out and no listed part depends on it. Only
`parts:` turns a part off: the older `modes:` never listed runbooks, planning or practices, so it cannot say one is off.
"""
import argparse
import re
import sys
from pathlib import Path

import common

# workspace.yaml is a few kilobytes; a bigger one is not read whole by a step that runs before every part's skill
CAP = 1 << 20
NAME = re.compile(r'[a-z][a-z0-9-]{0,39}')


def listed(ws):
    """The workspace's `parts:` names, or None when it cannot tell."""
    text = common.read_record(Path(ws) / 'workspace.yaml', cap=CAP)
    if text is None:
        return None
    try:
        cfg = common.parse_yaml(text)
    except Exception:  # a file the parser chokes on says nothing about the part
        return None
    names = common.listed(cfg, 'parts') if isinstance(cfg, dict) else []
    return names or None


def off(ws, part):
    """What to tell the person when the workspace turned this part off, or None."""
    if not NAME.fullmatch(part):
        return None
    names = listed(ws)
    if names is None:
        return None
    try:
        import setup
        if part not in setup.installed_parts() or part in setup.needs(names):
            return None
    except Exception:
        return None
    return (f'The {part} part is not turned on in this workspace: workspace.yaml lists the parts it uses under `parts:`, '
            f'and {part} is not there. Stop here. To use it, a person adds the line `  - {part}` under `parts:` in '
            'workspace.yaml; it is a control file, so an approver approves the change. Do not edit workspace.yaml yourself.')


def main(argv=None):
    p = argparse.ArgumentParser(description='Whether a workspace turned a part on.')
    p.add_argument('--ws', type=common.named_workspace, default='.')
    p.add_argument('verb', choices=['check'])
    p.add_argument('part')
    a = p.parse_args(argv)
    said = off(a.ws, a.part)
    if said:
        print(said)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

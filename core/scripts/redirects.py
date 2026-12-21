#!/usr/bin/env python3
"""Where a shell command's redirects stand, so a file its output goes to is not read as its argument."""
import re

import shellread

REDIRECT = re.compile(r'(?:(?<![^\s;&|()])\d+|&)?(<<<|<>|>>|>\||[<>]&|(?<!<)<(?![<(])|>(?!\())[ \t]*')


def spans(text):
    """[(start, operator, start of the target, end)] of each redirect outside quotes, a heredoc's opener left out."""
    held, found = shellread.quoted(text)[0], []
    for m in REDIRECT.finditer(text):
        if held[m.start(1)] or found and m.start() < found[-1][3]:
            continue
        at = m.end()
        while at < len(text) and (held[at] or text[at] not in ' \t\n<>;&|()'):
            at += 1
        found.append((m.start(), m.group(1), m.end(), at))
    return found


def removed(text):
    out, at = '', 0
    for start, _, _, end in spans(text):
        out, at = out + text[at:start], end
    return out + text[at:]

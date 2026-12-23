# What Trampo supports

This page says where Trampo runs and is tested. A problem outside it is a known limit: it goes in an issue, and a
change to Trampo is not held up for it, unless it is a security problem. A team that runs Trampo somewhere else can propose adding it, with a
way to test it.

| | Supported | How it is tested |
| --- | --- | --- |
| Operating system | macOS and Linux | macOS by the people who use it; Linux in CI on every push |
| Python | 3.12 and later | CI runs 3.12; people run newer. That an older one is told so is tested in CI on 3.10 and 3.11 |
| git | 2.31 and later | CI runs its runner's git; people run their own. 2.31 is the oldest that takes `rev-parse --path-format`, which the scripts use throughout |
| Runtime | Claude Code | the hook wiring tests |
| Storage | `git` and `files` | both in the suite |

**Not supported:** Windows, git before 2.31 and Python before 3.12. Code that already handles one of them stays;
nothing is added for them, and only its security is reviewed.

**Under an older Python** each script ends with code 1 and one line, `Trampo needs Python 3.12 or later; this is
<version> at <path>`, checked down to 3.9. Three hooks differ:

| Hook | What it does under an older Python |
| --- | --- |
| The session hooks, the gate among them | Under 3.11 they still load and the gates work as before, but no script runs, so the workspace isn't synced: where a sync would start, the session start says so instead. Under 3.10 and older they can't load: every call goes through unchecked, and the person is told so once a session, at their first prompt |
| git's pre-push hook | Refuses every push with the line. It keeps the Python it was installed with, so after an upgrade start a session with 3.12 or later first on `PATH`, or run `prepush.py install <workspace>` with it |
| git's prepare-commit-msg hook | Prints the line and lets the commit go on |

A review judges a change against this page: an edge case that cannot happen on a supported setup is a note for an
issue, not a finding to fix in that change. The page narrows portability and edge-case findings only. A security
finding is judged as before, since crafted input reaches every setup, and an existing guard, the PowerShell ones
included, is still reviewed and never removed for being outside this page.

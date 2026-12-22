# Readiness: <run or item>   <date>   Verdict: READY | READY FOR <items> | NOT READY

## Capability checks
Each access or tool a worker needs, the read-only check that proved it, and the result. The worker credentials: the
probes under `run: probe_must_pass` and `run: probe_must_fail`, and what each gave.

## Hosts
One line per item: the hosts its work dials and no more, each one listed under `run: allowed_domains`.
`- <item>: <host>, <host>`, or `- <item>: none`. Dispatch gives the worker exactly its line and refuses an item with no line.

## Domain values
One line per item: each value its acceptance criteria leave open (a data source, the coverage, an edge case, a list's
contents, a default), with its answer or the default the owner accepted. `- <item>: <value>: <answer>; <value>: <answer>`,
or `- <item>: none`. Each open one is a line in the one ask below; dispatch refuses an item with no line or an unsettled one.

## Probes
One line per tool command an item's worker needs, run by `run.py probe <item> --worktree <dir>` under that worker's
sandbox before any dispatch: `- <item>: <command>`. Every failure goes in the one ask below.

## Questions
Numbered, each with a default.

## Answers
Who answered each, and where (a typed message, or an ask-slot reply by an approver).

## Accepted defaults
Questions the owner left to the default.

## Gates
Each gated action the run will reach, and who holds the yes.

## Left out
Items not ready and why.

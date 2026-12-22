# Review findings

Every finding on a change, from the implementer's self review before the push or from the review after it, one row
each. A class that keeps reaching the review after the push uncaught is a candidate standard for `standards.md`.
Severity is the review's word (BLOCKER, MAJOR, MINOR, NIT) or one the team maps under `severity:`; `event.py report`
counts a BLOCKER or MAJOR row the self review did not catch as an important finding that got past it, and a row with no
severity it knows as important too.

Family is one of these words, beside the free label in Class, which keeps the detail. Labels almost never repeat, so the
family is what makes a repeat countable. A row without one, or a log without the column, counts as before.

- `absence`: missing, failed, loading or partial data is shown or stored as a real value
- `bound`: something has no limit, or the limit misses a case (time, size, memory, retries)
- `bad-input`: unusual or hostile input, or a broken answer from another system, crashes, is wrongly accepted or wrongly refused
- `two-rules`: one rule or fact is worked out in two places that disagree, or a label or count says what the data does not
- `client-state`: a screen loses, keeps or overwrites state wrongly
- `weak-check`: a test or a CI step passes without proving what it says
- `other`: none of these fits; a word not in this list reads as `other` too

| Date | Item | Finding | Class | Severity | Caught by the self review | Source | Family |
| --- | --- | --- | --- | --- | --- | --- | --- |

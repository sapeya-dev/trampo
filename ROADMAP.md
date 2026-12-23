# Roadmap

What is planned and not built yet. An item here is not a promise of a date. Each one names what it adds and what it
waits on.

When two goals pull against each other, the order is **security, then quality, then velocity**.

## Now: make what is here work

No new features until these are closed. What comes after is planned then.

| What | Why |
| --- | --- |
| A workspace moves to a new version while a run is in progress (#248) | A team can't stop its run for an upgrade. A first real run is making the move |
| The review of a change request holds up in a real run (#248, #144) | A run refuses to close an item that no other session reviewed, and several reviewers don't fill the comments with the same finding |
| A clear stop under an old Python (#151) | Scripts fail late there, with a message that points elsewhere |

Not now: setup suggesting the review and QA settings (T136, the last open part of #81).

## On trial: unattended delivery for low-risk work (released in 0.9.0)

The card agent takes Green work through to ready for release with nobody at the keyboard, and a person still signs
every release.

- It is kept or dropped on the measured results, as any part was. The bar: kept if at least 14 of the first 20 Green
  items are signed unchanged (owner, 2026-12-16). `event.py report` prints the "green delivery:" line and reads the
  bar from `GREEN_BAR` in `core/scripts/event.py`, the one place it is written in code.
- What comes next is decided on that line. A fix round after a failed Green check, and a spec sign-off that lets Amber
  work through, wait on it.

## Later

Useful on one machine, not yet general enough for every team. Each waits on a team asking for it.

- A guard on load generators, so a test cannot be pointed at a shared or live system by mistake.
- A shared queue for heavy test runs, so parallel sessions on one machine do not starve each other.
- A notice to a person when the model's API fails mid-run, rather than a silent stop.

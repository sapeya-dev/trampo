# The ready-for-release gate

Before release a person signs every item, whatever its colour. Nothing is released unsigned.

## The signature

`release_gate.py --ws W sign ITEM COMMIT [--base main] [--repo R]` records the commit, the base branch, the commit the change is measured from and a digest of the exact change the item makes on top of that base. It refuses an agent's clone and a commit the shared remote does not hold.

A signature survives a merge of the base branch and nothing else. The carry is measured from the signed commit, never from the previous head, so two update rounds in a row keep it. The digest covers every byte of the diff except hunk line numbers and blob ids, so a change of indentation or line endings loses the signature. The base is read as the shared remote has it (`origin/<base>` after a fetch), never from a local branch, and the signed base must still be part of it. A head the remote does not hold carries nothing: the signature then holds only for the signed commit itself. The gate measures in the workspace's own repository and runs git in no worker checkout.

## The proof

Whatever its colour, and signed or not, an item waits while the proof posted on it is older than its newest shared commit, or no record says which commit that proof was for. The reason names the commit. Once the worker has written its proof anew, `run.py publish <item>`, or the agent's hand-over, posts it. An item with no posted proof is not held by this rule, since a person may have posted it by hand in their own session; in a run, `run.py merge` and `confirm` refuse an item whose `proof.md` was never posted.

## Green items

The gate also runs three checks on the head and records each pass or fail beside the signature: the tests pass on the exact head, the review agent finished a review at that exact head and the code host shows no open finding on it (an approval on the code host is not head-bound, so it does not stand in for the review; a team with no review agent gets Amber, never Green), and the test-environment proof names it and was first handed over with it, or after it. A failed check raises the item to Amber in its release record and a person is asked. A check missing from the record counts as failed.

A run's `confirm` comes before this gate. With no review agent it passes without a review by another session at the head, and says so in one line that names the review request and the head; `run: review_required: true` in `workspace.yaml` makes it refuse. A review done by hand satisfies `confirm` and not the Green check, which reads the review agent's record alone. It is on record as the end of a session of kind `review` that closed done with `--refs <review>,<head>`, or, for a helper the controller started, as a `spawn` line of kind `review` in the run's ledger with the helper's id, the outcome and the same `--refs`. The ledger's start, end and spawn lines say which assistant session wrote them (`sitting`) and under which item's worker (`bound`: the worker's variable, else a folder inside a bound item's checkout or its `sessions/<item>/`, so a person who reviews starts elsewhere, such as the workspace's top): they are declared, like the rest of the ledger, and not proven.

The one writer of that evidence is `release_gate.evidence`, run by the card agent's ready step. The gate reads nothing else, so an item whose evidence was never written waits with a plain reason and is never raised for it.

## Asking a person

When the gate cannot let a release go it asks a person and writes a blocker row (`release:<item>`) in the same step, once while the row is open. Outside people hours the ask is held with the rest and the row is still written. A gate that cannot read what it needs does the same, with that as the reason.

## Release days

`release_days:` in `workspace.yaml` takes the form of `people_hours:` (days, start, end, optional timezone), in the team's zone. It is `always` by default. A signature given outside it is warned of in the verdict, on the item and in the notice, and the release waits with "it was signed outside release days (<days>): a person signs it again inside them." There is no switch: the rule always blocks. With `release_days: always` nothing changes.

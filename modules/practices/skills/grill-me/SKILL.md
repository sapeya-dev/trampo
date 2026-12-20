---
name: grill-me
description: Question a person hard about a plan, design or decision, one question at a time with the answer you would pick, until every open point is agreed. Use for "grill me", "stress-test this", "poke holes in this plan", "challenge my design", "what am I missing".
---

# grill-me

Credit: written after the grilling skill by Matt Pocock (MIT licence), as Trampo's NOTICE file records.

Test a plan by asking about it, not by rewriting it. The person ends with the same plan or a better one, and with
every choice in it made on purpose.

## How it runs

1. **Map the plan first.** Read what the person gave you and anything it points to. List the decisions it rests on,
   the ones it states and the ones it takes for granted. Put them in the order they depend on each other: a choice
   that settles three others comes first.
2. **Ask one question per message.** Never a list. Each question names the decision, says why it matters, and gives
   the answer you would pick with one line of reasoning. The person accepts it, changes it or argues.
3. **Look it up instead of asking** when the answer is a fact: what the code does today, what a config holds, what a
   document says, how many records match. Read it, say what you found, and ask only about what it means for the plan.
4. **Leave decisions to the person.** What to build, what to give up, what risk to carry are theirs. You may push
   back once with a reason; after that, record their call and move on.
5. **Follow each answer where it leads.** An answer often opens a decision the map missed. Add it to the map in its
   place in the order, and keep going.
6. **Stop when the map is settled.** Every decision has an answer both of you accept, or is marked open with the
   person who will answer it.

## The questions worth asking

- What has to be true for this to work, and how would you know if it were not?
- What is the smallest version that would still be worth doing?
- What happens on the failure path: the timeout, the duplicate, the empty input, the half-finished run?
- Who else does this touch, and have they agreed?
- What would make you abandon it, and will you be watching for that?
- Which part is hardest to undo once it ships?

Ask the ones that apply to this plan. A question the plan already answers is noise.

## Rules

- **Do not act during the grilling.** No edits, no commands that change anything, no messages to anyone. Reading to
  answer a factual question is fine.
- **Do not act after it either until the person says so.** Agreement on the plan is not an instruction to carry it
  out.
- **No leading questions.** If you think the plan is wrong, say so and say why. Do not dress an objection as a
  question.
- **Keep your recommendation honest.** If you do not know what you would pick, say that, and say what would decide
  it.

## Closing

End with a short record the person can keep:

- each decision and the answer agreed, in dependency order;
- what changed from the plan as first written;
- what is still open, and who answers it.

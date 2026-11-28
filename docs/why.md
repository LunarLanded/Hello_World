# Why this exists

The Doomsday Clock isn't wrong. It's under-engineered for the job it is now
being asked to do, in five specific ways. Every design decision in this project
answers one of them.

## It has no resolution

One setting per year, announced each January. The clock **did not move during
the Cuban Missile Crisis** — October 1962 fell between announcements and had
resolved by the next one. An instrument that sleeps through the closest call in
its own subject area is not measuring. It is commentating.

*Answer: monthly cadence, plus [pre-registered triggers](triggers.md) that force
an off-cycle reading within 72 hours.*

## It shows no work

A board deliberates and a number appears. No published rubric means nothing to
check, nothing to argue with on the merits, and no way for a hostile reader to
reproduce the result.

*Answer: [the rubric is public and versioned](method.md), in git, and a hostile
analyst applying it to the same data must get the same number.*

## It has ratcheted

Seven minutes at the 1947 launch. Seventeen minutes in 1991, the furthest it has
ever been. Then a one-way slide: five minutes in 2007, two in 2018, 100 seconds
in 2020, 90 in 2023, 89 in 2025. Whatever the merits of each step, a gauge that
travels in one direction has stopped carrying information — and it has driven
itself into a corner, with almost nowhere left to go.

*Answer: the [reversibility ledger](reversibility.md) publishes, in advance, the
observable conditions that move each dial back.*

## Its metaphor is spent

"Seconds to midnight" was built for one thing: thermonuclear exchange, minutes
of warning, instant and total. Stretching it over climate, bio and "disruptive
technologies" shows the seams. Slow, grinding, partially-reversible degradation
has no midnight in that sense.

*Answer: midnight redefined as loss of correction capacity.*

## It conflates two kinds of catastrophe

Nuclear winter and democratic backsliding are both bad and they are not on the
same axis. One is an extinction-class event; the other is a régime you cannot
vote your way out of. Forcing them onto one hand means the hand says nothing
precise about either.

*Answer: [six dials](dials/index.md), independently readable, composited into
one headline with a published sensitivity table.*

---

## What the redefinition buys

> **Midnight is the loss of the capacity to correct course.**

- **Commensurability.** Nuclear war, runaway warming, an AI transition that
  concentrates power beyond challenge, and an electoral system that no longer
  transmits preference into a change of government are the *same failure*: the
  system loses the ability to notice it is going the wrong way and turn.
- **Range.** The old clock is jammed against midnight under the extinction
  reading. Under this one it has room, and the readings mean something specific.
- **Falsifiability.** Whether an executive complies with a final court order is
  a matter of record. Whether a losing party accepts a result is a matter of
  record. Whether a frontier model was deployed above a declared threshold
  without its required evaluation is a matter of record.
- **Durability.** An index built around one administration stops working when
  that administration ends, and reads as partisan while it lasts. An index built
  around *whether the office is constrained* works in every administration — and
  is far more damning when it fires.

The cost, stated plainly: you lose the visceral punch of "everybody dies." You
gain an instrument.

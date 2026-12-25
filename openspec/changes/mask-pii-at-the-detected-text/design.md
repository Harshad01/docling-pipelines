## Decisions

**Check the position in the operator, not in one provider.** Every provider goes through the operator, and a provider with right positions passes the check without a search.

**Mask every occurrence when the position is wrong.** A model that reports a name twice with wrong positions would otherwise lead to the same occurrence twice. Masking too much is the safer mistake: a short reported text can also be masked inside a longer word.

**The search ignores case, accent encoding and the kind of white space.** Models often return a name on one line that the document breaks over two, and a PDF can store an accent as its own character.

**A detection that cannot be placed fails the document.** It has no position and its text is not found. This was already an error, and passing the document on would leave known personal data readable.

**Find all places before masking.** Masks keep the length of the text, so all places stay right while they are masked one after another. Searching in text that is already partly masked would miss overlapping detections, such as a name inside an email address.

**Parts add up to the document.** Joined together they give the document again, so the place of a part is the length of the parts before it.

## Risks

- A model that does not report personal data at all is not helped by this change.
- If a model changes the text it reports, for example by correcting a spelling, the text is not found. The operator then uses the reported position and logs a warning.

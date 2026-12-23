# Tasks

## 1. Value checks

- [ ] 1.1 [backend] (1 h) Read currency codes and units from closed lists and let a percent sign win; verify with unit tests for the scenarios of "Currency and unit are read strictly"

## 2. Quotes and participants

- [ ] 2.1 [backend] (2 h) Extend short quotes to the table row, line or form block; test repeated quotes, a value of another row, two fitting places, a second party and exact offsets
- [ ] 2.2 [backend] (1 h) Keep participants that are not admitted as words; test accepted, missing and failed cases

## 3. Headings

- [ ] 3.1 [backend] (1 h) Add `contextualize` to the chunker with metadata, validation and documentation; test both values and the invalid combinations

## 4. Measure

- [ ] 4.1 [backend] (2 h) Replay the same model answers with the old and the new checks on invoices, contracts and other document types; report accepted facts per type
- [ ] 4.2 [backend] (2 h) Judge a sample of the newly accepted facts against their source without showing how they were accepted. At most 5% may be false
- [ ] 4.3 [backend] (1 h) Plant wrong values and names in true facts. No wrong value or name that is caught today may pass
- [ ] 4.4 [backend] (1 h) Compare the seller names found with and without `contextualize`; at least 20 of 24 must be found

## 5. Close

- [ ] 5.1 [backend] (1 h) Update the operator documentation and its list of known limits
- [ ] 5.2 [backend] (1 h) Run the unit tests of the operator, the chunker and the graph, `openspec validate improve-kg-extraction-quality --strict`, and pre-commit on the changed range

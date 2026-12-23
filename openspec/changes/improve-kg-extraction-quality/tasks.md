# Tasks

## 1. Checks

- [x] 1.1 [backend] (1 h) Read currency codes and units strictly and let a percent sign win; verify with unit tests for the scenarios of "Currency and unit are read strictly"
- [x] 1.2 [backend] (1 h) Keep participants that were dropped as `label` or `value` as words; test accepted, missing, swapped, pronoun and failed cases

## 2. Quotes

- [x] 2.1 [backend] (2 h) Extend short quotes to the table row, sentence or form block; test repeated quotes, a value of another row, a missing value, two fitting places and exact offsets
- [x] 2.2 [backend] (1 h) Follow the column on the page in forms; test two columns, two parties in one column, a party below the value, and forms without positions

## 3. Measure

- [x] 3.1 [backend] (2 h) Replay the same model answers with the old and the new checks on invoices and at least ten other document types; report accepted facts per set
- [x] 3.2 [backend] (2 h) Judge the newly accepted facts against their source without showing how they were accepted. At most 5% may be false
- [ ] 3.3 [backend] (1 h) Plant wrong values and wrong names in true facts. Aim: nothing that is caught today passes. Measured, aim not met: 26 of 9,259 pass, see the design

## 4. Close

- [x] 4.1 [backend] (1 h) Update the operator documentation, its flag reasons and its known limits
- [x] 4.2 [backend] (1 h) Run the unit tests of the operator and the graph, `openspec validate improve-kg-extraction-quality --strict`, and pre-commit on the changed range

# Verification: knowledge graph extraction planning

This check covers the proposal, design, backend capability, frontend properties-panel delta and task list.
The change uses the spec-driven workflow. All four planning artifact groups are present.

## Summary

| Dimension | Result |
|---|---|
| Completeness | 47 implementation tasks remain pending; 43 added requirements and 130 scenarios are present |
| Correctness | Planning contracts checked; implementation and scenario execution not verified because no implementation exists |
| Coherence | Text, JSON, diagnostics and grade contracts agree across this change; code/design adherence and code pattern consistency not verified |

## Planning checks performed

- Strict change validation passes.
- Read the concrete files from the status/apply context and inspected upstream chunk emission, configured JSON
  output declaration, flow-validation warnings, canvas validation results and the `input_features` map key.
- Model input and every quote use the emitted plain chunk string, including configured contextualization.
- Configured JSON production is checked through flow validation; static feature declarations do not prove it.
  Runtime missing structure is a separate warning, and otherwise valid settings remain saveable.
- Optional `content_json` is declared. Structured rows with absent/unloadable JSON or unresolved native refs
  fail explicitly per document; ordinary text-only rows continue with a reported missing-structure condition.
- Literal attributes, temporal data and code diagnostics use the accepted three-root envelope. Its JSON fixture
  was parsed and checked: colliding class names retain independent values beside all diagnostic arrays.
- The chunk grade comes directly from `structure.low_grade`, without a second page-grade calculation.
- Relative links, whitespace, bounded layer-tagged tasks and self-contained wording checks pass.
- No product implementation of the new extraction symbol was found in source/tests. No product tests, build,
  live model/store call, conversion or quality evaluation was run.

## Critical implementation work before archive

Pending implementation tasks are intentional in this planning-only change, not additional planning defects.
Complete every listed task during the apply phase before archive; do not mark tasks complete merely because
planning validation passed.

- Complete task 1.1 in [the task list](tasks.md) (line 7); verify the result stated in that task.
- Complete task 1.2 in [the task list](tasks.md) (line 8); verify the result stated in that task.
- Complete task 1.3 in [the task list](tasks.md) (line 9); verify the result stated in that task.
- Complete task 1.4 in [the task list](tasks.md) (line 10); verify the result stated in that task.
- Complete task 1.5 in [the task list](tasks.md) (line 11); verify the result stated in that task.
- Complete task 1.6 in [the task list](tasks.md) (line 12); verify the result stated in that task.
- Complete task 1.7 in [the task list](tasks.md) (line 14); verify the result stated in that task.
- Complete task 1.8 in [the task list](tasks.md) (line 15); verify the result stated in that task.
- Complete task 2.1 in [the task list](tasks.md) (line 19); verify the result stated in that task.
- Complete task 2.2 in [the task list](tasks.md) (line 20); verify the result stated in that task.
- Complete task 2.3 in [the task list](tasks.md) (line 21); verify the result stated in that task.
- Complete task 2.4 in [the task list](tasks.md) (line 22); verify the result stated in that task.
- Complete task 2.5 in [the task list](tasks.md) (line 23); verify the result stated in that task.
- Complete task 2.6 in [the task list](tasks.md) (line 24); verify the result stated in that task.
- Complete task 2.7 in [the task list](tasks.md) (line 25); verify the result stated in that task.
- Complete task 2.8 in [the task list](tasks.md) (line 26); verify the result stated in that task.
- Complete task 3.1 in [the task list](tasks.md) (line 30); verify the result stated in that task.
- Complete task 3.2 in [the task list](tasks.md) (line 31); verify the result stated in that task.
- Complete task 3.3 in [the task list](tasks.md) (line 32); verify the result stated in that task.
- Complete task 3.4 in [the task list](tasks.md) (line 33); verify the result stated in that task.
- Complete task 3.5 in [the task list](tasks.md) (line 34); verify the result stated in that task.
- Complete task 3.6 in [the task list](tasks.md) (line 35); verify the result stated in that task.
- Complete task 3.7 in [the task list](tasks.md) (line 37); verify the result stated in that task.
- Complete task 3.8 in [the task list](tasks.md) (line 39); verify the result stated in that task.
- Complete task 3.9 in [the task list](tasks.md) (line 40); verify the result stated in that task.
- Complete task 3.10 in [the task list](tasks.md) (line 41); verify the result stated in that task.
- Complete task 4.1 in [the task list](tasks.md) (line 45); verify the result stated in that task.
- Complete task 4.2 in [the task list](tasks.md) (line 46); verify the result stated in that task.
- Complete task 4.3 in [the task list](tasks.md) (line 47); verify the result stated in that task.
- Complete task 4.4 in [the task list](tasks.md) (line 48); verify the result stated in that task.
- Complete task 4.5 in [the task list](tasks.md) (line 49); verify the result stated in that task.
- Complete task 4.6 in [the task list](tasks.md) (line 50); verify the result stated in that task.
- Complete task 5.1 in [the task list](tasks.md) (line 54); verify the result stated in that task.
- Complete task 5.2 in [the task list](tasks.md) (line 55); verify the result stated in that task.
- Complete task 5.3 in [the task list](tasks.md) (line 56); verify the result stated in that task.
- Complete task 5.4 in [the task list](tasks.md) (line 57); verify the result stated in that task.
- Complete task 5.5 in [the task list](tasks.md) (line 58); verify the result stated in that task.
- Complete task 6.1 in [the task list](tasks.md) (line 62); verify the result stated in that task.
- Complete task 6.2 in [the task list](tasks.md) (line 63); verify the result stated in that task.
- Complete task 6.3 in [the task list](tasks.md) (line 64); verify the result stated in that task.
- Complete task 6.4 in [the task list](tasks.md) (line 65); verify the result stated in that task.
- Complete task 6.5 in [the task list](tasks.md) (line 66); verify the result stated in that task.
- Complete task 6.6 in [the task list](tasks.md) (line 67); verify the result stated in that task.
- Complete task 6.7 in [the task list](tasks.md) (line 68); verify the result stated in that task.
- Complete task 6.8 in [the task list](tasks.md) (line 69); verify the result stated in that task.
- Complete task 6.9 in [the task list](tasks.md) (line 70); verify the result stated in that task.
- Complete task 6.10 in [the task list](tasks.md) (line 71); verify the result stated in that task.

Requirement implementations remain absent; implement the behavior and its scenarios during apply:

- **Built-in pure extraction operator** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 9).
- **Document-row Arrow input** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 24).
- **Structure and model text remain separate** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 39).
- **Additive stable Arrow output** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 50).
- **Field-level Arrow payload** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 65).
- **Literal fields cannot overwrite diagnostics** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 101).
- **Source-backed party roles and descriptive types** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 134).
- **Source-backed payload references** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 141).
- **Fact sources compose without modes** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 152).
- **Template source is explicitly deferred** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 171).
- **Flow validation checks configured JSON production** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 178).
- **Structured rows require resolvable source JSON** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 193).
- **Structure facts use native relationships** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 212).
- **Region elements are grouped for the model** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 231).
- **List lead-in reaches a continuing chunk** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 242).
- **Table-of-contents chunks make no call** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 249).
- **Bounded table-shape check** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 256).
- **Table continued across pages keeps its header** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 287).
- **Table facts preserve real cells and chunk ownership** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 298).
- **A table row is quoted as one span** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 313).
- **One admission check for all names** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 328).
- **Admission runs in bounded batches** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 347).
- **Parties and aliases remain document-scoped** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 358).
- **Unicode spaces are normalized** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 385).
- **Every fact has an honest anchor** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 392).
- **Quotes are checked against the producing chunk** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 403).
- **Flagged evidence remains inspectable** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 422).
- **Every asserted date and number is checked in code** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 433).
- **Normalized comparison preserves value and precision** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 456).
- **Identifiers and regional number formats** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 475).
- **Value-check failures remain inspectable** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 494).
- **Complete per-chunk outcomes** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 501).
- **Document failures do not stop the run** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 516).
- **Standard metadata and useful extraction counts** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 527).
- **Identical statements retain all document evidence** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 542).
- **Per-chunk page grade is reported, not judged** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 557).
- **Document cards add no evidence** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 576).
- **Small provider-independent configuration** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 607).
- **KG Extract operator palette registration and parameter definition** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 5).
- **KG Extract configuration panel** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 16).
- **KG Extract required-field validation gating and value range checks** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 31).
- **Upstream Docling JSON flow validation warning** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 46).
- **KG Extract panel accessibility and keyboard navigation** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 65).

## Scenario execution not verified

No scenario has implementation/test evidence yet. Add focused execution coverage for each during apply:

- **Same document arrives again** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 12).
- **Edited document arrives** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 16).
- **Obsolete settings are supplied** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 20).
- **Memory and memmap agree** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 27).
- **Missing chunks** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 31).
- **Malformed chunk identity** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 35).
- **Plain chunks from a document decoded as DocLang** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 42).
- **Emitted chunk text remains authoritative** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 46).
- **No facts in a batch** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 53).
- **Preserve upstream data** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 57).
- **Recompute an existing payload** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 61).
- **Declared nested output schema** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 68).
- **Source reference locators** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 85).
- **Rejected references stay diagnostic** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 89).
- **Inconsistent source identity** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 93).
- **Document validation has no usable chunks** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 97).
- **Class field collides with a diagnostic name** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 104).
- **No temporal value or diagnostics** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 126).
- **Code checks only asserted payload values** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 130).
- **Unsupported party role** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 137).
- **Dangling model role** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 144).
- **No recoverable role value** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 148).
- **Unclassified document** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 155).
- **Classified document** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 159).
- **Upstream entity hint lacks evidence** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 163).
- **Class schema cannot be loaded** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 167).
- **Template source requested before implementation** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 174).
- **Declared JSON feature without requested output** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 181).
- **Configured JSON output** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 185).
- **External source has no confirmed JSON configuration** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 189).
- **Structured row lacks JSON** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 196).
- **Structured row has malformed JSON** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 200).
- **Native reference is unresolved** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 204).
- **Text-only row has no structure or JSON** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 208).
- **Form region alone** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 215).
- **Native list** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 219).
- **Checkbox state without field link** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 223).
- **Runtime structure is missing** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 227).
- **Labels and values separated in reading order** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 234).
- **Element outside a region** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 238).
- **Obligation list continues into the next chunk** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 245).
- **Contents page** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 252).
- **False Docling header flag** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 259).
- **Several tables** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 263).
- **Long document with many tables** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 267).
- **Uncertain shape** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 271).
- **Shape check fails** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 275).
- **Provider context-limit error** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 279).
- **No table** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 283).
- **Two-page table** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 290).
- **Invalid continuation target** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 294).
- **Merged financial cell** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 301).
- **Table continuation** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 305).
- **Section heading in table** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 309).
- **Line item row** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 316).
- **Cells out of order in the chunk text** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 320).
- **Empty cells** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 324).
- **Company proposed by table code** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 331).
- **Generic heading and amount** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 335).
- **Unknown type and specific referent** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 339).
- **Admission step fails** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 343).
- **Long document** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 350).
- **One batch hits a context limit** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 354).
- **Defined party** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 361).
- **Alias proposal call count** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 365).
- **Alias conflict** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 369).
- **Same alias in different documents** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 373).
- **Pronoun or unsupported expansion** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 377).
- **Parent and subsidiary** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 381).
- **No-break spaces in a name** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 388).
- **Literal field without entity** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 395).
- **Relation has an admitted party** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 399).
- **Invented quote** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 406).
- **Context-only quote** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 410).
- **Structure text is not a contiguous quote** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 414).
- **Whitespace variation** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 418).
- **Quoted claim has a validation problem** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 425).
- **Flag audit** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 429).
- **Real quote with invented number** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 436).
- **Equivalent number formats** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 440).
- **Code source follows the same check** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 444).
- **Values cannot be borrowed across evidence** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 448).
- **No numeric or date claim** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 452).
- **Ambiguous separator** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 459).
- **Equivalent calendar dates** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 463).
- **Insufficient date precision** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 467).
- **Invalid or unsupported value** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 471).
- **Leading zeros** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 478).
- **Indian digit grouping** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 482).
- **Currency suffix** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 486).
- **Scale word** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 490).
- **Value check fails without a document-stage error** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 497).
- **Valid empty extraction** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 504).
- **Broken model answer** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 508).
- **Provider timeout** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 512).
- **Partial document failure** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 519).
- **New invocation after failure** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 523).
- **Mixed result** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 530).
- **Empty table** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 534).
- **Standard metadata field names** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 538).
- **Repeated fact across chunks and sources** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 545).
- **Same wording in different documents** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 549).
- **Similar wording and conflicting interpretations** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 553).
- **Failed chunk on a poor page** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 560).
- **Weak page graded fair** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 564).
- **No page grade** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 568).
- **Upstream count stays upstream** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 572).
- **Card invents party** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 579).
- **Card attempts new field fact** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 583).
- **Card input on a long document** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 587).
- **Card call fails** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 591).
- **Card selects a value-checked date** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 595).
- **Card proposes an unchecked or failing date** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 599).
- **Card consumer in this change** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 603).
- **Provider changes** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 610).
- **Invalid configuration** in [the capability contract](specs/backend/kg-extract-operator/spec.md) (line 614).
- **Palette entry rendered in Extract category** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 8).
- **Parameter definition schema loaded** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 12).
- **Panel renders with initial node configuration** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 19).
- **Provider selection displays provider fields** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 23).
- **Column mappings and extraction parameters** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 27).
- **Missing required model name disables Save** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 34).
- **Out-of-range temperature or batch characters** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 38).
- **Valid configuration enables Save** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 42).
- **JSON feature declared but output not configured** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 49).
- **Configured JSON output clears the warning** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 53).
- **Actual feature map key** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 57).
- **Advisory warning does not gate valid settings** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 61).
- **Keyboard navigation across form controls** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 68).
- **Accessible labels and error announcements** in [the capability contract](specs/frontend/properties-panel/spec.md) (line 72).

## Final assessment

Planning validation and the targeted contract assertions pass. No assigned planning correction was refused.
Implementation completeness, requirement implementation mapping, scenario execution, design adherence and code
pattern consistency remain unverified because this task changes planning only. Runtime and measured quality
checks were not run. This is ready for maintainer assessment of the updated plan, not for archive.

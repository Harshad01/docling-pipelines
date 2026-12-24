# Design

## Context

`kg_extract` asks a model for facts and checks each one in code. Every participant must be in the quote, in the order of the quote. The prompt also says that two names near each other are no fact. All of this stays.

An invoice of the test library starts like this:

```text
Orchard Lane Ltd
Bill to: M. Reyes
Invoice number: 4471
```

The model lists both names as entities. It writes "The invoice is billed to M. Reyes", because the text says so. Nothing in words says who sent it, so the seller often gets no fact.

## Goals / Non-Goals

**Goals:** the issuer of a document is linked to it, for any document type; the other facts do not get worse.

**Non-Goals:** as in the proposal.

## Decisions

### 1. Say it in the prompt, not in code

Code could link the first company of a document. That is a guess: letters can start with the recipient, and a contract starts with several parties. The model reads the page and can tell a letterhead from an address field. Code still checks what it proposes.

### 2. One separate fact with one participant

A first version only asked for the fact. The model then put the issuer into nearly every fact, such as "The invoice issued by Orchard Lane Ltd is due on 15 August". The quote "Due date: 15 August" does not hold the name, so the checks rejected these facts. On 40 invoices the accepted facts fell from 683 to 543. So the prompt now asks for one separate fact and tells the model to leave the name out of the others.

Only the issuer is a participant, because other names can stand between the letterhead and the number. With two participants the order check would reject the fact.

### 3. No rule for signatures

A version that also asked who signed a document wrote "X signed the Agreement" for contracts with empty signature lines. The rule was dropped. The prompt now says that a party named only in the text or in a signature block is not in a letterhead. Without this sentence, one of four contracts got two false issuers.

### 4. No fact for every named thing

A rule that every entity needs a fact was considered. In 40 contracts, 65 of 2,807 entities have none. Many of these are section numbers, addresses and bare lists of names, where a forced fact would say nothing.

## Measured result

One model, one run each. "Before" is version 2 of the prompt on the same documents: for invoices and contracts a complete run of the library, for the mixed set a run of its own.

| Documents | | Before | Now |
|---|---|---|---|
| 150 invoices | with an accepted fact about their seller | 89 | 148 |
| | accepted facts | 2,585 of 2,806 | 2,805 of 2,835 |
| 8 contracts | accepted facts | 426 of 603 | 457 of 618 |
| | false issuers among the accepted facts | 0 | 0 |
| 34 receipts, forms, tax papers, articles and contracts | accepted facts | 667 of 875 | 651 of 877 |
| | false issuers among the accepted facts | 0 | 0 |

No issuer fact of the 150 invoices names another company than the seller. The issuers of the contracts and of the mixed set were found by a word search and read by hand.

## Risks / Trade-offs

- **The invoices come from four layouts.** Real letterheads differ more. The mixed set covers some of this, but it is small.
- **The rule was tuned on the same invoices.** The final wording was measured on all 150, of which 40 were used to compare wordings.
- **A model answers differently each time.** Between the two runs, single contracts have from 26 fewer to 36 more accepted facts. Small differences in the table say little.
- **A logo is no text.** Without the name in the chunk there is no right issuer fact. If a letter then starts with its recipient, the model can take the recipient for the issuer. The same can happen with a client name on a cover page or a company name above an article. The measured documents hold no such case, and letters and certificates were not measured at all.
- **How many issuers are found outside of invoices is not measured.** For the other documents only false issuers and accepted facts were counted.
- **A short name of the issuer.** A fact that names the issuer by a defined short name is still accepted, but the model could now leave the issuer out of it.
- **Other models.** Only one model was measured. The rule names no model.

## Migration

No stored format changes. A library gets the new facts when its flow runs again. Documents that did not change must be processed again for this.

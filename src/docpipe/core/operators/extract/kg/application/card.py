# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The document card: one short call over a bounded list of accepted entities and facts.

The card adds no evidence. Entity and fact ids it names must exist in what the call was shown, and a date is
selected only when its fact passed every date check in code.
"""

from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.extract.kg.application.answer_json import ResponseError
from docpipe.core.operators.extract.kg.application.answer_parsers import parse_card
from docpipe.core.operators.extract.kg.application.answer_schemas import CARD_FORMAT
from docpipe.core.operators.extract.kg.application.facts import FinalFact
from docpipe.core.operators.extract.kg.application.model_calls import AskModel
from docpipe.core.operators.extract.kg.application.prompts import CARD_ITEM_LIMIT, load_prompt, render_card_message


@dataclass
class CardResult:
    """The card record, or None, with the warnings and the number of model calls made."""

    card: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)
    calls: int = 0


def build_card(
    *, ask: AskModel, document_type: str | None, entities: list[dict[str, Any]], facts: list[FinalFact]
) -> CardResult:
    """Ask for the card of a document. Nothing is asked when there is no accepted evidence to summarize."""
    accepted = [fact for fact in facts if fact.accepted][:CARD_ITEM_LIMIT]
    shown = entities[:CARD_ITEM_LIMIT]
    result = CardResult()
    if not accepted and not shown:
        return result
    entity_ids = {f"e{number}": entity for number, entity in enumerate(shown, start=1)}
    fact_ids = {f"f{number}": fact for number, fact in enumerate(accepted, start=1)}
    lines = [_entity_line(card_id=card_id, entity=entity) for card_id, entity in entity_ids.items()]
    lines += [_fact_line(card_id=card_id, fact=fact) for card_id, fact in fact_ids.items()]
    result.calls = 1
    try:
        answer = parse_card(
            text=ask(
                system=load_prompt(name="card"),
                user=render_card_message(document_type=document_type, lines=lines),
                answer_format=CARD_FORMAT,
            )
        )
    except Exception as error:  # a failed card never discards the extraction
        reason = "malformed answer" if isinstance(error, ResponseError) else type(error).__name__
        result.warnings.append(f"document card failed: {reason}")
        return result
    parties = _known(ids=answer.party_ids, known=entity_ids, what="party", result=result)
    dates = _known(ids=answer.date_ids, known=fact_ids, what="date fact", result=result)
    eligible = [card_id for card_id in dates if fact_ids[card_id].has_checked_date]
    if len(eligible) != len(dates):
        result.warnings.append("document card named a date fact without a passing date check; it was omitted")
    result.card = {
        "kind": document_type or answer.kind,
        "title": answer.title,
        "summary": answer.summary,
        "party_entity_ids": [entity_ids[card_id]["entity_id"] for card_id in parties],
        "date_fact_ids": [fact_ids[card_id].record["fact_id"] for card_id in eligible],
        "generated_text": bool(answer.title or answer.summary),
    }
    return result


def _entity_line(*, card_id: str, entity: dict[str, Any]) -> str:
    """Render one entity: its name, type and party roles."""
    notes = [entity["entity_type"]] if entity["entity_type"] else []
    if entity["party_roles"]:
        notes.append(f"party role: {', '.join(entity['party_roles'])}")
    return f"ENTITY {card_id}: {entity['name']}" + (f" ({'; '.join(notes)})" if notes else "")


def _fact_line(*, card_id: str, fact: FinalFact) -> str:
    """Render one accepted fact. A fact with a checked date is offered as a DATE line with its time text."""
    statement = fact.record["statement"]
    if not fact.has_checked_date:
        return f"FACT {card_id}: {statement}"
    return f"DATE {card_id}: {statement}" + (f" [{fact.time}]" if fact.time else "")


def _known(*, ids: list[str], known: dict[str, Any], what: str, result: CardResult) -> list[str]:
    """Keep the ids the call was shown. Others are omitted with a warning, never turned into entities or facts."""
    kept = [card_id for card_id in dict.fromkeys(ids) if card_id in known]
    if len(kept) != len(dict.fromkeys(ids)):
        result.warnings.append(f"document card named a {what} that was not shown; it was omitted")
    return kept

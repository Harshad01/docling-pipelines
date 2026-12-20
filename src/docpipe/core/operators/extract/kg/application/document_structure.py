# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Native Docling structure of one document: its JSON, resolved refs, regions, lead-ins, tables and checkboxes."""

from dataclasses import dataclass
from typing import Any

from docling_core.types.doc import DoclingDocument, RefItem

from docpipe.core.operators.extract.kg.application.prompts import RegionLine
from docpipe.core.operators.extract.kg.application.text_matching import contains_folded
from docpipe.core.operators.extract.kg.domain.models import DocumentInput
from docpipe.core.operators.graph.domain.models import SourceChunk

CODE_JSON_MISSING = "structure_json_missing"
CODE_JSON_UNLOADABLE = "structure_json_unloadable"
CODE_REF_UNRESOLVED = "structure_ref_unresolved"
LABEL_DOCUMENT_INDEX = "document_index"
LABEL_TABLE = "table"
_CHECKBOX_LABELS = ("checkbox_selected", "checkbox_unselected")


class StructureError(ValueError):
    """The document's native structure cannot be used. `code` names the reason; the text never quotes content."""

    def __init__(self, *, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass(frozen=True)
class TableInfo:
    """One native table: where its cells are carried and which chunks hold its text."""

    ref: str
    owner_chunk: int
    num_rows: int
    cells: tuple[dict[str, Any], ...]
    chunks: tuple[int, ...]


@dataclass(frozen=True)
class Checkbox:
    """One checkbox element with its own option text and state."""

    chunk: int
    ref: str
    text: str
    checked: bool


class DocumentStructure:
    """Resolves the native structure of a document against its `content_json`."""

    def __init__(self, *, chunks: tuple[SourceChunk, ...], document: DoclingDocument | None) -> None:
        self._chunks = chunks
        self._document = document

    @classmethod
    def load(cls, *, document: DocumentInput) -> "DocumentStructure":
        """Load the JSON once and resolve every consumed ref before any model call.

        Raises:
            StructureError: When structure is present but its JSON is missing, unloadable or lacks a referenced item.
        """
        if not any(chunk.structure for chunk in document.chunks):
            return cls(chunks=document.chunks, document=None)
        if document.content_json is None:
            raise StructureError(code=CODE_JSON_MISSING)
        try:
            loaded = DoclingDocument.model_validate_json(document.content_json)
        except (ValueError, IndexError, KeyError, TypeError, AttributeError) as error:
            raise StructureError(code=CODE_JSON_UNLOADABLE) from error
        structure = cls(chunks=document.chunks, document=loaded)
        structure._resolve_all()
        return structure

    @property
    def structured(self) -> bool:
        """Tell whether any chunk carries native structure."""
        return self._document is not None

    def element_text(self, *, ref: str) -> str:
        """Return the text of a native element, or an empty string for items without text."""
        item = self._resolve(ref=ref, chunk=-1)
        return str(getattr(item, "text", "") or "")

    def is_table_of_contents(self, *, chunk: SourceChunk) -> bool:
        """Tell whether every element of a chunk is a table-of-contents entry."""
        elements = (chunk.structure or {}).get("elements") or []
        return bool(elements) and all(element["label"] == LABEL_DOCUMENT_INDEX for element in elements)

    def lead_in(self, *, chunk: SourceChunk) -> str | None:
        """Return the sentence introducing list items that continue from an earlier chunk, if any."""
        elements = (chunk.structure or {}).get("elements") or []
        own_refs = {element["ref"] for element in elements}
        for element in elements:
            info = element.get("list_info")
            if info and info.get("lead_in_ref") and info["lead_in_ref"] not in own_refs and info.get("lead_in_text"):
                return str(info["lead_in_text"])
        return None

    def region_blocks(self, *, chunk: SourceChunk) -> list[list[RegionLine]]:
        """Return each region of a chunk as its elements in reading order, with text and page position."""
        structure = chunk.structure or {}
        sizes = {page["page_no"]: (page.get("width"), page.get("height")) for page in structure.get("pages") or []}
        regions: dict[str, list[RegionLine]] = {}
        for element in structure.get("elements") or []:
            region_ref = element.get("region_ref")
            text = self.element_text(ref=element["ref"]) if region_ref else ""
            if region_ref and text.strip():
                regions.setdefault(region_ref, []).append(_region_line(element=element, text=text, sizes=sizes))
        return list(regions.values())

    def refs_in_quote(self, *, chunk: SourceChunk, quote: str) -> tuple[str, ...]:
        """Return the refs of the region elements a quote contains, each followed by its region ref."""
        refs: dict[str, None] = {}
        for element in (chunk.structure or {}).get("elements") or []:
            region_ref = element.get("region_ref")
            if region_ref and contains_folded(text=quote, needle=self.element_text(ref=element["ref"])):
                refs[element["ref"]] = None
                refs[region_ref] = None
        return tuple(refs)

    def tables(self) -> list[TableInfo]:
        """Return the distinct tables in document order. Cells sit on the first chunk that owns the table."""
        owners: dict[str, int] = {}
        cells: dict[str, tuple[int, dict[str, Any]]] = {}
        holders: dict[str, list[int]] = {}
        for chunk in self._chunks:
            structure = chunk.structure or {}
            for table in structure.get("tables") or []:
                cells.setdefault(table["ref"], (chunk.sequence, table))
            for element in structure.get("elements") or []:
                if element["label"] == LABEL_TABLE:
                    owners.setdefault(element["ref"], chunk.sequence)
                    holders.setdefault(element["ref"], []).append(chunk.sequence)
        tables = []
        for ref, (owner, table) in cells.items():
            tables.append(
                TableInfo(
                    ref=ref,
                    owner_chunk=owner,
                    num_rows=table["num_rows"],
                    cells=tuple(table["cells"]),
                    chunks=tuple(holders.get(ref, [owner])),
                )
            )
        return sorted(tables, key=lambda table: table.owner_chunk)

    def checkboxes(self) -> list[Checkbox]:
        """Return every checkbox element with its own option text."""
        boxes = []
        for chunk in self._chunks:
            for element in (chunk.structure or {}).get("elements") or []:
                if element["label"] in _CHECKBOX_LABELS and element.get("checked") is not None:
                    text = self.element_text(ref=element["ref"]).strip()
                    boxes.append(
                        Checkbox(chunk=chunk.sequence, ref=element["ref"], text=text, checked=element["checked"])
                    )
        return boxes

    def _resolve_all(self) -> None:
        """Resolve every element, region, table and lead-in ref of the document."""
        for chunk in self._chunks:
            structure = chunk.structure or {}
            for element in structure.get("elements") or []:
                self._resolve(ref=element["ref"], chunk=chunk.sequence)
                for ref in (element.get("region_ref"), (element.get("list_info") or {}).get("lead_in_ref")):
                    if ref:
                        self._resolve(ref=ref, chunk=chunk.sequence)
            for ref in [region["ref"] for region in structure.get("regions") or []] + [
                table["ref"] for table in structure.get("tables") or []
            ]:
                self._resolve(ref=ref, chunk=chunk.sequence)

    def _resolve(self, *, ref: str, chunk: int) -> Any:
        """Return the item a ref points to."""
        if self._document is None:
            raise StructureError(code=CODE_JSON_MISSING)
        try:
            return RefItem(cref=ref).resolve(self._document)
        except (AttributeError, IndexError, ValueError, TypeError) as error:
            raise StructureError(code=CODE_REF_UNRESOLVED, detail=f"chunk {chunk} ref {ref}") from error


def _region_line(*, element: dict[str, Any], text: str, sizes: dict[int, tuple[Any, Any]]) -> RegionLine:
    """Place an element on its page in whole percent of the page height and width."""
    boxes = element.get("provenance") or []
    if not boxes:
        return RegionLine(page=None, top=None, left=None, text=text.strip())
    box = boxes[0]
    width, height = sizes.get(box["page_no"], (None, None))
    if not width or not height:
        return RegionLine(page=box["page_no"], top=None, left=None, text=text.strip())
    top_distance = height - box["t"] if box["coord_origin"] == "BOTTOMLEFT" else box["t"]
    return RegionLine(
        page=box["page_no"],
        top=round(100 * top_distance / height),
        left=round(100 * box["l"] / width),
        text=text.strip(),
    )

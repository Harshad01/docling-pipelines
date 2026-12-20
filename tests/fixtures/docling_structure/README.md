# Docling structure fixtures

Results recorded from docling-serve 1.38.2 (docling 2.151.1, docling-core 2.107.1) for the small documents in
`sources/`. Each `<source file name>.result.json` is the v1 convert result (`POST /v1/convert/file/async`, then
`GET /v1/result/<task>`) requested with `to_formats` `md`, `json` and `doclang`. PDFs were converted with
`do_pdf_heading_hierarchy: true`. The Docling JSON artifact is `document.json_content` and the DocLang artifact is
`document.doclang_content`; they are not stored a second time.

What the recording showed:

- `confidence` is a top-level key of the result (same level as `document`). It has document scores and grades and a
  `pages` map keyed by page number as a string (`"1"`). The Office files report grade `unspecified` and an empty `pages`.
- The `json_content` schema version is 1.11.0 and loads with the locked docling-core.
- Docling JSON items carry no reading-order thread id.
- `invoice.pdf.result.json` has `key_value_area` and `form_area` groups and one selected and one unselected checkbox.
- `checklist.docx.result.json` has a nested list and inline groups; Docling keeps the two checkbox characters as plain
  `text`, so DOCX has no checkbox items.
- `stock.xlsx.result.json` has a table on the `invisible` content layer.
- `bill.pdf.result.json`: Docling reads the text of the bill picture through OCR and returns it as one `text` item.
- `table.pdf.result.json` and `contract.pdf.result.json`: Docling does not flag row headers or row sections, and does
  not detect a nested list in the PDF; the tests that need those build the document by hand.

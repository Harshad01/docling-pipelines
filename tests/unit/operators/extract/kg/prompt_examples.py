# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Worked examples of the five prompts: the user message sent and the answer a model is expected to give, in the notation of `notation.py`."""

# Taken from the prompt drafts of the design, so the prompts, parsers and fixtures stay in step.

LEASE_INPUT = '<<CHUNK 4>>\nHEADING: 1 Parties\nCONTEXT: ...signed in two copies.\nTEXT:\nThis lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee"). The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025. The Lessee may not sublet the unit.\n<<END CHUNK 4>>\n\n<<CHUNK 5>>\nHEADING: 1 Parties\nTEXT:\nPage 2 of 6\n<<END CHUNK 5>>\n'
LEASE_ANSWER = 'ENTITY|e1|4|Acme Corp|company|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\nENTITY|e2|4|TenantCo|company|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\nENTITY|e3|4|Unit 12|rental unit|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\nALIAS|e1|4|Lessor|Acme Corp|"Acme Corp ("Lessor")"\nALIAS|e2|4|Lessee|TenantCo|"TenantCo ("Lessee")"\nPARTY|e1|4|Lessor|"Acme Corp ("Lessor")"\nPARTY|e2|4|Lessee|"TenantCo ("Lessee")"\nFACT|f1|4|is made between|This lease is made between Acme Corp and TenantCo.|"This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\nROLE|f1|party|e1\nROLE|f1|party|e2\nFACT|f2|4|leases|Acme Corp leases Unit 12 to TenantCo for EUR 1,200 per month from 1 May 2025.|"The Lessor leases Unit 12 to the Lessee for EUR 1,200 per month from 1 May 2025."\nROLE|f2|lessor|e1\nROLE|f2|lessee|e2\nROLE|f2|leased unit|e3\nDETAIL|f2|rent|EUR 1,200 per month\nTIME|f2|from 1 May 2025\nFACT|f3|4|may not sublet|TenantCo may not sublet Unit 12.|"The Lessee may not sublet the unit."\nROLE|f3|lessee|e2\nROLE|f3|unit|e3\nNONE|5\nEND\n'

SCHEMA_INPUT = "DOCUMENT TYPE: lease\nFIELDS:\n- monthly_rent: amount paid each month (amount)\n- start_date: date the lease begins (date)\n\n<<CHUNK 2>>\nHEADING: 3 Rent\nTEXT:\nRent is EUR 1,200 per month, payable from 1 May 2025. Acme Corp insures the building.\n<<END CHUNK 2>>\n"
SCHEMA_ANSWER = 'ENTITY|e1|2|Acme Corp|company|"Acme Corp insures the building."\nFACT|f1|2|monthly_rent|The monthly rent is EUR 1,200.|"Rent is EUR 1,200 per month, payable from 1 May 2025."\nDETAIL|f1|monthly_rent|EUR 1,200\nFACT|f2|2|start_date|Rent is payable from 1 May 2025.|"Rent is EUR 1,200 per month, payable from 1 May 2025."\nDETAIL|f2|start_date|1 May 2025\nFACT|f3|2|insures|Acme Corp insures the building.|"Acme Corp insures the building."\nROLE|f3|insurer|e1\nEND\n'

ADMISSION_INPUT = 'NAME n1: Acme Corp\nTYPE: company\nSOURCE: "This lease is made between Acme Corp ("Lessor") and TenantCo ("Lessee")."\n\nNAME n2: Coverage\nSOURCE: "Coverage | EUR 2,000,000"\n\nNAME n3: 1 May 2025\nSOURCE: "for EUR 1,200 per month from 1 May 2025"\n\nNAME n4: it\nSOURCE: "It runs until 2027."\n\nNAME n5: Case 24-117\nSOURCE: "The claim was heard as Case 24-117."\n\nNAME n6: [Name of tenant]\nSOURCE: "Signed: [Name of tenant]"\n'
ADMISSION_ANSWER = (
    "KEEP|n1|company\nDROP|n2|label\nDROP|n3|value\nDROP|n4|reference\nKEEP|n5|court case\nDROP|n6|blank\nEND\n"
)

SHAPE_INPUT = "TABLE t1 (3 of 40 rows shown)\nrow 1: Item | Qty | Price\nrow 2: Pump | 500 | 2,000\nrow 3: Valve | 20 | 150\n\nTABLE t2 (2 of 2 rows shown)\nrow 1: Invoice number | 4471\nrow 2: Due date | 30 June 2025\n\nTABLE t3 (1 of 1 rows shown)\nrow 1: |\n"
SHAPE_ANSWER = "SHAPE|t1|headed\nSHAPE|t2|label_value\nSHAPE|t3|uncertain\nEND\n"

CARD_INPUT = "ENTITY e1: Acme Corp (company; party role: Lessor)\nENTITY e2: TenantCo (company; party role: Lessee)\nENTITY e3: Unit 12 (rental unit)\nDATE f2: Acme Corp leases Unit 12 to TenantCo for EUR 1,200 per month from 1 May 2025. [from 1 May 2025]\nFACT f1: This lease is made between Acme Corp and TenantCo.\n"
CARD_ANSWER = "KIND|residential lease\nTITLE|Lease of Unit 12\nSUMMARY|Acme Corp leases Unit 12 to TenantCo for a monthly rent.\nPARTY|e1\nPARTY|e2\nDATE|f2\nEND\n"

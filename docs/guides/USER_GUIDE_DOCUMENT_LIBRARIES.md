# Document Libraries User Guide

## Overview

Document Libraries provide a way to organize and manage collections of Document Sets in docpipe. A Document Library is a metadata container that groups related Document Sets together, enabling better organization, discovery, and management of your document collections.

## Key Concepts

### Document Library
A Document Library is a named collection that contains references to multiple Document Sets. It stores:
- **Metadata**: Name, description, tags, timestamps
- **Project**: An optional `project_id` that ties the library to one project
- **Relationships**: References to Document Set IDs (many-to-many)
- **Aggregate Metrics**: Computed statistics from associated Document Sets

**Important**: Document Libraries store only metadata and references, not the actual document content or data.

### Relationship with Document Sets
- **One-to-Many**: A Document Library can contain multiple Document Sets
- **Many-to-Many**: A Document Set can belong to multiple Document Libraries
- **Reference-Based**: Libraries store Document Set IDs, not copies of data

### Projects and compatibility
A library can belong to a project. Set `project_id` when you create it; the project must exist. The assignment is
fixed: `PATCH` rejects `project_id`. A library created without it has `project_id: null`, is unassigned, and works
exactly as before, so existing libraries need no migration.

A document set has no project field of its own. It belongs to the project of the flows that its data card records as
producers, found through each flow's project. A set whose producer flow is deleted, or that has no recorded run,
belongs to no project. Deleting a project does not delete or reassign its libraries or sets.

### Storage Architecture
Document Libraries use the same generic asset storage as Document Sets and Flows:

- Each library is one JSON record in the `document_libraries` collection, stored through the
  `KeyValueStoragePort` interface (DuckDB by default).
- The record contains the library's `document_set_ids`, so adding or removing document sets
  updates that one record. There is no separate relationship table.
- The repository is `DuckDBAssetRepository[DocumentLibrary]`, created by `AssetRepositoryFactory`.

## Prerequisites

### Environment Setup
```bash
# 1. Navigate to project root directory
cd /path/to/docling-pipelines

# 2. Activate virtual environment
source .venv/bin/activate

# 3. Set PYTHONPATH
export PYTHONPATH="$(pwd)/src:${PYTHONPATH}"

# 4. Ensure dependencies are installed
uv sync
```

### API Server
Document Libraries are accessed via REST API endpoints. Start the API server:

```bash
# Recommended — uses the installed console entry point
docling-pipelines-api

# Alternative — invoke uvicorn directly (with PYTHONPATH set)
uvicorn docpipe.api.main:app --reload --host 0.0.0.0 --port 8000
```

The API will be available at `http://localhost:8000` with interactive documentation at `http://localhost:8000/api/v1/docs`.

**Note:** The direct `uvicorn` command must be run from the project root with `PYTHONPATH` set to include the `src` directory.

**Troubleshooting:**
- **Error: "address already in use"**: Port 8000 is already occupied. Either:
  - Stop the existing server: `pkill -f "uvicorn docpipe.api.main:app"`
  - Use a different port: `uvicorn docpipe.api.main:app --port 8001`
- **Error: "Could not import module"**: Ensure `PYTHONPATH` is set correctly and you're in the project root directory

## API Endpoints

### Base URL
All Document Library endpoints are under: `/api/v1/document-libraries`

### Available Operations

#### 1. Create a Document Library
**Endpoint**: `POST /api/v1/document-libraries`

**Request Body**:
```json
{
  "name": "Financial Documents Q1 2024",
  "description": "Collection of financial documents for Q1 2024 analysis",
  "tags": ["finance", "q1-2024", "reports"],
  "project_id": "7c1f6c0e-5b0e-4c1b-9d8e-2a6f3b9e4d10"
}
```

**Validation Rules**:
- `name`: Required, 3-128 characters, must start with a letter, alphanumeric with spaces/underscores only (NO hyphens)
- `description`: Optional, max 2000 characters
- `tags`: Optional, no limit on count or individual tag length
- `project_id`: Optional UUID of an existing project. A malformed value returns 400 and an unknown project returns 404.
  The name stays unique across all projects.

**Response** (201 Created):
```json
{
  "library_id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "Financial Documents Q1 2024",
  "description": "Collection of financial documents for Q1 2024 analysis",
  "purpose": null,
  "original_size": null,
  "final_size": null,
  "tags": ["finance", "q1-2024", "reports"],
  "created_by": null,
  "href": null,
  "document_set_ids": [],
  "project_id": "7c1f6c0e-5b0e-4c1b-9d8e-2a6f3b9e4d10"
}
```

**Example using curl**:
```bash
curl -X POST "http://localhost:8000/api/v1/document-libraries" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Financial Documents Q1 20241",
    "description": "Collection of financial documents for Q1 2024 analysis",
    "tags": ["finance", "q1-2024", "reports"]
  }'
```

#### 2. Get a Document Library
**Endpoint**: `GET /api/v1/document-libraries/{library_id}`

**Response** (200 OK):
```json
{
  "library_id": "81cea322-ae1b-4142-8f27-e06ff39e211a",
  "name": "Financial Documents Q1 20241",
  "description": "Collection of financial documents for Q1 2024 analysis",
  "purpose": null,
  "original_size": null,
  "final_size": null,
  "tags": [
    "finance",
    "q1-2024",
    "reports"
  ],
  "created_by": null,
  "href": null,
  "document_set_ids": [],
  "project_id": null
}
```

**Example using curl**:
```bash
curl -X GET "http://localhost:8000/api/v1/document-libraries/550e8400-e29b-41d4-a716-446655440000"
```

#### 3. Update a Document Library
**Endpoint**: `PATCH /api/v1/document-libraries/{library_id}`

**Request Body**:
- `name` (optional): Library name (3-128 characters, must start with letter, can only contain letters/digits/spaces/underscores)
- `description` (optional): Updated description
- `purpose` (optional): Updated purpose
- `original_size` (optional): Updated original size
- `final_size` (optional): Updated final size
- `tags` (optional): Updated tags list

**Note:** Send only the fields to change. Name cannot contain hyphens or special characters.
The request must not contain `project_id`: a library never changes project, and any `project_id` key, including
`null`, returns 400.

```json
{
  "name": "Financial Documents Q1 2024 Updated",
  "description": "Updated collection description",
  "tags": ["finance", "q1_2024", "reports", "audited"]
}
```

**Response** (200 OK): Returns updated library object

**Example using curl**:
```bash
curl -X PATCH "http://localhost:8000/api/v1/document-libraries/550e8400-e29b-41d4-a716-446655440000" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Financial Documents Q1 2024 Updated",
    "description": "Updated collection description",
    "tags": ["finance", "q1_2024", "reports", "audited"]
  }'
```

#### 4. Delete a Document Library
**Endpoint**: `DELETE /api/v1/document-libraries/{library_id}`

**Response** (204 No Content)

**Note**: Deleting a library does not delete the associated Document Sets, only the library metadata and relationships.

**Example using curl**:
```bash
curl -X DELETE "http://localhost:8000/api/v1/document-libraries/550e8400-e29b-41d4-a716-446655440000"
```

#### 5. Add Document Sets to Library (Bulk)
**Endpoint**: `PUT /api/v1/document-libraries/{library_id}/document-sets`

**Query Parameters**:
- `document_sets_ids` (required): Comma-separated list of document set UUIDs

**Response** (204 No Content): Document sets added successfully

**Project rule**: A library that belongs to a project accepts only document sets produced in that project. Every
requested set is checked before any set is added. If one was produced elsewhere, or has no project, the call returns
400 that names it and the library is unchanged. An unknown set returns 404. A library without a project accepts any
document set.

**Example using curl**:
```bash
curl -X PUT "http://localhost:8000/api/v1/document-libraries/550e8400-e29b-41d4-a716-446655440000/document-sets?document_sets_ids=abc123,def456,ghi789"
```

#### 6. Remove Document Sets from Library (Bulk)
**Endpoint**: `DELETE /api/v1/document-libraries/{library_id}/document-sets`

**Query Parameters**:
- `document_sets_ids` (required): Comma-separated list of document set UUIDs

**Response** (204 No Content): Document sets removed successfully

**Note**: This removes the associations but does NOT delete the document sets themselves.

**Example using curl**:
```bash
curl -X DELETE "http://localhost:8000/api/v1/document-libraries/550e8400-e29b-41d4-a716-446655440000/document-sets?document_sets_ids=abc123,def456"
```

#### 7. List All Document Libraries
**Endpoint**: `GET /api/v1/document-libraries`

**Query Parameters**:
- `offset`: Number of records to skip (default: 0)
- `limit`: Maximum number of records to return (default: 100)
- `project_id`: Optional project UUID. Returns only libraries assigned to that project. Unassigned libraries are
  left out.
- `document_set_id`: Optional document set UUID. Returns only libraries that contain that set.

The two filters combine with AND and run before `offset` and `limit`. The response stays a plain array. A malformed
filter returns 400, and an unknown project or set returns 404 instead of the unfiltered list.

**Response** (200 OK):
```json
[
  {
    "library_id": "e8b2cf35-4d2a-4997-b1e2-2470cd05fd73",
    "name": "Financial Documents Q1 2024",
    "description": "Collection of financial documents for Q1 2024 analysis",
    "purpose": null,
    "original_size": null,
    "final_size": null,
    "tags": [
      "finance",
      "q1-2024",
      "reports"
    ],
    "created_by": null,
    "href": null,
    "document_set_ids": [],
    "project_id": null
  },
  {
    "library_id": "81cea322-ae1b-4142-8f27-e06ff39e211a",
    "name": "Financial Documents Q1 20241",
    "description": "Collection of financial documents for Q1 2024 analysis",
    "purpose": null,
    "original_size": null,
    "final_size": null,
    "tags": [
      "finance",
      "q1-2024",
      "reports"
    ],
    "created_by": null,
    "href": null,
    "document_set_ids": ["f824b653-45af-45a6-9336-341c6aeb2d8a"],
    "project_id": "7c1f6c0e-5b0e-4c1b-9d8e-2a6f3b9e4d10"
  }
]
```

**Example using curl**:
```bash
curl -X GET "http://localhost:8000/api/v1/document-libraries?offset=0&limit=10"

# Libraries of one project that contain one document set
curl -X GET "http://localhost:8000/api/v1/document-libraries?project_id=7c1f6c0e-5b0e-4c1b-9d8e-2a6f3b9e4d10&document_set_id=f824b653-45af-45a6-9336-341c6aeb2d8a"
```

#### 8. List Document Sets in a Library
**Endpoint**: `GET /api/v1/document-libraries/{library_id}/document-sets`

**Path Parameters**:
- `library_id` (required): UUID of the library

**Response** (200 OK):
```json
{
  "document_sets": [
    {
      "id": "f824b653-45af-45a6-9336-341c6aeb2d8a",
      "name": "Research Documents1",
      "container_id": null,
      "container_type": null,
      "description": "Collection of research papers and reports.",
      "documents": null,
      "tags": [],
      "propagate_source_acls": true,
      "is_derivative_available": true
    },
    {
      "id": "85d7a47f-9d81-4ffe-a112-a93b88cd9c70",
      "name": "Research Documents",
      "container_id": null,
      "container_type": null,
      "description": "Collection of research papers and reports.",
      "documents": null,
      "tags": [],
      "propagate_source_acls": null,
      "is_derivative_available": false
    }
  ]
}
```

**Note on `is_derivative_available` and `propagate_source_acls`:** Both fields are computed from the document set's data card instead of its user-owned `metadata`. `is_derivative_available` is `true` when the resolved derivatives include at least one vector store or one graph store and `false` otherwise. The graph stores of a set that several libraries list under more than one graph target are withheld in a library listing. `propagate_source_acls` mirrors the card's three-state value (`true`, `false`, or `null` when no run has been recorded). Clients that previously set either field in `metadata` now see the card-derived value. See [Document Set Data Card](./DOCUMENT_SET_DATA_CARD.md#resolving-derivatives).

**Example using curl**:
```bash
curl -X GET "http://localhost:8000/api/v1/document-libraries/550e8400-e29b-41d4-a716-446655440000/document-sets"
```

#### 9. List the Libraries That Contain a Document Set
**Endpoint**: `GET /api/v1/document-sets/{document_set_id}/document-libraries`

**Query Parameters**:
- `project_id`: Optional project UUID. Returns only the libraries assigned to that project.
- `limit`: Maximum number of libraries to return (1 to 100, default: 100)
- `offset`: Number of libraries to skip (default: 0)

**Response** (200 OK): The same array of library objects as
[List All Document Libraries](#7-list-all-document-libraries). A set that no library contains returns `[]`. A
malformed ID or an out-of-range `limit` or `offset` returns 400, and an unknown set or project returns 404.
The call does not change the set or any library.

**Example using curl**:
```bash
curl -X GET "http://localhost:8000/api/v1/document-sets/f824b653-45af-45a6-9336-341c6aeb2d8a/document-libraries"
```

To list the document sets of one project, call `GET /api/v1/document-sets?project_id=<project_id>`. The filter runs
before `limit` and `offset`, and an unknown project returns 404.

## BFF Proxy Mappings

The frontend BFF exposes the document asset and interim retrieval-agent routes under `/api` and proxies them to the
REST API without adding `/api/v1` to retrieval-agent paths:

| BFF route | Backend route | Notes |
|---|---|---|
| `GET /api/document-libraries` | `GET /api/v1/document-libraries` | Preserves `project_id`, `document_set_id`, `limit`, `offset` |
| `GET /api/document-libraries/:libraryId` | `GET /api/v1/document-libraries/:libraryId` | Library detail |
| `GET /api/document-libraries/:libraryId/document-sets` | `GET /api/v1/document-libraries/:libraryId/document-sets` | Returns `{ document_sets }` |
| `PUT /api/document-libraries/:libraryId/document-sets` | `PUT /api/v1/document-libraries/:libraryId/document-sets` | Preserves `document_sets_ids` and `204` with empty body |
| `DELETE /api/document-libraries/:libraryId/document-sets` | `DELETE /api/v1/document-libraries/:libraryId/document-sets` | Preserves `document_sets_ids` and backend status with empty body |
| `GET /api/document-sets` | `GET /api/v1/document-sets` | Preserves `project_id`, `limit`, `offset` |
| `GET /api/document-sets/:documentSetId` | `GET /api/v1/document-sets/:documentSetId` | Set detail |
| `GET /api/document-sets/:documentSetId/data-card` | `GET /api/v1/document-sets/:documentSetId/data-card` | Nested data card |
| `GET /api/document-sets/:documentSetId/derivatives` | `GET /api/v1/document-sets/:documentSetId/derivatives` | Flat vector/graph derivatives |
| `GET /api/document-sets/:documentSetId/document-libraries` | `GET /api/v1/document-sets/:documentSetId/document-libraries` | Preserves `project_id`, `limit`, `offset` |
| `POST /api/retrieval/agent/search` | `POST /v2/retrieval/agent/search` | Preserves backend status including `202` |
| `GET /api/retrieval/agent/search/result/:query_id` | `GET /v2/retrieval/agent/search/result/:query_id` | Preserves pending `202` and terminal responses |

Every route reuses the shared request-based header allowlist in `frontend/server/constants/http-headers.ts`.
When present on the incoming browser request, `Cookie`, `Authorization`, `X-Requested-With`, and
`X-Transaction-ID` are forwarded per request without mutating shared default headers or substituting a service
identity; `X-Forwarded-For` and `X-Forwarded-Proto` are excluded. Requests without session cookies or bearer tokens
pass through without added credentials so local single-user mode and backend `401` enforcement both work unchanged.
For retrieval-agent routes, proxy and API-client error logs record only the HTTP method, route template, status, and
a fixed safe message, omitting request/response payloads, query or answer text, evidence, cookies, and tokens.

## Web UI Pages

The web UI exposes project-scoped document library and document-set views under `/ui`:

- **Project detail** (`/ui/projects/:project_id`): lists project-assigned libraries in the **Document libraries** section with refresh and pagination.
- **Document library** (`/ui/document-libraries/:library_id?project_id=:project_id`): provides read-only details and membership controls on **Overview** (**Add document sets** and **Remove**), and single-session retrieval-agent querying on **Chat**.
- **Document set** (`/ui/document-sets/:document_set_id`, with optional `?project_id=:project_id`): shows read-only provenance, **Outputs** (vector and graph stores with returned `connection` labels and `retrievable` status), descriptive data-card fields, three-state ACL state, and containing libraries.

Chat behavior and limits:

- **Independent questions**: each request sends only `document_library_id` and `query`. Earlier turns remain visible in memory during the current session but are not sent as conversation history.
- **Session scope**: one in-memory session per signed-in user and library, with at most one pending question at a time and no browser persistence.
- **Local polling stop semantics**: leaving **Chat**, starting a **New session**, signing out, changing identity, changing libraries, or reloading aborts local polling, clears the session, and discards late responses. It does not cancel server-side execution that is already running.
- **Safe evidence, formatted answers, and retries**: answers render Markdown safely (no raw HTML execution, no image loading, `http(s)` links only, and horizontally scrollable tables), replace inline `[doc:...]`/`[chunk:...]` citations with numbers linked to **Sources**, separate **Vector results** and **Graph evidence**, leave null pages as unavailable, show a compact incomplete-results warning line under the answer, and retry only on an explicit user click.

Excluded from the UI: document browsing, graph browsing, library creation or editing, editing data-card fields or ACL flags, persistent conversation history, bubble charts, lineage visualization, version history, comments, and tag editing. See the [Docpipe UI User Guide](./UI_USER_GUIDE.md#document-libraries) for page-by-page usage.

## Python Client Example

```python
import requests
import json

class DocumentLibraryClient:
    def __init__(self, base_url: str = "http://localhost:8000"):
        self.base_url = base_url
        self.api_path = "/api/v1/document-libraries"

    def create_library(self, name: str, description: str = None, tags: list = None):
        """Create a new document library"""
        url = f"{self.base_url}{self.api_path}"
        payload = {"name": name}
        if description:
            payload["description"] = description
        if tags:
            payload["tags"] = tags

        response = requests.post(url, json=payload)
        response.raise_for_status()
        return response.json()

    def get_library(self, library_id: str):
        """Get a document library by ID"""
        url = f"{self.base_url}{self.api_path}/{library_id}"
        response = requests.get(url)
        response.raise_for_status()
        return response.json()

    def update_library(self, library_id: str, name: str = None,
                      description: str = None, tags: list = None):
        """Update a document library"""
        url = f"{self.base_url}{self.api_path}/{library_id}"
        payload = {}
        if name:
            payload["name"] = name
        if description:
            payload["description"] = description
        if tags:
            payload["tags"] = tags

        response = requests.patch(url, json=payload)
        response.raise_for_status()
        return response.json()

    def delete_library(self, library_id: str):
        """Delete a document library"""
        url = f"{self.base_url}{self.api_path}/{library_id}"
        response = requests.delete(url)
        response.raise_for_status()

    def add_document_sets(self, library_id: str, document_set_ids: list[str]):
        """Add document sets to a library (bulk operation)"""
        url = f"{self.base_url}{self.api_path}/{library_id}/document-sets"
        params = {"document_sets_ids": ",".join(document_set_ids)}
        response = requests.put(url, params=params)
        response.raise_for_status()

    def remove_document_sets(self, library_id: str, document_set_ids: list[str]):
        """Remove document sets from a library (bulk operation)"""
        url = f"{self.base_url}{self.api_path}/{library_id}/document-sets"
        params = {"document_sets_ids": ",".join(document_set_ids)}
        response = requests.delete(url, params=params)
        response.raise_for_status()

    def list_document_sets(self, library_id: str):
        """List document sets in a library"""
        url = f"{self.base_url}{self.api_path}/{library_id}/document-sets"
        response = requests.get(url)
        response.raise_for_status()
        return response.json()

# Usage example
if __name__ == "__main__":
    client = DocumentLibraryClient()

    # Create a library
    library = client.create_library(
        name="Invoice Processing Library",
        description="Collection of invoice document sets",
        tags=["invoices", "accounting", "q1-2024"]
    )
    print(f"Created library: {library['library_id']}")

    # Add document sets (bulk operation)
    client.add_document_sets(library['library_id'], ["docset-001", "docset-002"])

    # List document sets in library
    doc_sets = client.list_document_sets(library['library_id'])
    print(f"Library has {len(doc_sets['document_sets'])} document sets")
```

## Error Handling

### Common Error Responses

#### 404 Not Found
```json
{
  "detail": "Document library not found: 550e8400-e29b-41d4-a716-446655440000"
}
```

#### 409 Conflict
```json
{
  "detail": "Document library with name 'Financial Documents Q1 2024' already exists"
}
```

#### 422 Validation Error
```json
{
  "detail": [
    {
      "loc": ["body", "name"],
      "msg": "ensure this value has at least 3 characters",
      "type": "value_error.any_str.min_length"
    }
  ]
}
```

### Error Handling in Python

```python
import requests

try:
    response = requests.post(
        "http://localhost:8000/api/v1/document-libraries",
        json={"name": "My Library"}
    )
    response.raise_for_status()
    library = response.json()
except requests.exceptions.HTTPError as e:
    if e.response.status_code == 404:
        print("Library not found")
    elif e.response.status_code == 409:
        print("Library already exists")
    elif e.response.status_code == 422:
        print(f"Validation error: {e.response.json()}")
    else:
        print(f"HTTP error: {e}")
except requests.exceptions.RequestException as e:
    print(f"Request failed: {e}")
```

## Best Practices

### 1. Naming Conventions
- Use descriptive, meaningful names
- Include time periods or versions when relevant
- Names must start with a letter and contain only letters, digits, spaces, and underscores
- Example: "Financial Reports Q1 2024", "Legal Contracts 2024_v2"

### 2. Tagging Strategy
- Use consistent tag naming (lowercase, hyphenated)
- Create a tag taxonomy for your organization
- Examples: "finance", "q1-2024", "high-priority", "audited"

### 3. Organization Patterns
- **By Time Period**: "Q1 2024 Documents", "2024 Annual Reports"
- **By Department**: "HR Documents", "Legal Contracts", "Finance Reports"
- **By Project**: "Project Alpha Documents", "Customer Onboarding"
- **By Status**: "Draft Documents", "Approved Documents", "Archived"

### 4. Aggregate Metrics
- Metrics are automatically computed when document sets are added/removed
- Use metrics for monitoring and reporting
- Metrics include: total_document_sets, total_documents, total_size_bytes

### 5. Performance Considerations
- Use pagination (skip/limit) for large result sets
- Use search/filter endpoints instead of fetching all libraries
- Cache frequently accessed library metadata

## Troubleshooting

### Issue: Library Not Found
**Symptom**: 404 error when accessing a library

**Solutions**:
1. Verify the library_id is correct
2. Check if the library was deleted
3. Use the list endpoint to see all available libraries

### Issue: Duplicate Library Name
**Symptom**: 409 conflict error when creating a library

**Solutions**:
1. Choose a different name
2. Update the existing library instead
3. Delete the old library if no longer needed

### Issue: Validation Errors
**Symptom**: 422 validation error

**Solutions**:
1. Check name length (3-128 characters minimum)
2. Ensure name starts with a letter (a-z, A-Z)
3. Verify description length (max 2000 characters)
4. Use only alphanumeric characters, spaces, and underscores in names (no hyphens or special characters)
5. Name pattern: `^[a-zA-Z][a-zA-Z0-9_ ]*$` (example: "My Library Name" or "Test_Library_123")

### Issue: API Server Not Running
**Symptom**: Connection refused errors

**Solutions**:
1. Start the API server: `uvicorn app.main:app --reload`
2. Verify the server is running on the correct port (default: 8000)
3. Check firewall settings

## Advanced Topics

### Database Schema

The Document Library feature stores each library as one JSON record:

**Library records (`KeyValueStoragePort`, JSON)**:
```sql
CREATE TABLE document_libraries (
    key VARCHAR PRIMARY KEY,                         -- library id
    data JSON NOT NULL,                              -- Full library record as JSON
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**JSON Structure in `data` column**:
```json
{
  "library_id": "uuid",
  "asset_id": "uuid",
  "name": "Library Name",
  "description": "Description",
  "purpose": "Purpose",
  "original_size": 1024,
  "final_size": 512,
  "tags": ["tag1", "tag2"],
  "created_by": "user@example.com",
  "href": "https://...",
  "document_set_ids": ["docset-uuid-1", "docset-uuid-2"],
  "project_id": "project-uuid or null"
}
```

`document_set_ids` is stored inside `data`, in the order the document sets were added.

**Architecture Notes**:
- Library records use the `KeyValueStoragePort` interface, like Document Sets and Flows
- JSON storage enables a flexible schema
- Databases created by older versions may still contain an unused `library_documentset_junction` table; it can be dropped

### Hexagonal Architecture

The Document Library implementation follows hexagonal architecture (ports & adapters):

- **Domain Layer**: Pure Python business logic (DocumentLibrary model)
- **Ports**: Generic repository interface (`AssetRepository[DocumentLibrary]`)
- **Adapters**: Generic DuckDB implementation (`DuckDBAssetRepository[DocumentLibrary]`), created by `AssetRepositoryFactory`
- **Application Layer**: Service orchestration (DocumentLibraryService)
- **API Layer**: FastAPI routes and DTOs

This architecture allows for:
- Easy testing with mocked repositories
- Swapping storage backends (e.g., PostgreSQL, MongoDB)
- Clear separation of concerns

## Related Documentation

- [ARCHITECTURE.md](../../ARCHITECTURE.md) - System architecture overview
- [OPERATOR_REFERENCE.md](../reference/OPERATORS.md) - Operator documentation
- [USER_GUIDE_PIPELINE_SETUP.md](../../USER_GUIDE_PIPELINE_SETUP.md) - Pipeline setup guide

## Support

For issues or questions:
1. Check the troubleshooting section above
2. Review the API documentation at `http://localhost:8000/docs`
3. Consult the ARCHITECTURE.md for technical details
4. Open an issue on the project repository

# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Interim retrieval agent routes: submit a search and poll for its result.

Endpoints:
    POST /v2/retrieval/agent/search                    - start a run, answer 202 with a ``query_id``
    GET  /v2/retrieval/agent/search/result/{query_id}  - 202 while pending, 200 when finished

The run is injected: server wiring sets ``app.state.retrieval_agent_run`` before startup, and the
lifespan hook below builds the job queue around it. Without a run, or while the ``retrieval``
settings keep the agent off, both routes answer ``503 retrieval_disabled``.

Every failure leaves as an ``ErrorResponse`` with a fixed generic message. A body that fails
validation is answered ``400 invalid_request`` instead of the default validation error body.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api.auth.dependencies import get_current_user
from docpipe.api.auth.guards import require_role
from docpipe.api.auth.models import User
from docpipe.api.auth.roles import Role
from docpipe.api.dependencies import get_document_library_service
from docpipe.api.dto.error_dto import ErrorCode, ErrorDetail, ErrorResponse
from docpipe.api.dto.retrieval_agent_mapper import RetrievalAgentMapper
from docpipe.api.dto.retrieval_dto import AgentJobResponse, AgentSearchRequest, AgentSearchResponse
from docpipe.api.middleware.error_handler import get_trace_id
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.retrieval.application.agent_host_settings import RetrievalAgentSettings
from docpipe.core.retrieval.application.job_queue import JobState, QueueFullError, SearchJobQueue
from docpipe.core.retrieval.domain.agent_run import AgentRunCallback, AgentRunRequest, AgentRunResult
from docpipe.exceptions.docpipe_exceptions import DocpipeException, PermissionDeniedException
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

LibraryExists = Callable[[str], bool]

_FIXED_ERRORS: dict[ErrorCode, tuple[int, str]] = {
    "invalid_request": (400, "The request is invalid."),
    "not_found": (404, "The requested resource was not found."),
    "retrieval_disabled": (503, "Retrieval is not available."),
    "queue_full": (503, "The service is busy, try again later."),
    "internal_error": (500, "The search failed."),
}


class _AgentApiError(Exception):
    """A failure with a fixed status, code and message; the route class turns it into the response."""

    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code)
        self.code = code
        self.status_code, self.message = _FIXED_ERRORS[code]


def _json_response(*, status_code: int, body: BaseModel) -> JSONResponse:
    """Serialize a DTO into a JSON response."""
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


def _error_response(*, request: Request, error: _AgentApiError) -> JSONResponse:
    """Build the generic error body for a failure of these routes."""
    body = ErrorResponse(
        errors=[ErrorDetail(code=error.code, message=error.message)],
        trace=get_trace_id(request),
        status_code=error.status_code,
    )
    return JSONResponse(status_code=error.status_code, content=body.model_dump(exclude_none=True))


class _AgentRoute(APIRoute):
    """Route class that answers the failures of these routes with the generic error body."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        """Wrap the handler so the failures map to the generic error body."""
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except _AgentApiError as error:
                return _error_response(request=request, error=error)
            except RequestValidationError:
                return _error_response(request=request, error=_AgentApiError("invalid_request"))
            except (StarletteHTTPException, PermissionDeniedException):
                raise
            except DocpipeException as exc:
                if exc.status_code in (401, 403):
                    raise
                logger.error("Unexpected retrieval agent error: %s", type(exc).__name__)
                return _error_response(request=request, error=_AgentApiError("internal_error"))
            except Exception as exc:
                logger.error("Unexpected retrieval agent error: %s", type(exc).__name__)
                return _error_response(request=request, error=_AgentApiError("internal_error"))

        return handle


@dataclass(frozen=True)
class _AgentHost:
    """The queue and the default limit that the routes share."""

    queue: SearchJobQueue[AgentRunRequest, AgentRunResult]
    default_limit: int


def _build_host(*, run: AgentRunCallback | None) -> _AgentHost | None:
    """Build the host, or None when the routes must answer retrieval_disabled."""
    try:
        settings = RetrievalAgentSettings.load()
    except Exception:
        logger.error("The retrieval settings are invalid, the agent routes stay disabled")
        return None
    if not settings.enabled:
        return None
    if run is None:
        logger.warning("The retrieval agent is enabled but no run is wired, the agent routes stay disabled")
        return None
    queue: SearchJobQueue[AgentRunRequest, AgentRunResult] = SearchJobQueue(
        run=run,
        max_pending=settings.max_pending_jobs,
        max_concurrent_runs=settings.max_concurrent_runs,
    )
    return _AgentHost(queue=queue, default_limit=settings.default_limit)


@asynccontextmanager
async def retrieval_agent_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Build the job queue at startup and cancel its running jobs at shutdown.

    Args:
        app: The application; ``app.state.retrieval_agent_run`` is the injected run, if any.

    Yields:
        Control to the running application.
    """
    host = _build_host(run=getattr(app.state, "retrieval_agent_run", None))
    app.state.retrieval_agent_host = host
    try:
        yield
    finally:
        app.state.retrieval_agent_host = None
        if host is not None:
            await host.queue.shutdown()


def _get_host(request: Request) -> _AgentHost:
    """Return the running host or refuse with retrieval_disabled."""
    host: _AgentHost | None = getattr(request.app.state, "retrieval_agent_host", None)
    if host is None:
        raise _AgentApiError("retrieval_disabled")
    return host


def get_library_exists(
    service: Annotated[DocumentLibraryService, Depends(get_document_library_service)],
) -> LibraryExists:
    """Dependency that tells whether a document library exists."""

    def library_exists(library_id: str) -> bool:
        try:
            service.get_library(library_id=library_id)
        except DocpipeException as exc:
            # The service answers 400 for a blank id, which names no library either.
            if exc.status_code in (400, 404):
                return False
            raise
        return True

    return library_exists


retrieval_agent_router = APIRouter(prefix="/v2/retrieval/agent", tags=["Retrieval"], route_class=_AgentRoute)

_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"description": "Missing or invalid token", "model": ErrorResponse},
    503: {"description": "Retrieval is disabled", "model": ErrorResponse},
}


@retrieval_agent_router.post(
    "/search",
    status_code=202,
    operation_id="submit_retrieval_agent_search",
    summary="Start an agent search",
    dependencies=[Depends(require_role(Role.VIEWER))],
    responses={
        **_ERROR_RESPONSES,
        202: {"description": "Search accepted", "model": AgentJobResponse},
        400: {"description": "Invalid request", "model": ErrorResponse},
        404: {"description": "Unknown document library", "model": ErrorResponse},
        503: {"description": "Retrieval is disabled or queue is full", "model": ErrorResponse},
    },
)
async def submit_agent_search(
    body: AgentSearchRequest,
    user: Annotated[User, Depends(get_current_user)],
    host: Annotated[_AgentHost, Depends(_get_host)],
    library_exists: Annotated[LibraryExists, Depends(get_library_exists)],
) -> JSONResponse:
    """Start an agent search over a document library and return the id to poll."""
    if not await asyncio.to_thread(library_exists, body.document_library_id):
        raise _AgentApiError("not_found")
    run_request = RetrievalAgentMapper.to_run_request(body=body, owner=user.username, default_limit=host.default_limit)
    try:
        query_id = host.queue.submit(owner=user.username, request=run_request)
    except QueueFullError as exc:
        raise _AgentApiError("queue_full") from exc
    return _json_response(status_code=202, body=AgentJobResponse(query_id=query_id))


@retrieval_agent_router.get(
    "/search/result/{query_id}",
    operation_id="get_retrieval_agent_search_result",
    summary="Poll an agent search",
    dependencies=[Depends(require_role(Role.VIEWER))],
    responses={
        **_ERROR_RESPONSES,
        200: {"description": "Search finished", "model": AgentSearchResponse},
        202: {"description": "Search still running", "model": AgentJobResponse},
        404: {"description": "Unknown, expired or foreign query id", "model": ErrorResponse},
        500: {"description": "The search failed", "model": ErrorResponse},
    },
)
async def get_agent_search_result(
    query_id: str,
    user: Annotated[User, Depends(get_current_user)],
    host: Annotated[_AgentHost, Depends(_get_host)],
) -> JSONResponse:
    """Return the result of an agent search started by the same user."""
    snapshot = host.queue.poll(owner=user.username, query_id=query_id)
    if snapshot is None:
        raise _AgentApiError("not_found")
    if snapshot.state is JobState.PENDING:
        return _json_response(status_code=202, body=AgentJobResponse(query_id=query_id))
    if snapshot.state is JobState.FAILED or snapshot.result is None:
        raise _AgentApiError("internal_error")
    response = RetrievalAgentMapper.to_response(query_id=query_id, result=snapshot.result, run_ms=snapshot.run_ms)
    return _json_response(status_code=200, body=response)

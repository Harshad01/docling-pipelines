# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A FastAPI app with the production error handlers, for the project-scoped route tests."""

from typing import Any, cast

from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException


def build_app(router: APIRouter) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.add_exception_handler(DocpipeException, cast(Any, docpipe_exception_handler))
    app.add_exception_handler(StarletteHTTPException, cast(Any, http_exception_handler))
    app.add_exception_handler(RequestValidationError, cast(Any, validation_exception_handler))
    app.add_exception_handler(Exception, generic_exception_handler)
    return app

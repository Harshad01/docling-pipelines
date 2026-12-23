# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shape check for the ``retrieval`` blocks read from server configuration."""

from collections.abc import Mapping
from typing import Any

from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


def mapping_section(*, value: Any, name: str) -> Mapping[str, Any]:
    """Return a configuration section as a mapping, or an empty one when it is unset or malformed.

    An unset (null) section is empty. Any other non-mapping value, falsey ones included, is ignored with
    a warning that names the section and never its content.
    """
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        logger.warning("Ignoring %s in the server configuration: it is not a mapping", name)
        return {}
    return value

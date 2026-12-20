# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Values a ``retrieval`` config section must never be read from: anything but a mapping or null."""

import pytest

NOT_A_MAPPING = [
    pytest.param(["leaked-list-item"], id="list"),
    pytest.param("leaked-text", id="str"),
    pytest.param(7, id="int"),
    pytest.param(True, id="bool"),
    pytest.param([], id="empty_list"),
    pytest.param("", id="empty_str"),
    pytest.param(0, id="zero"),
    pytest.param(False, id="false"),
]

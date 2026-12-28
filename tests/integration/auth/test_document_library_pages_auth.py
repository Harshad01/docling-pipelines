# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Authentication behavior of the document library page routes on the real ``/api/v1`` app.

Covers the cookie session with its CSRF header, bearer tokens, 401 and 403 answers, and the
local single-user mode on the library membership routes and the project-scoped read routes.
Services and storage are the real ones from the enabled-mode end-to-end stack.
"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from docpipe.api.auth.config import DEFAULT_COOKIE_NAME, reset_auth_settings_cache
from docpipe.api.auth.jwt_handler import create_access_token
from docpipe.api.main import app
from tests.integration.auth.test_enabled_mode_e2e import Stack
from tests.integration.auth.test_enabled_mode_e2e import stack as _stack_fixture

# Re-exported under its own name so pytest registers the end-to-end stack fixture in this module.
stack = _stack_fixture

_CSRF_HEADERS = {"X-Requested-With": "XMLHttpRequest"}
_MISSING_ID = "99999999-9999-4999-8999-999999999999"


def _cookie_client(*, stack: Stack, username: str, role: str) -> TestClient:
    """Return a client holding a session cookie of its own, like one browser tab."""
    client = TestClient(app, raise_server_exceptions=False)
    token = create_access_token({"username": username, "roles": [role]}, stack.jwt_config)
    client.cookies.set(DEFAULT_COOKIE_NAME, token)
    return client


def _members(*, stack: Stack, library_id: str) -> list[str]:
    response = stack.client.get(f"/api/v1/document-libraries/{library_id}", headers=stack.viewer())
    assert response.status_code == 200, response.text
    members: list[str] = response.json()["document_set_ids"]
    return members


def _membership_url(*, library_id: str) -> str:
    return f"/api/v1/document-libraries/{library_id}/document-sets"


@pytest.fixture
def assets(*, stack: Stack) -> dict[str, str]:
    """One document set and one library, both created by alice."""
    created_set = stack.client.post("/api/v1/document-sets", json={"name": "page auth set"}, headers=stack.alice())
    created_library = stack.client.post(
        "/api/v1/document-libraries", json={"name": "page auth library"}, headers=stack.alice()
    )
    assert created_set.status_code == 201, created_set.text
    assert created_library.status_code == 201, created_library.text
    return {"set_id": created_set.json()["id"], "library_id": created_library.json()["library_id"]}


class TestCookieMembership:
    def test_cookie_with_csrf_header_adds_and_removes_a_member(self, *, stack: Stack, assets: dict[str, str]) -> None:
        editor = _cookie_client(stack=stack, username="alice", role="editor")
        url = _membership_url(library_id=assets["library_id"])
        params = {"document_sets_ids": assets["set_id"]}

        added = editor.put(url, params=params, headers=_CSRF_HEADERS)
        members_after_add = _members(stack=stack, library_id=assets["library_id"])
        removed = editor.delete(url, params=params, headers=_CSRF_HEADERS)

        assert added.status_code == 204
        assert added.content == b""
        assert members_after_add == [assets["set_id"]]
        assert removed.status_code == 204
        assert _members(stack=stack, library_id=assets["library_id"]) == []

    def test_cookie_add_without_csrf_header_is_403_and_changes_nothing(
        self, *, stack: Stack, assets: dict[str, str]
    ) -> None:
        editor = _cookie_client(stack=stack, username="alice", role="editor")

        response = editor.put(
            _membership_url(library_id=assets["library_id"]), params={"document_sets_ids": assets["set_id"]}
        )

        assert response.status_code == 403
        assert _members(stack=stack, library_id=assets["library_id"]) == []

    def test_cookie_remove_without_csrf_header_is_403_and_the_member_stays(
        self, *, stack: Stack, assets: dict[str, str]
    ) -> None:
        url = _membership_url(library_id=assets["library_id"])
        params = {"document_sets_ids": assets["set_id"]}
        assert stack.client.put(url, params=params, headers=stack.alice()).status_code == 204
        editor = _cookie_client(stack=stack, username="alice", role="editor")

        response = editor.delete(url, params=params)

        assert response.status_code == 403
        assert _members(stack=stack, library_id=assets["library_id"]) == [assets["set_id"]]

    def test_cookie_viewer_with_csrf_header_is_403_on_add_and_changes_nothing(
        self, *, stack: Stack, assets: dict[str, str]
    ) -> None:
        viewer = _cookie_client(stack=stack, username="vera", role="viewer")

        response = viewer.put(
            _membership_url(library_id=assets["library_id"]),
            params={"document_sets_ids": assets["set_id"]},
            headers=_CSRF_HEADERS,
        )

        assert response.status_code == 403
        assert response.json()["errors"][0]["code"] == "forbidden"
        assert _members(stack=stack, library_id=assets["library_id"]) == []

    def test_bearer_add_needs_no_csrf_header(self, *, stack: Stack, assets: dict[str, str]) -> None:
        response = stack.client.put(
            _membership_url(library_id=assets["library_id"]),
            params={"document_sets_ids": assets["set_id"]},
            headers=stack.alice(),
        )

        assert response.status_code == 204

    def test_bearer_identity_wins_over_a_cookie_of_another_user(self, *, stack: Stack, assets: dict[str, str]) -> None:
        viewer_session = _cookie_client(stack=stack, username="vera", role="viewer")

        response = viewer_session.put(
            _membership_url(library_id=assets["library_id"]),
            params={"document_sets_ids": assets["set_id"]},
            headers=stack.alice(),
        )

        assert response.status_code == 204


class TestUnauthenticated:
    @pytest.mark.parametrize(
        ("method", "url"),
        [
            ("GET", f"/api/v1/document-libraries?project_id={_MISSING_ID}"),
            ("GET", f"/api/v1/document-libraries/{_MISSING_ID}/document-sets"),
            ("PUT", f"/api/v1/document-libraries/{_MISSING_ID}/document-sets?document_sets_ids={_MISSING_ID}"),
            ("DELETE", f"/api/v1/document-libraries/{_MISSING_ID}/document-sets?document_sets_ids={_MISSING_ID}"),
            ("GET", f"/api/v1/document-sets?project_id={_MISSING_ID}"),
            ("GET", f"/api/v1/document-sets/{_MISSING_ID}/data-card"),
            ("GET", f"/api/v1/document-sets/{_MISSING_ID}/derivatives"),
            ("GET", f"/api/v1/document-sets/{_MISSING_ID}/document-libraries"),
            ("POST", "/v2/retrieval/agent/search"),
            ("GET", f"/v2/retrieval/agent/search/result/{_MISSING_ID}"),
        ],
    )
    def test_request_without_a_cookie_or_bearer_token_is_401(self, *, stack: Stack, method: str, url: str) -> None:
        response = stack.client.request(method, url)

        assert response.status_code == 401

    def test_cookie_with_an_invalid_token_is_401(self, *, stack: Stack) -> None:
        client = TestClient(app, raise_server_exceptions=False)
        client.cookies.set(DEFAULT_COOKIE_NAME, "not-a-jwt")

        response = client.get(f"/api/v1/document-sets/{_MISSING_ID}/document-libraries")

        assert response.status_code == 401


class TestLocalSingleUser:
    @pytest.fixture
    def local_mode(self, *, stack: Stack, monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
        """Switch the already-built app to its default mode with authentication off."""
        del stack
        monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
        reset_auth_settings_cache()
        yield
        reset_auth_settings_cache()

    def test_membership_changes_need_no_credentials_or_csrf_header(
        self, *, stack: Stack, assets: dict[str, str], local_mode: None
    ) -> None:
        del local_mode
        url = _membership_url(library_id=assets["library_id"])
        params = {"document_sets_ids": assets["set_id"]}

        added = stack.client.put(url, params=params)
        members_after_add = stack.client.get(f"/api/v1/document-libraries/{assets['library_id']}").json()
        removed = stack.client.delete(url, params=params)

        assert added.status_code == 204
        assert members_after_add["document_set_ids"] == [assets["set_id"]]
        assert removed.status_code == 204

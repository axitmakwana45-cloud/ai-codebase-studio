from collections import Counter

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.main import app
from app.api.deps import get_current_user
from app.db.session import get_db

from app.api.v1.agent_chat import router as chat_router
from app.api.v1.agent_plan import router as plan_router
from app.api.v1.agent_patch import router as patch_router
from app.api.v1.agent_execution import router as execution_router
from app.api.v1.agent_approval import router as approval_router
from app.api.v1.ai_configuration import router as ai_router

API_PREFIX = "/api/v1"

AGENT_ROUTERS = [
    chat_router,
    plan_router,
    patch_router,
    execution_router,
    approval_router,
    ai_router,
]

HTTP_METHODS = {
    "GET",
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
}

# ==========================================
# Helpers
# ==========================================

def get_application_routes():
    return list(app.routes)


def get_route_keys(routes=None, prefix=""):
    if routes is None or routes == list(app.routes):
        return [
            (method.upper(), path)
            for path, operations in (
                app.openapi()["paths"].items()
            )
            for method in operations
            if method.upper() in HTTP_METHODS
        ]
    return [
        (method, prefix + route.path)
        for route in routes
        if isinstance(route, APIRoute)
        for method in route.methods
        if method in HTTP_METHODS
    ]


def get_agent_routes():
    return [
        (method, path)
        for method, path in get_route_keys()
        if (
            path.startswith("/api/v1/agent/")
            or path.startswith("/api/v1/ai/")
        )
    ]


def has_dependency(dependant, dependency):
    if dependant.call is dependency:
        return True

    return any(
        has_dependency(child, dependency)
        for child in dependant.dependencies
    )


# ==========================================
# Router integration
# ==========================================

@pytest.mark.parametrize(
    "router",
    AGENT_ROUTERS,
    ids=[
        "chat",
        "planning",
        "patch",
        "execution",
        "approval",
        "ai-configuration",
    ],
)
def test_agent_router_registered(router):

    application_routes = set(
        get_route_keys(get_application_routes())
    )

    expected_routes = get_route_keys(
        router.routes,
        prefix=API_PREFIX,
    )

    assert expected_routes

    for route in expected_routes:

        assert route in application_routes, (
            f"Missing application route: {route}"
        )


def test_no_duplicate_api_routes():

    route_keys = []

    for router in AGENT_ROUTERS:

        route_keys.extend(
            get_route_keys(
                router.routes,
                prefix=API_PREFIX,
            )
        )

    duplicates = [
        route
        for route, count in Counter(
            route_keys
        ).items()
        if count > 1
    ]

    assert not duplicates, (
        f"Duplicate agent API routes: {duplicates}"
    )


def test_agent_routes_available():

    routes = get_agent_routes()

    assert routes

    assert any(
        path.startswith("/api/v1/agent/")
        for method, path in routes
    )

    assert any(
        path.startswith("/api/v1/ai/")
        for method, path in routes
    )


def test_agent_routes_use_api_version():

    application_routes = set(get_route_keys())

    for router in AGENT_ROUTERS:

        expected_routes = get_route_keys(
            router.routes,
            prefix=API_PREFIX,
        )

        assert expected_routes

        for method, path in expected_routes:

            assert path.startswith(
                API_PREFIX + "/"
            )

            assert (
                method,
                path,
            ) in application_routes


# ==========================================
# Authentication integration
# ==========================================

def test_all_agent_routes_require_authentication():

    for router in AGENT_ROUTERS:

        routes = [
            route
            for route in router.routes
            if isinstance(route, APIRoute)
        ]

        assert routes

        for route in routes:

            assert has_dependency(
                route.dependant,
                get_current_user,
            ), (
                f"Missing authentication: "
                f"{route.methods} {route.path}"
            )


@pytest.fixture
def client():

    original_overrides = (
        app.dependency_overrides.copy()
    )

    # No real database connection is needed
    # for unauthenticated requests.
    app.dependency_overrides[get_db] = (
        lambda: None
    )

    try:

        with TestClient(app) as test_client:

            test_client.cookies.clear()

            yield test_client

    finally:

        app.dependency_overrides.clear()

        app.dependency_overrides.update(
            original_overrides
        )


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/ai/credentials",
        "/api/v1/ai/model",
        (
            "/api/v1/agent/approvals/"
            "12345678-1234-5678-1234-567812345678"
        ),
    ],
)
def test_protected_endpoint_without_session(
    client,
    path,
):

    response = client.get(path)

    assert response.status_code == 401

    assert response.json()["detail"] == (
        "Not authenticated"
    )


# ==========================================
# OpenAPI integration
# ==========================================

def test_openapi_schema_available(client):

    response = client.get(
        "/openapi.json"
    )

    assert response.status_code == 200

    schema = response.json()

    assert "openapi" in schema
    assert "paths" in schema
    assert "components" in schema


def test_all_agent_routes_in_openapi():

    schema = app.openapi()

    for router in AGENT_ROUTERS:

        for route in router.routes:

            if not isinstance(route, APIRoute):
                continue

            if not route.include_in_schema:
                continue

            path = API_PREFIX + route.path_format

            assert path in schema["paths"]

            for method in route.methods:

                if method in HTTP_METHODS:

                    assert (
                        method.lower()
                        in schema["paths"][path]
                    )


def test_no_duplicate_openapi_operation_ids():

    schema = app.openapi()

    operation_ids = []

    for operations in schema["paths"].values():

        for method, operation in operations.items():

            if method.upper() not in HTTP_METHODS:
                continue

            operation_id = operation.get(
                "operationId"
            )

            if operation_id:

                operation_ids.append(
                    operation_id
                )

    duplicates = [
        operation_id
        for operation_id, count in Counter(
            operation_ids
        ).items()
        if count > 1
    ]

    assert not duplicates, (
        f"Duplicate operation IDs: {duplicates}"
    )


def test_swagger_documentation_available(client):

    response = client.get("/docs")

    assert response.status_code == 200

    assert "swagger-ui" in response.text.lower()


# ==========================================
# AI configuration endpoint contract
# ==========================================

@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/v1/ai/credentials"),
        ("GET", "/api/v1/ai/credentials"),
        (
            "DELETE",
            "/api/v1/ai/credentials/{provider}",
        ),
        ("POST", "/api/v1/ai/model"),
        ("GET", "/api/v1/ai/model"),
        ("DELETE", "/api/v1/ai/model"),
    ],
)
def test_ai_configuration_endpoint_contract(
    method,
    path,
):

    routes = set(
        get_route_keys(
            get_application_routes()
        )
    )

    assert (method, path) in routes
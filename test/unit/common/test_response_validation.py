import logging
from enum import Enum
from typing import Any, Optional, cast
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from src.app import create_api
from src.common.validation import ValidatedRoute
from src.config import config
from src.modules.complex_pairing.schema import ComplexPairingResponse
from src.modules.focus_type.schema import SuggestFocusTypeRequest


class Color(str, Enum):
    RED = "red"


class Nested(BaseModel):
    name: str = Field(..., pattern=r"^[a-z]+$")


class Payload(BaseModel):
    count: int = Field(..., ge=0, le=10)
    color: Color
    nested: Nested
    note: Optional[str] = None


VALID: dict[str, Any] = {"count": 1, "color": "red", "nested": {"name": "abc"}}


def _model_example(model: type[BaseModel]) -> dict[str, Any]:
    extra = cast(dict[str, Any], model.model_config.get("json_schema_extra") or {})
    examples = extra.get("examples")
    return cast(dict[str, Any], examples[0] if examples else extra["example"])


def _client(result_factory) -> TestClient:
    app = create_api()
    router = APIRouter(route_class=ValidatedRoute)

    @router.get("/response-validation-test", response_model=Payload)
    async def endpoint():
        return result_factory()

    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


def test_valid_response_passes():
    response = _client(lambda: Payload(**VALID)).get("/response-validation-test")
    assert response.status_code == 200
    assert response.json() == {**VALID, "note": None}


def _mutated_payload(mutate):
    def factory():
        result = Payload(**VALID)
        mutate(result)
        return result

    return factory


@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(lambda: {**VALID, "unknown": 1}, id="unknown-field"),
        pytest.param(lambda: {**VALID, "nested": {"name": "abc", "unknown": 1}}, id="nested-unknown-field"),
        pytest.param(lambda: {**VALID, "count": "one"}, id="data-type"),
        pytest.param(_mutated_payload(lambda p: setattr(p, "count", 11)), id="range"),
        pytest.param(lambda: {**VALID, "color": "blue"}, id="enum"),
        pytest.param(_mutated_payload(lambda p: setattr(p.nested, "name", "ABC")), id="pattern"),
    ],
)
def test_invalid_response_is_rejected(factory, caplog):
    with caplog.at_level(logging.ERROR, logger="src.app"):
        response = _client(factory).get("/response-validation-test")
    assert response.status_code == 500
    assert response.json() == {"detail": "Response Validation Error"}
    assert any("Response validation failed" in r.message for r in caplog.records)


def test_mutated_instance_is_rejected():
    def factory():
        result = Payload(**VALID)
        result.count = -1
        return result

    assert _client(factory).get("/response-validation-test").status_code == 500


def test_rejection_log_does_not_contain_payload_values(caplog):
    with caplog.at_level(logging.ERROR, logger="src.app"):
        _client(lambda: {**VALID, "unknown": "sensitive-value"}).get("/response-validation-test")
    assert "response.unknown:extra_forbidden" in caplog.text
    assert "sensitive-value" not in caplog.text


def _response_model_routes(routes):
    for route in routes:
        if hasattr(route, "original_router"):
            yield from _response_model_routes(route.original_router.routes)
        elif getattr(route, "response_model", None) is not None:
            yield route


def test_app_routes_use_validated_route():
    routes = list(_response_model_routes(create_api().routes))
    assert len(routes) > 1
    assert all(isinstance(r, ValidatedRoute) for r in routes)


@pytest.mark.parametrize("route", [pytest.param(r, id=r.path) for r in _response_model_routes(create_api().routes)])
def test_response_model_examples_pass_validation(route):
    extra = route.response_model.model_config.get("json_schema_extra") or {}
    example = extra.get("example") or (extra.get("examples") or [None])[0]
    if example is None:
        pytest.skip("Response model has no example")
    route.validate_response(route.response_model.model_validate(example))


@pytest.mark.parametrize(
    "result, status",
    [
        ({"focusTypeName": "UserType"}, 200),
        ({"focusTypeName": "UserType", "unknown": 1}, 500),
        ({"focusTypeName": "NotAFocusType"}, 500),
    ],
)
def test_module_endpoint_response_is_validated(result, status):
    body = _model_example(SuggestFocusTypeRequest)
    with patch("src.modules.focus_type.service.suggest_focus_type", new=AsyncMock(return_value=result)):
        with TestClient(create_api(), raise_server_exceptions=False) as client:
            response = client.post(f"{config.app.api_base_url}/focusType/suggestFocusType", json=body)
    assert response.status_code == status


def test_complex_pairing_rejects_empty_identifier():
    with pytest.raises(ValueError):
        ComplexPairingResponse.model_validate(
            {"similar": True, "rationale": "r", "mappings": [{"midPointIdentifier": "", "applicationIdentifier": "A"}]}
        )

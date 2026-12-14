import copy
import json
from typing import Any, cast
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from src.app import create_api
from src.common.validation import ValidatedRoute
from src.config import config
from src.modules.focus_type.schema import SuggestFocusTypeRequest
from src.modules.object_type.schema import SuggestObjectTypeRequest


class Nested(BaseModel):
    name: str = Field(..., pattern=r"^[a-z]+$")


class Payload(BaseModel):
    count: int = Field(..., ge=0, le=10)
    nested: Nested


VALID = {"count": 1, "nested": {"name": "abc"}}


def _model_example(model: type[BaseModel]) -> dict[str, Any]:
    extra = cast(dict[str, Any], model.model_config.get("json_schema_extra") or {})
    examples = extra.get("examples")
    return cast(dict[str, Any], examples[0] if examples else extra["example"])


FOCUS_URL = f"{config.app.api_base_url}/focusType/suggestFocusType"
FOCUS_BODY = _model_example(SuggestFocusTypeRequest)
OBJECT_TYPE_URL = f"{config.app.api_base_url}/objectType/suggestObjectType"
OBJECT_TYPE_BODY = _model_example(SuggestObjectTypeRequest)


@pytest.fixture
def client() -> TestClient:
    app = create_api()
    router = APIRouter(route_class=ValidatedRoute)

    @router.post("/request-validation-test")
    async def endpoint(req: Payload) -> dict:
        return {"ok": True}

    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


def test_valid_request_passes(client):
    assert client.post("/request-validation-test", json=VALID).status_code == 200


@pytest.mark.parametrize(
    "body, loc, error_type",
    [
        pytest.param({**VALID, "unknown": 1}, ["body", "unknown"], "extra_forbidden", id="unknown-field"),
        pytest.param(
            {**VALID, "nested": {"name": "abc", "unknown": 1}},
            ["body", "nested", "unknown"],
            "extra_forbidden",
            id="nested-unknown-field",
        ),
        pytest.param({**VALID, "count": "one"}, ["body", "count"], "int_parsing", id="data-type"),
        pytest.param({**VALID, "count": 11}, ["body", "count"], "less_than_equal", id="range"),
        pytest.param(
            {**VALID, "nested": {"name": "ABC"}}, ["body", "nested", "name"], "string_pattern_mismatch", id="pattern"
        ),
        pytest.param({"nested": {"name": "abc"}}, ["body", "count"], "missing", id="missing-field"),
    ],
)
def test_invalid_request_is_rejected(client, body, loc, error_type):
    response = client.post("/request-validation-test", json=body)
    assert response.status_code == 422
    assert {"loc": loc, "type": error_type}.items() <= response.json()["detail"][0].items()


def test_missing_body_is_rejected(client):
    assert client.post("/request-validation-test").status_code == 422


def _body_routes(routes):
    for route in routes:
        if hasattr(route, "original_router"):
            yield from _body_routes(route.original_router.routes)
        elif getattr(route, "dependant", None) is not None and route.dependant.body_params:
            yield route


@pytest.mark.parametrize("route", [pytest.param(r, id=r.path) for r in _body_routes(create_api().routes)])
def test_request_model_examples_pass_validation(route):
    model = route.dependant.body_params[0].field_info.annotation
    extra = model.model_config.get("json_schema_extra") or {}
    example = extra.get("example") or (extra.get("examples") or [None])[0]
    if example is None:
        pytest.skip("Request model has no example")
    route._get_request_body_adapter().validate_json(json.dumps(example), extra="forbid")


def _object_type_body(mutate):
    body = copy.deepcopy(OBJECT_TYPE_BODY)
    mutate(body)
    return body


@pytest.mark.parametrize(
    "url, body",
    [
        pytest.param(FOCUS_URL, {**FOCUS_BODY, "unknown": 1}, id="unknown-field"),
        pytest.param(FOCUS_URL, {**FOCUS_BODY, "kind": 1}, id="data-type"),
        pytest.param(FOCUS_URL, {k: v for k, v in FOCUS_BODY.items() if k != "kind"}, id="missing-field"),
        pytest.param(
            OBJECT_TYPE_URL,
            _object_type_body(lambda b: b["statistics"].update(coverage=1.5)),
            id="coverage-range",
        ),
        pytest.param(
            OBJECT_TYPE_URL,
            _object_type_body(lambda b: b["statistics"]["attribute"][0].update(uniqueValueCount=-1)),
            id="count-range",
        ),
        pytest.param(
            OBJECT_TYPE_URL,
            _object_type_body(lambda b: b["schema"]["attribute"][0].update(maxOccurs=-2)),
            id="occurs-range",
        ),
    ],
)
def test_module_endpoint_rejects_invalid_request(url, body):
    with patch("src.modules.focus_type.service.suggest_focus_type", new=AsyncMock()) as focus_service:
        with patch("src.modules.object_type.service.suggest_delineation", new=AsyncMock()) as object_type_service:
            with TestClient(create_api(), raise_server_exceptions=False) as client:
                response = client.post(url, json=body)
    assert response.status_code == 422
    focus_service.assert_not_called()
    object_type_service.assert_not_called()


def test_malformed_json_is_rejected():
    with TestClient(create_api(), raise_server_exceptions=False) as client:
        response = client.post(FOCUS_URL, content=b"{bad", headers={"content-type": "application/json"})
    assert response.status_code == 422

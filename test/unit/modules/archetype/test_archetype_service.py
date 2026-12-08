# Copyright (c) 2010-2026 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.modules.archetype.schema import SuggestArchetypeRequest, SuggestArchetypeResponse
from src.modules.archetype.service import suggest_archetype
from test.unit.modules.utils import response_mock

EMPLOYEE_OID = "00000000-0000-0000-0000-000000000702"

payload = {
    "focusTypeName": "UserType",
    "objectType": {
        "kind": "account",
        "intent": "employee",
        "objectClass": "Account",
        "filters": ["attributes/employeeType = 'employee'"],
    },
    "candidates": [{"id": EMPLOYEE_OID, "name": "Employee"}],
}
request = SuggestArchetypeRequest.model_validate(payload)


@pytest.mark.asyncio
@patch(
    "src.modules.archetype.service.get_default_llm",
    response_mock(json.dumps({"candidateId": EMPLOYEE_OID, "reason": "Matches employee intent."})),
)
async def test_suggest_archetype_returns_matching_candidate():
    """Verify that the service returns a matching candidate from the request."""
    response = await suggest_archetype(request)
    assert response == SuggestArchetypeResponse(candidateId=EMPLOYEE_OID, reason="Matches employee intent.")


@pytest.mark.asyncio
@patch(
    "src.modules.archetype.service.get_default_llm",
    response_mock('{"candidateId": null, "reason": "No clear match."}'),
)
async def test_suggest_archetype_allows_no_recommendation():
    """Verify that the service accepts a response without a recommendation."""
    response = await suggest_archetype(request)
    assert response == SuggestArchetypeResponse(candidateId=None, reason="No clear match.")


@pytest.mark.asyncio
@patch(
    "src.modules.archetype.service.get_default_llm",
    response_mock('{"candidateId": "unlisted-oid", "reason": "Matches employee intent."}'),
)
async def test_suggest_archetype_rejects_unknown_candidate():
    """Verify that the service rejects a candidate ID absent from the request."""
    response = await suggest_archetype(request)
    assert response == SuggestArchetypeResponse(candidateId=None, reason="No eligible recommendation was returned.")


@pytest.mark.asyncio
@pytest.mark.parametrize("schema", [None, {"name": "Account", "attribute": []}])
@patch("src.modules.archetype.service.get_default_llm", response_mock("{}"))
async def test_suggest_archetype_prompt_payload_with_optional_schema(schema):
    """Verify the prompt payload both with and without a schema."""
    expected_payload = payload if schema is None else {**payload, "schema": schema}
    with patch("src.modules.archetype.service.make_basic_chain") as make_basic_chain:
        chain = make_basic_chain.return_value
        chain.ainvoke = AsyncMock(
            return_value=SuggestArchetypeResponse(candidateId=EMPLOYEE_OID, reason="Matches employee intent.")
        )

        await suggest_archetype(SuggestArchetypeRequest.model_validate(expected_payload))

    chain.ainvoke.assert_awaited_once()
    assert json.loads(chain.ainvoke.await_args.args[0]["payload"]) == expected_payload

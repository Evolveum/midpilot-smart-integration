# Copyright (c) 2010-2026 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

from unittest.mock import AsyncMock, patch

import pytest

from src.config import config
from src.modules.health.schema import HealthStatus
from src.modules.health.service import run_health_checks

SENSITIVE_ERROR = "Incorrect API key provided: sk-proj-abcdefgh1234 at https://internal-host"


@pytest.mark.asyncio
async def test_health_response_does_not_expose_exception_messages():
    with (
        patch("src.modules.health.service.check_llm", new=AsyncMock(side_effect=RuntimeError(SENSITIVE_ERROR))),
        patch("src.modules.health.service.langfuse.auth_check", side_effect=RuntimeError(SENSITIVE_ERROR)),
        patch.object(config.langfuse, "tracing_enabled", True),
    ):
        result = await run_health_checks()

    checks = {c.name: c for c in result.checks}
    assert result.status == HealthStatus.ERROR
    assert checks["llm"].status == HealthStatus.ERROR
    assert checks["llm"].error == "LLM provider is not reachable"
    assert checks["langfuse"].status == HealthStatus.ERROR
    assert checks["langfuse"].error == "Langfuse health check failed"
    assert "sk-proj" not in result.model_dump_json()
    assert "internal-host" not in result.model_dump_json()

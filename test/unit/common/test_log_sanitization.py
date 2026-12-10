# Copyright (c) 2010-2026 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

import logging
import sys
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.exceptions import OutputParserException

from src.common.errors import InvalidValueException, LLMResponseValidationException
from src.common.logger import REDACTED, SensitiveDataFilter, ThirdPartyLevelFilter, redact, setup_logging
from src.config import LogLevel, config
from src.modules.categorical_mapping.schema import SuggestCategoricalMappingRequest
from src.modules.categorical_mapping.service import suggest_categorical_mapping_script


@pytest.mark.parametrize(
    "text, secret",
    [
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig", "eyJhbGciOiJIUzI1NiJ9"),
        ("headers={'authorization': 'Basic dXNlcjpwYXNz'}", "dXNlcjpwYXNz"),
        ("x-api-key=abc123secret", "abc123secret"),
        ('{"api_key": "my-private-key"}', "my-private-key"),
        ("X-Auth-Token: opaque-value", "opaque-value"),
        ("client_secret=hush", "hush"),
        ("passwd=hunter2", "hunter2"),
        ("Incorrect API key provided: sk-proj-abcdefgh1234", "sk-proj-abcdefgh1234"),
        ("langfuse key pk-lf-1234567890", "pk-lf-1234567890"),
        ("user john.doe@example.com not found", "john.doe@example.com"),
    ],
)
def test_redact_masks_credentials_and_pii(text, secret):
    redacted = redact(text)
    assert secret not in redacted
    assert REDACTED in redacted


def test_redact_keeps_harmless_text():
    text = "Request completed: method=POST path=/api/v1/mapping status=200 duration_ms=12.3"
    assert redact(text) == text


def test_filter_redacts_message_args_and_traceback():
    try:
        raise ValueError("leaked jane@example.com")
    except ValueError:
        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "token=%s", ("s3cr3t",), sys.exc_info())

    assert SensitiveDataFilter().filter(record)
    assert "s3cr3t" not in record.getMessage()
    assert "jane@example.com" not in record.exc_text
    assert "ValueError" in record.exc_text


def test_debug_level_applies_only_to_application_loggers():
    root_logger = logging.getLogger()
    app_logger = logging.getLogger("src")
    original_levels = root_logger.level, app_logger.level
    try:
        with patch.object(config.logging, "level", LogLevel.debug):
            setup_logging()
        assert logging.getLogger("src.modules.mapping.service").isEnabledFor(logging.DEBUG)
        assert not logging.getLogger("some_third_party_library").isEnabledFor(logging.DEBUG)
        assert logging.getLogger("some_third_party_library").isEnabledFor(logging.INFO)
    finally:
        root_logger.setLevel(original_levels[0])
        app_logger.setLevel(original_levels[1])


@pytest.mark.parametrize(
    "name, level, expected",
    [
        ("openai", logging.DEBUG, False),
        ("openai", logging.INFO, True),
        ("langfuse", logging.WARNING, True),
        ("src.modules.mapping.service", logging.DEBUG, True),
        ("src", logging.DEBUG, True),
        ("srcfoo", logging.DEBUG, False),
    ],
)
def test_third_party_level_filter(name, level, expected):
    record = logging.LogRecord(name, level, __file__, 1, "message", None, None)
    assert ThirdPartyLevelFilter().filter(record) is expected


def test_invalid_value_exception_does_not_log_value(caplog):
    with caplog.at_level(logging.DEBUG, logger="src.common.errors"):
        InvalidValueException("Invalid integer 'John Doe' for type xsd:int")
    assert "John Doe" not in caplog.text


@pytest.mark.asyncio
async def test_output_parsing_failure_logs_type_without_llm_output(caplog):
    request = SuggestCategoricalMappingRequest.model_validate(
        {
            "applicationAttribute": {"name": "status", "type": "string", "minOccurs": "0", "maxOccurs": "1"},
            "midPointAttribute": {"name": "activation", "type": "string", "minOccurs": "0", "maxOccurs": "1"},
            "inbound": True,
            "applicationAttributeValue": ["Active"],
            "midPointCategoryValue": ["enabled"],
        }
    )
    sensitive = "jane.doe@example.com Jane Doe 1985-01-01"
    exc = OutputParserException(f"Invalid json output: {sensitive}", llm_output=sensitive)

    with (
        patch("src.modules.categorical_mapping.service.get_default_llm"),
        patch("src.modules.categorical_mapping.service.make_basic_chain") as make_basic_chain,
        caplog.at_level(logging.DEBUG),
    ):
        make_basic_chain.return_value.ainvoke = AsyncMock(side_effect=exc)
        with pytest.raises(LLMResponseValidationException):
            await suggest_categorical_mapping_script(request)

    assert "error_type=OutputParserException" in caplog.text
    assert "Jane Doe" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)

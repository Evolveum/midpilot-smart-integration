# Copyright (c) 2010-2026 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

import functools
import inspect
import json
from typing import Any, Callable, Optional, Sequence

from fastapi import Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.routing import APIRoute
from pydantic import TypeAdapter, ValidationError

"""Strict validation of incoming request bodies and outgoing responses against the declared schemas."""

_ORIGINAL_ENDPOINT = "__validation_original_endpoint__"


def summarize_validation_errors(errors: Sequence[Any]) -> list[str]:
    """
    Summarize validation errors as 'location:type' strings without input values.
    """
    return [f"{'.'.join(str(part) for part in error.get('loc', ()))}:{error.get('type')}" for error in errors]


class ValidatedRoute(APIRoute):
    """
    API route that validates the raw request body against the route's body model and the value returned
    by the endpoint against the route's response model. Data types are checked, field constraints
    (ranges, patterns) are enforced, and unknown fields are forbidden at any nesting level.
    """

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        self._response_adapter: Optional[TypeAdapter[Any]] = None
        super().__init__(path, self._wrap_endpoint(getattr(endpoint, _ORIGINAL_ENDPOINT, endpoint)), **kwargs)
        if self.response_model is not None:
            self._response_adapter = TypeAdapter(self.response_model)

    def _get_request_body_adapter(self) -> Optional[TypeAdapter[Any]]:
        if not hasattr(self, "_request_body_adapter"):
            body_params = self.dependant.body_params
            self._request_body_adapter: Optional[TypeAdapter[Any]] = (
                TypeAdapter(body_params[0].field_info.annotation)
                if len(body_params) == 1 and not self._embed_body_fields
                else None
            )
        return self._request_body_adapter

    def get_route_handler(self) -> Callable:
        original_route_handler = super().get_route_handler()
        adapter = self._get_request_body_adapter()
        if adapter is None:
            return original_route_handler

        async def validated_route_handler(request: Request) -> Response:
            body = await request.body()
            if body:
                try:
                    adapter.validate_json(body, extra="forbid")
                except ValidationError as exc:
                    errors = exc.errors(include_url=False, include_context=False)
                    raise RequestValidationError(
                        [{**error, "loc": ("body", *error["loc"])} for error in errors], body=body
                    ) from exc
            return await original_route_handler(request)

        return validated_route_handler

    def validate_response(self, content: Any) -> None:
        """
        Validate endpoint return value; raise ResponseValidationError when it does not conform to the response model.
        """
        if self._response_adapter is None or isinstance(content, Response):
            return
        try:
            self._response_adapter.validate_json(json.dumps(jsonable_encoder(content)), extra="forbid")
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False, include_context=False)
            raise ResponseValidationError(
                errors=[{**error, "loc": ("response", *error["loc"])} for error in errors]
            ) from exc

    def _wrap_endpoint(self, endpoint: Callable[..., Any]) -> Callable[..., Any]:
        if inspect.iscoroutinefunction(endpoint):

            @functools.wraps(endpoint)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                content = await endpoint(*args, **kwargs)
                self.validate_response(content)
                return content

            wrapper: Callable[..., Any] = async_wrapper
        else:

            @functools.wraps(endpoint)
            def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
                content = endpoint(*args, **kwargs)
                self.validate_response(content)
                return content

            wrapper = sync_wrapper

        setattr(wrapper, _ORIGINAL_ENDPOINT, endpoint)
        return wrapper

# Copyright (c) 2010-2026 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

import logging

from src.common.errors import LLMResponseValidationException
from src.common.langfuse import langfuse_handler
from src.common.llm import get_default_llm, make_basic_chain

from .prompts import ArchetypePromptInput, parser, prompt
from .schema import SuggestArchetypeRequest, SuggestArchetypeResponse

logger = logging.getLogger(__name__)


async def suggest_archetype(request: SuggestArchetypeRequest) -> SuggestArchetypeResponse:
    candidates = request.candidates if isinstance(request.candidates, list) else [request.candidates]
    candidate_ids = {candidate.id for candidate in candidates}
    if not candidate_ids:
        return SuggestArchetypeResponse(candidateId=None, reason="No eligible archetypes.")
    try:
        prompt_input = ArchetypePromptInput(
            focusTypeName=request.focusTypeName,
            objectType=request.objectType,
            candidates=request.candidates,
            schema=request.applicationSchema,
        )
        chain = make_basic_chain(prompt, get_default_llm(), parser)
        response = await chain.ainvoke(
            {"payload": prompt_input.model_dump_json(by_alias=True, exclude_none=True)},
            config={"callbacks": [langfuse_handler]},
        )
    except Exception as exc:
        logger.error("Archetype suggestion failed: error_type=%s", type(exc).__name__)
        raise LLMResponseValidationException() from exc
    if response.candidateId is not None and response.candidateId not in candidate_ids:
        return SuggestArchetypeResponse(candidateId=None, reason="No eligible recommendation was returned.")
    return response

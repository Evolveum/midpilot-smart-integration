# Copyright (c) 2010-2026 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

from src.common.langfuse import ObservableAPIRouter

from . import service
from .schema import SuggestArchetypeRequest, SuggestArchetypeResponse

router = ObservableAPIRouter()


@router.post("/suggestArchetype", response_model=SuggestArchetypeResponse, response_model_exclude_none=True)
async def suggest_archetype(request: SuggestArchetypeRequest) -> SuggestArchetypeResponse:
    return await service.suggest_archetype(request)

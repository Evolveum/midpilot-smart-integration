# Copyright (c) 2010-2026 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

from pydantic import BaseModel, Field

from src.common.schema import ApplicationSchema


class ArchetypeObjectType(BaseModel):
    kind: str
    intent: str
    objectClass: str
    displayName: str | None = None
    description: str | None = None
    filters: list[str] | str = Field(default_factory=list)
    baseContextFilter: str | None = None


class ArchetypeCandidate(BaseModel):
    id: str
    name: str
    description: str | None = None


class SuggestArchetypeRequest(BaseModel):
    focusTypeName: str
    objectType: ArchetypeObjectType
    candidates: list[ArchetypeCandidate] | ArchetypeCandidate
    applicationSchema: ApplicationSchema | None = Field(default=None, alias="schema")


class SuggestArchetypeResponse(BaseModel):
    candidateId: str | None
    reason: str

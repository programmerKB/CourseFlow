"""Shared Pydantic input types used by the API routers and the admin service."""
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict

UUIDStr = Annotated[str, AfterValidator(lambda v: str(UUID(v)))]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')

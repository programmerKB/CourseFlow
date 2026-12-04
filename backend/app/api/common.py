"""Shared pieces of the HTTP routes: the API prefix and the Idempotency-Key header types."""
from typing import Annotated

from fastapi import Header

prefix = '/api/v1'

RequestKey = Annotated[str, Header(alias='Idempotency-Key', min_length=1, max_length=200)]
OptionalRequestKey = Annotated[str | None, Header(alias='Idempotency-Key', min_length=1, max_length=200)]

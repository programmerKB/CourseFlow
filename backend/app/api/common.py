"""Shared pieces of the HTTP routes: the API prefix and the Idempotency-Key header types."""
# 【檔案用途】路由共用的小東西：API 前綴 /api/v1 與 Idempotency-Key 標頭型別。

from typing import Annotated

from fastapi import Header

# 所有業務 API 的網址前綴
prefix = '/api/v1'

# Idempotency-Key 標頭（必填）：同一個 key 重送不會重複選課
RequestKey = Annotated[str, Header(alias='Idempotency-Key', min_length=1, max_length=200)]
# Idempotency-Key 標頭（選填）
OptionalRequestKey = Annotated[str | None, Header(alias='Idempotency-Key', min_length=1, max_length=200)]

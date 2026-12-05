"""Shared Pydantic input types used by the API routers and the admin service."""
# 【檔案用途】API 共用的輸入型別。

from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict

# UUID 字串：自動檢查格式並統一成小寫標準格式
UUIDStr = Annotated[str, AfterValidator(lambda v: str(UUID(v)))]


# 嚴格輸入模型：請求多帶未定義的欄位就回 422（避免打錯欄位名稱卻沒發現）。
class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')

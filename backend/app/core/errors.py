# 【檔案用途】業務錯誤型別。服務層拋出 DomainError（例如 409 TIME_CONFLICT），
#   api/middleware.py 會把它轉成統一格式的 JSON 錯誤回應（code、message、request_id、details）。

# 業務錯誤：HTTP 狀態碼 + 錯誤代碼 + 中文訊息 + 補充資料。
class DomainError(Exception):
    # 保存錯誤資訊。
    def __init__(self, status, code, message, details=None):
        self.status = status
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)

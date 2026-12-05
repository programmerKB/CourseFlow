"""HTTP routes, one module per area (see app/main.py for the list)."""
# 【資料夾用途】HTTP 路由（網址 → 函式），一個領域一個檔案。
#   路由只做三件事：收參數、檢查登入身分、呼叫 services/ 或 agent/，不放業務規則。

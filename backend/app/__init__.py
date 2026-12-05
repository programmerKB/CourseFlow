# 【後端程式地圖】讀程式建議順序：main.py → api/ → services/admission.py → services/registration.py → agent/ → worker.py
#   main.py     API 入口（uvicorn app.main:app），掛上 api/ 的路由
#   worker.py   寄信背景程式（Outbox → Gmail API）
#   api/        HTTP 路由：網址 → 函式（只收參數、檢查身分、呼叫服務）
#   services/   選課業務規則（網頁與 Agent 共用）：衝堂、18 學分、加退選、分發、成績、Gmail
#   agent/      選課助理：中文 LangGraph、英文加退選 Agent、語音、推薦
#   llm/        本機 Llama 3.2 3B 用戶端與推論效能統計
#   core/       共用基礎：設定、資料庫、資料表、登入權限、錯誤型別
#   cli/        命令列工具：python -m app.cli.<名稱>（種子資料、維運、驗證、效能報表、BFCL 評估）

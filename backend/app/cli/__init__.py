# 【資料夾用途】命令列工具（部署、維運、驗證用，不屬於網站本身的功能）。執行方式：python -m app.cli.<名稱>
#   seed               建立示範資料（deploy.sh 自動執行）
#   configure_initial  套用 .env 設定的 115-1 選課時段（API 啟動前自動執行）
#   manage             維運指令：verify-email、set-email、retry-failed、credit-overloads、open-add-drop
#   verify_llama       檢查 Llama 3.2 3B 連線；verify_assistant 以真模型驗證中文助理
#   llm_perf           推論效能報表；bfcl/ Agent 函式呼叫評估（BFCL）

# CourseFlow v3.5.1 驗收：候選確認、班號與個資補強

本文件記錄 v3.5.1 相對於 v3.5.0 的修正。這一輪針對選課助理再做一次審查，重點是「學生沒有明確要求的異動一律不寫入」。資料庫仍為 migration `0007`，`.env` 不需修改。v3.5.0 的修正與驗證見 [v3.5.0 驗證報告](history/verification-v3.5.0.md)。

## 修正

### 選課助理不寫入學生沒有要求的異動

| 項目 | 修正後 | 程式 |
|---|---|---|
| 候選確認綁定原請求 | 助理列出候選班別時附 `choice_key`。學生按「加選此班」等按鈕時，前端送出原指令、`section_id` 與 `choice_key`。伺服器在選課交易中核對原指令、學生、候選班別、原本的操作與選課階段，確認時不再呼叫模型。候選已使用、換了學生或指令、或階段已切換（例如初選候選在分發後）時回 `409 CHAT_CHOICE_INVALID`，前端關閉該組按鈕。成功的確認以同一重送鍵重送時回放原結果 | `registration_agent.py`、`chat_enrollment.py`、`api/chat.py`、`useConversation.ts`、`ChatPage.tsx` |
| 完整班號 | `A-2`、`A Lab`、`Morning Lab` 這類班號照完整原文比對（中英文、加選與退選都適用，最長 32 字）。`CS101A` 這種真實課號不會被拆成課號加班號 | `registration_agent.py`、`chat_enrollment.py`（`CLASS_NUMBER`） |
| 不存在或看不懂的班號 | `AB`、`A or B`、「甲班」「實驗A班」、“lab” 都不自動選班，回覆「找不到你指定的班別」並列出這門課的班別 | `registration_agent.py` |
| 限初選的說法 | 加退選期間，“cancel my registration”、“withdraw my application”、「取消 CS101 A 班」也只處理初選登記，回 `409 REGISTRATION_CLOSED`，正式課表不變。問句（“Can I cancel my pending registration …?”）只回覆目前不是初選期間 | `registration_agent.py` |
| 條件不能被客氣話繞過 | “if you can find it offered on Friday”、“only on Friday”、「限週五授課」、“when seats become available”、「等有名額再…」都請學生說清楚，不寫入。“if possible”、“If you could, please …” 仍是一般請求 | `registration_agent.py` |
| 時間與保留條件 | 「下午的 CS201」、“the evening CS201 class”、“tomorrow”、“after I check my other plans”、「確認課表後再…」都不直接加選 | `registration_agent.py` |
| 一次一門 | 即使模型只回傳第一門課，後端仍核對原句提到的每一門課（“Data Structures and Database Design”、「資料結構和資料庫設計」），兩門以上就請學生分開送出 | `registration_agent.py` |
| 模型不能捏造或反轉操作 | 模型回傳的加選或退選方向必須與原句的動詞一致；原句沒有加退選動詞（“CS101 section A”）時不寫入 | `registration_agent.py` |

### 試排照學生的時間條件

| 情況 | 修正後 | 程式 |
|---|---|---|
| 排除時段 | “weekdays except Tuesday morning and all day Thursday”、「平日都可以，除了週二上午和週四整天」、「週二沒空」、“unavailable Monday through Friday” 會從可上課時段中扣除 | `chat.py`（`message_windows`） |
| 星期範圍與簡寫 | 「週二至四下午」、「週二、四下午」、“weekdays only”、“weekdays except Friday” 的時段套用到整串星期；「週二上午、四下午」各天保留自己的時段；「四門課」是門數，不會被當成週四 | `chat.py` |
| 無效時段 | 「週二 16:00 到 10:00」這類結束早於開始的時段請學生重新說明，不產生草案 | `chat.py` |

### 個資與寄信

| 項目 | 修正後 | 程式 |
|---|---|---|
| 密碼與權杖遮蔽 | 含空白的密語（“My passphrase is …”、“My password’s …”）、全形的「ＰＡＳＳＷＯＲＤ：」、「我的密碼為「…」」、「通關密語：…」都遮蔽到句尾，不會遮掉同一則訊息的其他句子 | `privacy.py` |
| 語音重送紀錄 | 語音的重送紀錄只保存遮蔽後的轉寫文字；候選確認以原轉寫的雜湊核對，不保存原文 | `chat_enrollment.py`（`record_chat`、`replay_chat`）、`privacy.py` |
| Agent 註記 | 回覆的 `agent.llm.output` 只保留工具、意圖、星期、名額、否定、他人、明確請求等控制欄位，不包含模型抽出的課名、主題或原句文字；日誌只記錄模型伺服器的 token 數與耗時 | `chat_enrollment.py`（`safe_chat_response`）、`chat.py` |
| SMTP 不以明文登入 | 填了 `SMTP_USER` 卻沒有啟用 STARTTLS 或 465 埠時，Worker 不連線並記錄 `SMTP_AUTH_TLS_REQUIRED`，教務通知頁顯示修正方式。預設的 Gmail API 寄信不受影響 | `worker.py`、`AdminNotifications.tsx` |

### 模型驗證指令

`python -m app.cli.verify_llama` 的六句內建英文測試句，除了檢查模型能回應，也以選課 Agent 的相同規則核對處理結果（寫入或唯讀、意圖、課號、班號）。結果不符時回報 `LLAMA_PROBE_MISMATCH` 並以狀態碼 1 結束。自訂測試句只檢查模型回應。

## 對應老師需求（Database.pdf）

| 需求 | v3.5.1 的補強 |
|---|---|
| T-01 自然語言加選、退選 | 候選確認必須是學生在原請求中按下的班別；完整班號可以直接使用 |
| T-04、T-05 衝堂與 18 學分 | 確認候選時在同一個加鎖交易中重新檢查所有規則 |
| T-10 Llama 3.2 3B | `verify_llama` 以相同規則核對模型在內建測試句的處理結果 |
| T-11 Agent 經指定工具存取資料庫 | 模型輸出的操作方向與課程必須與學生原句一致，否則不呼叫寫入工具 |
| T-03 Gmail 確認信 | SMTP 備援只在加密連線下登入。正式選課觸發確認信的實寄證據仍待 AT-40 驗收（SRS §2） |

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 234 passed，0 skipped |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端編譯 | `cd frontend && npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫與 API） | 23 passed |

新增與調整的測試：

| 檔案 | 內容 |
|---|---|
| `test_bilingual_agent.py` | 完整班號、多字班號與真實課號、客氣話不繞過條件、時段與保留條件不寫入、班號與學校分開解析、原句的每一門課都核對、模型不能反轉操作、初選候選不能在分發後改成加退選、候選確認綁定原指令與學生；限初選的說法擴充 |
| `test_assistant_privacy.py`（新增） | 密語遮蔽不影響其他句子；Agent 註記只保留控制欄位；語音候選可回放與確認且不保存原文；語音寫入只保留遮蔽後的轉寫 |
| `test_verify_llama.py`（新增） | 只有內建測試句核對預期結果；內建測試句經選課規則判斷 |
| `test_selection_plans.py` | 「週二沒空」等排除條件與無效時段；「週二、四下午」整串星期套用同一時段；星期簡寫保留各自的時段與門數 |
| `test_email_delivery.py` | 有帳密但沒有 TLS 時拒絕連線（取代原本的 Mailpit 帳密測試） |
| `test_v2.py`、`test_teacher_spec.py`、`ui-state.spec.ts` | 候選確認改為附 `choice_key` |

## 部署

在既有 v3.5.0 部署目錄執行 `sudo ./deploy.sh --skip-seed`。前後端一起更新：候選確認需要 `choice_key`，只更新後端時，舊前端按候選按鈕會收到 `409 CHAT_CHOICE_INVALID`。使用 SMTP 備援寄信、且填了 `SMTP_USER` 的部署，需啟用 `SMTP_STARTTLS=true` 或使用 `SMTP_PORT=465`。

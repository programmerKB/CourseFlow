# CourseFlow v3.5.0 驗收：中英文功能一致

本文件記錄 v3.5.0 相對於 v3.4.0 的修正：英文回覆不再夾雜中文，中文也能和英文一樣用自然語言加退選。資料庫仍為 migration `0007`，API 路徑不變。

## 問題

英文請求 “Please enroll me in CS101, section A.” 遇到衝堂時，回覆的說明是英文，但畫面上同時出現「操作未完成」「伺服器回報」「朗讀回覆」，衝堂的班別也寫成「NTNU-EE-005 射頻與微波積體電路」。

衝堂本身是正確的判斷：NTNU-EE-005 A 班是星期一 09:00–12:00，CS101 A 班是星期一、三 09:00–10:30。問題出在顯示語言，原因有三個：

| 位置 | 原因 |
|---|---|
| 前端每則訊息的標籤與按鈕 | `ChatPage.tsx` 把作者、結果摘要、Agent 註記、班別按鈕與「朗讀回覆」寫死成中文 |
| 後端錯誤與結果裡的資料 | 課名、學校、系所、教師、研究路徑、推薦原因、學期名稱與來源連結直接取用中文課庫資料 |
| 中文加退選的流程 | 中文只接受固定句型（`chat_enrollment.py`），自由句不經 LangGraph 與 Llama，和英文的防護、工具與稽核不一致 |

## 修正

| 項目 | 做法 | 程式 |
|---|---|---|
| 同一個選課 Agent | 中英文共用 LangGraph `registration_agent`：`understand → decide → registration_tool／read_tool／reply`。中文自由句由 Llama 3.2 3B 依中文提示詞輸出相同格式的意圖；完整中文指令（「我要加選 CS101 A 班」）由本機規則判讀，未設定模型時也能用 | `backend/app/agent/registration_agent.py`（原 `english_agent.py`） |
| 相同防護 | 中文也辨識問句（「我可以加選…嗎」改做資格試查）、否定（「不要退選」）、條件（「如果還有名額就…」）、引述、一次兩門、替他人操作；這些情況都不寫入。「可以幫我退掉 CS101 嗎？」視為請求，與英文 “Can you drop …?” 相同 | 同上（`analyze_chinese`、`handles`） |
| 相同工具與稽核 | 寫入只經 `add_course`／`drop_course`／`register_initial`／`cancel_registration`，與網頁共用同一個交易服務；稽核紀錄的 `agent`、`model`、`language` 兩種語言一致 | 同上 |
| 回覆只用一種語言 | 依學生的訊息判斷語言，英文回覆的課名、學校、系所、教師、衝堂班別、研究路徑（目標、專題、評估指標）、推薦原因、學期代碼與來源連結都換成英文；中文回覆把 `INITIAL` 等代碼換成「初選登記」 | `backend/app/agent/i18n.py`、`backend/app/agent/roadmap_data.py`（`ENGLISH_TRACKS`）、`recommendation.py`、`roadmap.py` |
| 畫面標籤跟著回覆 | 每則訊息依 `language` 顯示作者、結果摘要、Agent 註記、上課時間、候選班別按鈕、「朗讀回覆」／“Read aloud” 與推薦卡片 | `frontend/src/pages/chat/chatText.ts`、`ChatPage.tsx`、`RecommendationCard.tsx`、`useConversation.ts` |
| 成功訊息寫出學校與系所 | 三校有同名課程，兩種語言的加選、退選、登記與取消訊息都附開課學校與系所 | `registration_agent.py`（`section_place`） |

課程名稱的英文對照來自 `core/catalog_data.py` 的 `ENGLISH_ALIASES`（每門課第一個英文名稱），學校名稱來自 `SCHOOLS`；系所與示範教師名稱由 `i18n.py` 轉換。

## 複審後的修正

複審（以 `v3.4.0` 及上述修改為準）指出五個問題，前兩項會送出學生沒有要求的正式選課異動。

| 問題 | 原因 | 修正 | 程式 |
|---|---|---|---|
| 指定初選的請求會異動正式課表：加退選期間說 “register me … in initial registration” 會直接正式加選，「取消初選登記」會退掉已選上的課 | 只有部分中文加選句標記「限初選」；英文與中文的取消登記都沒有標記，進入加退選期間的一般加退選 | 原句提到「初選」「登記」或 “initial registration／pending registration” 時一律標記限初選（`Signals.initial`、`Command.initial_only`）。不是初選期間就回 `409 REGISTRATION_CLOSED`，說明「正式課表沒有變更」，不做任何寫入 | `registration_agent.py`（`analyze`、`understand`、`registration_tool`）、`chat_enrollment.py` |
| 英文班號辨識不出時加到另一班：“CS201 section AB” 實際加了 A 班 | 英文只接受單一字母或短數字的班號，辨識失敗就當成沒指定，再選中唯一符合的班別 | 學生寫的班號照原文保留（`section_tokens`）。這門課沒有該班時，列出這門課的班別請學生選（「找不到你指定的班別「AB」」），學生點選後才寫入；一次寫了兩個不同班別也必須點選 | `registration_agent.py`（`grounded_target`、`registration_tool`） |
| 試排漏掉學生指定的門數和時段：「兩門、週二上午與週四下午」英文變成三門且只保留週二，中文把週四也當成上午 | 整句第一個時段套用到所有日期；模型漏填門數時回到預設 3 門；“afternoon” 也被當成 “noon” | 把句子依「與、和、逗號、and」拆成子句，每個星期使用自己子句的時段；星期與時段都取自原句（模型漏掉的星期會補上，「週五沒空」不列入）。門數以原句為準，例如 “two Edge AI courses” 也算兩門；原句的門數超出 1–5 時請學生重說 | `chat.py`（`message_windows`、`grounded_windows`、`ground_plan`、`COUNT`） |
| 選課 Agent 缺少查詢助理已有的個資遮蔽 | 中文自由句與英文選課直接把原句送給模型 | 遮蔽移到共用的 `agent/privacy.py`，兩條路徑送出前都遮蔽學生本人的姓名、帳號、電子郵件、學號、電話、密碼與權杖；規則把關與課號比對仍用原句 | `privacy.py`、`registration_agent.py`（`model_input`）、`chat.py`（`classify`） |
| 英文介面的兩條失敗路徑仍顯示中文 | 試排確認 API 與錄音錯誤只有中文訊息 | 英文試排卡片對照 `PLAN_EXPIRED` 等代碼；錄音聽不清楚時依辨識到的文字回英文說明；英文訊息若仍收到中文錯誤，改用英文對照或通用的英文說明 | `chatText.ts`、`RecommendationCard.tsx`、`useConversation.ts`、`voice.py`（`unclear`） |

這些修正都在模型前後的規則層（讀學生的原句），模型的輸出無法推翻。限初選、班號與時段的判斷不依賴模型，因此 `CHAT_STUB` 測試與實機模型的結果相同。

## 對應老師需求（Database.pdf）

| 需求 | 修正後 |
|---|---|
| T-01 自然語言加選、退選 | 英文照常；中文提供相同功能（自由句與完整指令皆可） |
| T-04、T-05 衝堂與 18 學分，兩個入口相同 | 中英文助理與網頁呼叫同一個交易服務，回相同錯誤代碼；錯誤說明使用提問的語言 |
| T-09 LangGraph | 中英文加退選共用 `registration_agent` 圖 |
| T-10 Llama 3.2 3B | 中文自由句也由 `llama3.2:3b` 解析（效能紀錄用途 `chinese_intent`） |
| T-11 Agent 經指定工具存取資料庫 | 兩種語言使用同一組工具；模型輸出的課號必須出現在學生原句中 |
| T-12、T-13 權限分離、共用資料庫 | 不變；助理只處理登入學生本人的選課 |

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 205 passed，0 skipped |
| 中英文一致的新測試 | `backend/tests/test_bilingual_agent.py` | 13 passed：中文自由句與防護、完整指令不呼叫模型、英文衝堂寫出英文課名、英文班別／結果／課表／查課無中文、中文階段名稱、名稱轉換、英文推薦與研究路徑無中文、18 種英文訊息的整份回應無中文；複審：限初選的請求不異動正式課表、不存在的班別不改加別班、試排保留每天的時段與門數、選課 Agent 送模型前遮蔽個資、英文錄音聽不清楚時用英文說明 |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端編譯 | `cd frontend && npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫與 API） | 23 passed，含新測試「英文回覆的標籤、班別、推薦卡片與錯誤都用英文，中文回覆維持中文」（含試排逾期與英文錄音聽不清楚）；教師規格測試另檢查英文加選回覆整則無中文 |

調整的既有測試：

- `test_v2.py` 語音辨識測試：語音的 `transcript` 改為 Whisper 實際聽到的文字（轉成繁體），課名改在回覆中檢查。
- `test_integrations.py`：「可以幫我退選資料庫設計嗎」現在視為請求，與英文 “Can you drop …?” 一致；未附請求序號時回 `422 IDEMPOTENCY_KEY_REQUIRED`。
- `v2.spec.ts`、`chat-drop.spec.ts`：中文成功訊息仍以「已加選 國立臺灣師範大學 …」「已退選」「已取消」開頭。
- `test_chat_diagnostics.py`：模型欄位型別錯誤時，「推薦兩門週二的課」改為兩門、週二整天（原本是預設 3 門、沒有時段）。
- `ui-state.spec.ts`：推薦卡片的草案到期時間改為 10 分鐘後（實際草案最長 15 分鐘；瀏覽器計時器無法等待超過約 24 天，2099 年的到期時間會被當成已到期）。

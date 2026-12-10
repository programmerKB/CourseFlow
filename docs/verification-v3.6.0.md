# CourseFlow v3.6.0 驗收：教師查看全部課程名單與錯誤修正

本文件記錄 v3.6.0 相對於 v3.5.1 的變更。新增一項教師功能，並修正三輪檢查找到的錯誤。資料庫仍為 migration `0007`，`.env` 不需修改。v3.5.1 的修正與驗證見 [v3.5.1 驗證報告](history/verification-v3.5.1.md)。

## 新功能：每位老師都可查看所有課程的修課名單

| 項目 | 行為 | 程式 |
|---|---|---|
| 班別清單 | 「我的授課」列出所選學期的所有班別、授課老師與正式選課人數。本人授課的班排在最前面，標示「我的授課」 | `services/instructor.py`（`teaching_sections`）、`TeachingPage.tsx` |
| 搜尋與篩選 | 可搜尋課號、課名、老師或系所，或勾選「只看我教的班」 | `TeachingPage.tsx` |
| 名單 | 任一班的 `ENROLLED` 學生（學號、姓名、目前成績）都可查看；回應的 `can_grade` 表示能否登錄成績 | `services/instructor.py`（`roster`） |
| 成績 | 只有授課老師能登錄或修改成績。其他老師的班不顯示成績輸入欄；直接呼叫 API 回 `403 NOT_SECTION_INSTRUCTOR` | `services/instructor.py`（`owned_section`、`set_grade`） |
| 授課老師名稱 | 有登入帳號的老師顯示帳號名稱（例如「示範授課教師 02」），沒有帳號時顯示教師主檔名稱。示範資料中同校教師主檔同名，帳號名稱才分得出是誰 | `services/instructor.py`（`section_summaries`） |

學生與管理員仍不能使用教師 API（`403`）；不在該學期的班別或錯配的修課紀錄回 `404`。

## 錯誤修正

| 問題 | 修正後 | 程式 |
|---|---|---|
| 助理回覆的課表沒有班別 | 「我的課表」、“What is my timetable?” 列出 `CS101 程式設計 A 班`、`CS101 Programming, section A`；網頁「我的課表」清單也顯示班別 | `chat.py`、`TimetablePage.tsx` |
| 「我可以修 CS201 嗎」只列出課程清單 | 「我可以修／我能修／CS201 可以修嗎」和「我可以加選…嗎」、“Can I take …?” 一樣由選課 Agent 檢查資格；班別不存在時列出這門課的班別。「我修過」「修改」不受影響 | `registration_agent.py`、`chat.py` |
| “Show my classes on Monday” 列出全校的課 | 改查學生本人的課表 | `chat.py`（`ENGLISH_QUERIES`） |
| “drop all my courses” 被當成課名 | “all my courses”、“everything”、「所有課」、「全部退掉」都回覆一次只能處理一門課，不寫入 | `registration_agent.py`（`ALL_COURSES`） |
| 重送鍵沿用造成舊結果重播 | 加選時連線中斷（但其實已成功），之後退選再按同一個加選，前端會沿用舊的 Idempotency-Key，伺服器重播舊的「選課成功」。現在只要有一次選課變更成功，就不再沿用其他失敗時保留的鍵；網頁與選課助理都適用 | `App.tsx`（`mutate`）、`useConversation.ts` |
| 分發結果信顯示代碼 | 分發通知信的結果由 `ACCEPTED`／`REJECTED` 改為「錄取」／「未錄取」 | `worker.py`（`build_notice`） |
| 登入回應時間洩漏帳號是否存在 | 帳號不存在時也驗證一次假的密碼雜湊，回應時間和密碼錯誤相同 | `core/auth.py` |

## 檢查過、維持原設計的行為

| 行為 | 理由 |
|---|---|
| 初選期間重複登記同一班回「已登記」 | 與網頁相同的冪等設計，不會重複寫入 |
| 退選後重新加選同一班沿用原成績 | 同一筆 `enrollment_id`，由 `test_at43_*` 明確規定 |
| 「只有早上有空」這類沒有星期的時段請學生補上星期 | 保守設計，不猜測可上課的日期 |
| “Add CS201 A, it meets every week” 請學生選班 | 逗號後的文字不確定是不是班號時不猜，寧可請學生選 |

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 237 passed，0 skipped |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端編譯 | `cd frontend && npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫與 API） | 24 passed |

新增與調整的測試：

| 檔案 | 內容 |
|---|---|
| `test_teacher_spec.py` | 每位老師看得到學期所有班別、本人班別排前並標示、授課老師顯示帳號名稱；其他老師的班名單可讀、`can_grade` 為 false、登錄成績回 `403` |
| `test_review_fixes.py` | 三校課庫老師可讀其他系所的名單但不能登分；不存在的帳號登入也會驗證密碼雜湊 |
| `test_bilingual_agent.py` | 課表回覆含班別；「我可以修…嗎」走選課 Agent 的資格檢查；“my classes” 查本人課表；「所有課」“all my courses” 不寫入 |
| `test_email_delivery.py` | 分發結果信以中文顯示錄取與未錄取 |
| `ui-state.spec.ts` | 選課變更成功後，先前失敗保留的請求編號不再沿用 |
| `teacher-spec.spec.ts` | 「只看我教的班」篩選；搜尋並打開其他老師的班，只能查看、沒有成績輸入欄 |

## 部署

在既有 v3.5.1 或 v3.5.0 部署目錄執行 `sudo ./deploy.sh --skip-seed`。前後端一起更新：舊前端搭配新後端時，「我的授課」會列出所有班別，但其他老師的班仍會顯示成績輸入欄，儲存時才回 `403`。

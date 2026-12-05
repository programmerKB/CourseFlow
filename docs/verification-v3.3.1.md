# CourseFlow v3.3.1 驗收

驗收日為 2026-12-05（臺北時間）。本版依 v3.3.0 對照老師 `Database.pdf` 的審查結果修正，沒有新的 migration（仍為 `0007`），API 路徑不變。驗收使用本機 PostgreSQL 16 的隔離資料庫（名稱以 `_test` 結尾），英文 Agent 另以 Windows 主機 Ollama 上的實際 `llama3.2:3b` 測試。

## 審查問題與修正

| 審查問題 | 原因 | 修正 | 驗證 |
|---|---|---|---|
| 預設部署無法加選、退選 | 預設情境為初選；公開的 115-1 被固定在初選，分發公布後停在「結果已公布」，永遠到不了加退選。 | `deploy.sh` 與 `app.seed` 預設改為加退選情境；公開學期依序經過初選、分發、加退選。新增 `python -m app.manage open-add-drop [--days N]`，一步截止初選、公布分發並開放加退選；`.env` 新增 `ADD_DROP_START_AT`／`ADD_DROP_END_AT`。未設定時，與初選重疊的加退選時段自動移到初選截止之後（至少兩週）。 | AT-27、`test_public_initial_term.py`、`test_review_fixes.py`、`test_initial_window.py`、部署腳本測試 |
| 三校課庫班別沒有可登入的授課教師 | 課庫的 9 位教師只有教師資料列，沒有 `INSTRUCTOR` 帳號，41 個可選班別無人能查名單。 | 種子為 9 位教師建立帳號（`teacher-ntu-ee`、`teacher-ntust-et` 等，密碼同其他示範帳號）。 | AT-50：預設資料 57 個可選班別全部有教師帳號 |
| 教師頁切換學期後停在錯誤頁 | 切換學期時，名單請求仍帶舊學期的班別 ID，回 `404` 後整頁顯示錯誤。 | 班別清單標記所屬學期，只以新學期清單中的班別查名單；名單錯誤只顯示在名單區，可單獨重試。 | Playwright「教師切換學期只查新學期的班別」：修正前第一個名單請求為 `404`，修正後為 `200` |
| 初選登記可衝堂、超過 18 學分 | 初選登記只檢查班別是否開放，衝堂、學分與先修等到分發才處理。 | 登記當下執行 §4.2 規則 1–5（容量除外），已選課與待分發登記一併計算；重送同一班仍為同一筆。網頁、英文與中文助理、語音共用同一服務。 | AT-49 |
| Gmail 確認信缺少實收證據 | 確認信只在正式選課（加退選或分發錄取）時寄出，舊預設部署到不了加退選。 | 預設部署即可加選並排入確認信；README 新增「驗收：正式選課後收到 Gmail 確認信」步驟。 | 英文 Agent 實測加選後排入 1 封確認信；實寄收件待部署主機補驗 |
| 既有超修紀錄 | migration `0006` 封頂學分上限，但不自動退掉學生既有的選課。 | 維持不自動退選（避免未經同意變更選課），以 `python -m app.manage credit-overloads` 列出，README 說明處理方式；之後的加選一律依 18 學分拒絕。 | AT-44 |

## 最終檢查發現的問題

| 問題 | 影響 | 修正 |
|---|---|---|
| 資格查詢在初選期間回「目前不在可操作的選課階段」 | 課程詳情的「檢查目前選課條件」與兩個助理的資格查詢，在初選期間都說無法選課，與實際可登記不符。 | 資格查詢依階段使用規則：加退選用正式加選檢查，初選用登記檢查（含待分發登記），其他階段才回 `REGISTRATION_CLOSED`。英文助理在初選期間回覆可登記、錄取以分發結果為準。新增測試。 |
| 衝堂訊息只提到已選課 | 初選期間的衝堂可能來自待分發登記，訊息容易誤解。 | 中文改為「此班別與目前課表或已登記班別的上課時間重疊」，英文同步。 |
| 設定檢查可能讓 API 無法啟動 | 若在設定驗證中比對 `ADD_DROP_START_AT` 與 `INITIAL_END_AT`，執行 `open-add-drop` 後 `.env` 未更新時 API 會啟動失敗。 | 設定只檢查 `ADD_DROP_*` 成對且起訖順序正確；與初選截止的比較改在 `configure_initial` 依資料庫實際時段進行。 |

## 教師需求對照（Database.pdf）

| 項目 | 要求 | 結果 |
|---|---|---|
| T-01 | 英文自然語言加選、退選 | 符合。LangGraph `english_registration` + Llama 3.2 3B，實測見下節 |
| T-02 | Web 介面加選、退選 | 符合。預設部署即為加退選期間 |
| T-03 | 選課完成後經 Gmail API 寄確認信 | 符合。成功加選與分發錄取都在同一交易排入確認信，Worker 經 Gmail API 寄出；實寄收件待補驗 |
| T-04 | 不得衝堂，兩入口一致 | 符合。網頁、英文助理同一檢查；初選登記也檢查 |
| T-05 | 每學期最多 18 學分，兩入口一致 | 符合。`min(個人上限, 18)`，資料庫 `CHECK` 約束；初選登記也檢查 |
| T-06 | 教師查授課班別學生名單 | 符合。所有可選班別都有可登入的教師 |
| T-07 | 教師新增、更新成績 | 符合 |
| T-08 | PostgreSQL | 符合。Docker 全新冷啟（AT-13）待部署主機補驗 |
| T-09 | LangGraph | 符合 |
| T-10 | Llama 3.2 3B | 符合。實測 `server_model` 為 `llama3.2:3b` |
| T-11 | Agent 經指定工具存取資料庫 | 符合。工具序列 `llama.parse_intent → resolve_section → add_course／drop_course` |
| T-12 | 學生、教師權限分開 | 符合。他系教師查名單回 `404`，學生呼叫教師 API 回 `403` |
| T-13 | Web 與 Agent 共用資料庫 | 符合 |

## 英文 Agent 實測

全新資料庫、預設部署設定（加退選情境、`PUBLIC_INITIAL_TERM_ID` 為 115-1）、`CHAT_STUB=false`，以 `student05`（已選 15 學分）依序送出：

| 指令 | 結果 | 工具 | 模型耗時 |
|---|---|---|---|
| Please add CS101 section A. | `200`，`ENROLLED`，18.0／18.0 學分 | parse_intent → resolve_section → add_course | 5,796 ms（含模型載入 4,484 ms） |
| Can you enroll me in CS303 section A? | `409` `CREDIT_LIMIT_EXCEEDED`（21.0 學分） | 同上 | 483 ms |
| Please drop CS101 section A. | `200`，`DROPPED`，回到 15.0 學分 | parse_intent → resolve_section → drop_course | 477 ms |
| I want to add CS302 section A. | `409` `TIME_CONFLICT`（與 CS201 A 衝堂） | parse_intent → resolve_section → add_course | 482 ms |

加選成功後 Outbox 有 1 筆 `REGISTRATION_CONFIRMATION`；被拒絕的加選與退選不排確認信。

## 部署模擬

- **全新預設部署**：階段 `ADD_DROP`；網頁加選到 18 學分，英文助理再加到 21 學分回 `CREDIT_LIMIT_EXCEEDED`，英文退選成功；學生加選 NTUST-ET-001 A 後，`teacher-ntust-et` 可查名單並登分。
- **既有初選部署**（`--scenario initial`，`.env` 將初選延長到 12/31）：部署時加退選自動移到 12/31 之後；初選期間登記衝堂的班回 `TIME_CONFLICT`。`open-add-drop` 截止初選、公布分發（錄取 2 筆）並開放加退選；重複執行不會重複分發。下次部署 `INITIAL_*` 被略過並提示，部署繼續；網頁退選成功。分發後設定 `ADD_DROP_*` 可調整加退選時段，早於初選截止則拒絕。

## 測試結果

- **PostgreSQL 與 API** 190 項全部通過（含 FFmpeg 音訊整合測試，無略過）。新增 `test_review_fixes.py` 4 項，更新 `test_initial_window.py`（分發後略過初選設定、`ADD_DROP_*` 驗證）與 `test_public_initial_term.py`（公開學期進入加退選）。
- **瀏覽器與前端** 19 項 Playwright 全部通過（新增教師切換學期），TypeScript 與 Vite 建置成功。
- **部署** 16 項腳本測試與 Shell 語法檢查通過（新增預設情境與加退選時段設定檢查）。

## 待補驗

- 正式選課確認信的實寄收件（AT-40），步驟見 README「驗收：正式選課後收到 Gmail 確認信」。
- AT-13 Docker 全新冷啟與重啟、真人麥克風錄音。

## 升級

從 v3.3.0 執行 `sudo ./deploy.sh`（不加 `--skip-seed`，原本使用區網 HTTPS 時加 `--https`），種子會補建 9 位教師帳號，既有學期時段與選課資料不變。沒有 migration；`ADD_DROP_START_AT`／`ADD_DROP_END_AT` 為選填。原本在初選模式的部署，要立刻進入加退選時執行 `sudo docker compose exec api python -m app.manage open-add-drop`。

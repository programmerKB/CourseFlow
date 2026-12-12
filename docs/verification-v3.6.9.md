# CourseFlow v3.6.9 驗收：確認信附完整課表、教務管理改用功能選單

本文件記錄 v3.6.9 相對於 v3.6.8 的變更。沒有新的 migration，`.env` 不需修改。v3.6.8 的驗收見 [v3.6.8 驗證報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.8/docs/verification-v3.6.8.md)。

## 需求與決定

### 選課確認信

| 項目 | 決定 |
|---|---|
| 主旨 | `{學期} 選課確認：{姓名}（{學號}）加選 {課號} {班別}｜Course registration confirmed`；一次多門加「等 N 門」，分發錄取寫「分發錄取」 |
| 稱呼 | 「{姓名}（學號 {學號}）您好：」／「Dear {姓名} ({學號}),」 |
| 學分 | 醒目列出「本學期已選 X / 上限 Y 學分」與「Registered: X / Y credits」 |
| 目前課表 | HTML 版用與「寄送課表」相同的週課表（星期一到星期日），本次課程標示「本次加選」（分發為「本次錄取」）；純文字版列正式選課，有初選待分發時另列 |
| 適用範圍 | 網頁加選、中英文助理加選、試排確認加選（`ADD`、`PLAN`）與分發錄取（`ALLOCATION`）；退選仍不寄信 |
| 資料 | 確認信事件的 payload 加上 `student_name`、`student_no` 與 `timetable`（加選寫入後在同一交易擷取的課表快照）；不改資料表 |
| 升級相容 | 升級前已排入、payload 沒有 `timetable` 的事件照舊格式（純文字、舊主旨）寄出，不會失敗 |
| 日誌 | Worker 只記錄事件 ID 與錯誤代碼，不記錄姓名或學號 |

### 教務管理「功能」下拉選單（只改前端）

| 項目 | 決定 |
|---|---|
| 選單 | 頁面最上方原生 `<select>`，標籤「功能」，旁邊顯示目前學期；選項依序為學生選課、開課班別、選課時程、公布與初選分發、Email 通知狀態、登入通知狀態、LLM 推論效能、建立學期草稿 |
| 只顯示一個區塊 | 只掛載選到的區塊，其他區塊不 render、不打 API。原本 `AdminTerm` 拆成選課時程、開課班別、公布與初選分發三個子元件；「選課時程」未儲存的修改與「建立學期草稿」表單留在 `AdminPage` |
| 網址 | `?admin=students｜sections｜schedule｜publish｜notifications｜login-alerts｜llm｜create-term`。下拉選單切換用 `pushState`（上一頁回到前一個功能）；重新整理停在原功能；從其他頁面切回「教務管理」時帶回上次的功能；無效或沒有參數時顯示「學生選課」 |
| 固定與捲動 | 選單 `position: sticky` 固定在上方，切換後若已捲過選單就捲回區塊頂端 |
| 未儲存提醒 | 「選課時程」改了沒儲存、或「建立學期草稿」已填寫時切換，先跳「有尚未儲存的變更，確定要離開嗎？」：「留在此頁」保留修改，「捨棄並離開」清除後切換。對話框沿用共用的 `Modal`，`ConfirmDialog` 專供選課送出，維持不變 |
| 開課班別編輯視窗 | 切換功能時整個區塊卸載，`SectionEditor` 隨之關閉 |
| 跨區塊資料 | 每次切到某個區塊都會重新掛載並重新載入，另沿用 `revision`（學生選課、登入通知、LLM 推論效能） |
| 沒有學期 | 登入通知狀態、LLM 推論效能、建立學期草稿照常可用；需要學期的功能顯示「尚無學期」並提供「建立學期草稿」按鈕 |
| 建立學期草稿後 | 切到新學期的「選課時程」 |
| 手機 | 700px 以下選單寬度 100%，不顯示快捷鍵提示 |
| 加分項 | 實作 `Alt + 1～8` 快捷鍵（處理中或對話框開啟時不切換）。選項旁的數字標記需要同時載入各區塊的資料，與「只載入選到的區塊」衝突，所以不做 |

## 變更

| 檔案 | 變更 |
|---|---|
| `backend/app/services/timetable_mail.py`（新增） | 從 `worker.py` 移出週課表排版並一般化：`timetable_lines`、`week_grid_html` 可標示指定課程；`timetable_email_lines`、`timetable_email_html` 維持課表信原本的輸出 |
| `backend/app/worker.py` | 改從 `timetable_mail` 匯入課表信排版，寄送流程不變 |
| `backend/app/services/registration.py` | `queue_registration_confirmation` 的 payload 加上學生姓名、學號與課表快照 |
| `backend/app/services/gmail.py` | `build_confirmation` 產生新主旨、雙語純文字與 HTML（`multipart/alternative`）；沒有課表快照時改走 `build_legacy_confirmation`（舊格式） |
| `frontend/src/pages/admin/AdminPage.tsx` | 功能選單、`?admin=` 狀態、各區塊拆成子元件、未儲存提醒、`Alt + 1～8` |
| `frontend/src/useCourseLocation.ts`、`App.tsx` | 新增 `adminPanel`、`selectAdminPanel`；回到教務管理時帶回上次的功能（`localStorage`） |
| `frontend/src/style.css` | `.admin-toolbar`（sticky、手機全寬） |
| 測試 | 後端 AT-40／AT-41 與 AT-15 檢查新欄位與信件內容，新增三種加選入口的確認信測試，舊格式相容測試；Playwright 管理員流程改用功能選單，新增網址還原、未儲存提醒、離開確認時按上一頁、沒有學期、手機寬度五個測試 |
| README、需求說明書、架構文件 | 確認信內容、功能選單操作、教務管理截圖 `docs/images/admin.png`；版本 3.6.9（需求說明書 4.17） |

## 複查修正

| 問題 | 影響 | 修正 |
|---|---|---|
| 「尚未儲存的變更」確認視窗開著時按瀏覽器「上一頁」，底下的區塊已經換掉，視窗卻還開著 | 接著按「捨棄並離開」會清掉另一個區塊的編輯（或沒有清掉原本的修改） | 功能因上一頁／下一頁改變時關閉確認視窗；新增測試「離開確認開著時按上一頁…」，修正前會失敗 |

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 304 passed，0 skipped |
| 確認信 | `test_at40_*`、`test_at41_*`、`test_confirmation_names_the_student_and_carries_the_whole_timetable`、`test_at15_*`、`test_confirmation_shows_submission_time_in_taipei` | 網頁 CS101、英文助理 CS201、中文助理 EE101 依序寄出 3 封，學分 3.0／6.0／9.0；最新一封的主旨、稱呼、學分、7 欄週課表與「本次加選」正確，不列空的待分發；試排確認（`PLAN`）與分發錄取（`ALLOCATION`）同樣帶姓名、學號與課表；舊 payload 以純文字舊主旨寄出 |
| 前端型別與編譯 | `npx tsc -b`、`vite build` | 通過 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫、API、通知 Worker 與測試用 Mailpit） | 32 passed |
| 實際收信 | E2E 後查 Mailpit | 主旨如「115-1 示範學期 選課確認：示範同學 05（B11500005）加選 CS101 A｜Course registration confirmed」、「… 加選 DEMO-501 A 等 2 門｜…」；HTML 週課表與清單標示本次課程 |
| 日誌 | 搜尋 Worker 日誌中的學號與姓名 | 0 筆 |
| 手機 | 375px 開啟 `/admin?admin=sections` | 選單在畫面內且寬度填滿，頁面沒有水平捲動 |

## 部署

在既有部署目錄執行 `sudo ./deploy.sh --skip-seed`（使用 HTTPS 時加 `--https`），不需改 `.env`。之後：

1. 以 `admin` 登入「教務管理」，確認上方有「功能」選單、預設顯示「學生選課」；切到「Email 通知狀態」後重新整理仍停在該功能，按上一頁回到「學生選課」。
2. 以 `student05` 在加退選期間加選 CS101 A，收件匣的確認信主旨含「示範同學 05（B11500005）加選 CS101 A」，內容有「本學期已選 X / 上限 18.0 學分」與週課表。

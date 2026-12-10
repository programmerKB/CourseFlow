# CourseFlow v3.6.1 驗收：教師名單顯示待分發學生

本文件記錄 v3.6.1 相對於 v3.6.0 的變更。資料庫仍為 migration `0007`，`.env` 不需修改。v3.6.0 的功能與驗證見 [v3.6.0 驗證報告](history/verification-v3.6.0.md)。

## 問題

教師登入後反映兩件事：

1. 在「課程查詢」看得到課程，卻點不進修課名單。名單只放在「我的授課」，課程查詢的教師檢視只有一個標籤。
2. 學生已經選了課，教師名單卻是空的。115-1 學期當時在初選階段，學生選課只會建立 `PENDING` 的初選登記，分發錄取後才成為 `ENROLLED`。名單只列 `ENROLLED`，所以看不到任何學生。

## 修正

| 項目 | 修正後 | 程式 |
|---|---|---|
| 待分發學生 | 名單下方另列「初選登記（待分發）」：學號、姓名、登記時間，只能查看、不能登分。分發錄取後才移到上方正式名單 | `services/instructor.py`（`roster` 的 `pending_items`）、`TeachingPage.tsx` |
| 班別卡片 | 有人初選登記時顯示「初選登記 N」 | `services/instructor.py`（`section_summaries` 的 `pending_count`） |
| 只有待分發學生時 | 不再顯示放大的「目前沒有正式選課學生」區塊，改為一行說明，待分發名單直接出現在畫面上 | `TeachingPage.tsx` |
| 從課程查詢打開名單 | 教師在「課程查詢」的每一班都有「查看修課名單」，在「我的授課」直接打開該班，並清除會把它藏起來的搜尋與「只看我教的班」 | `App.tsx`、`TeachingPage.tsx`（`focus`） |
| 回到我的授課 | 指定的班別只套用一次；之後從側欄回到「我的授課」會回到預設的班，不會被拉回之前打開的班 | `App.tsx`（`onFocusApplied`） |
| 文件連結 | `history/verification-v3.5.1.md` 指向 v3.5.0 報告的相對連結修正 | `docs/history/verification-v3.5.1.md` |

成績權限不變：只有授課老師能登錄成績，待分發學生沒有 `enrollment_id`，不能登分。

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 237 passed，0 skipped |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端編譯 | `cd frontend && npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫與 API） | 24 passed |

調整的測試：

| 檔案 | 內容 |
|---|---|
| `test_teacher_spec.py`（AT-42） | 待分發的初選登記出現在 `pending_items`、班別的 `pending_count` 為 1，正式名單仍只有 `ENROLLED` 學生；已退選學生兩邊都不出現 |
| `teacher-spec.spec.ts` | 從「課程查詢」按 CS201 的「查看修課名單」，打開唯讀名單；之後從側欄回到「我的授課」顯示預設的 CS101 A 班 |

另在隔離環境以畫面截圖確認：初選登記的班別卡片顯示「初選登記 1」，名單下方列出待分發學生。

## 部署

在既有 v3.6.0、v3.5.1 或 v3.5.0 部署目錄執行 `sudo ./deploy.sh --skip-seed`，之後在瀏覽器按 Ctrl+F5 重新載入。前後端一起更新：舊前端搭配新後端不會顯示待分發學生，新前端搭配舊後端則只顯示正式名單。

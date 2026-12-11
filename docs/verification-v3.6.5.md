# CourseFlow v3.6.5 驗收：管理員查看學生選課、待分發學生也能登錄成績

本文件記錄 v3.6.5 相對於 v3.6.4 的變更。新增 migration `0008`（`application_grades`），既有資料表與資料不變，`.env` 不需修改。v3.6.4 的驗收見 [v3.6.4 驗證報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.4/docs/verification-v3.6.4.md)。

## 一、管理員查看學生選課

管理員不需登入學生帳號，就能查看每位學生本學期的選課。

| 檔案 | 變更 |
|---|---|
| `api/admin.py` | 新增 `GET /admin/terms/{term_id}/students`（`q` 依學號、姓名或帳號搜尋，`page`、`page_size` 最多 100）與 `GET /admin/terms/{term_id}/students/{student_id}/timetable` |
| `services/admin.py` | `list_students`：該學期有修課資格的學生，附學校系所、正式選課門數與學分、學分上限、待分發門數，依學號排序。`student_timetable`：與學生「我的課表」共用 `timetable_snapshot`，查無此學期的學生回 `404 STUDENT_NOT_FOUND` |
| `AdminStudents.tsx`（新增） | 「教務管理」的「學生選課」面板：搜尋、分頁、「查看課表」對話框（正式選課與初選待分發分開列出，含教師與上課時間） |
| `useAdminQuery.ts`（新增） | 管理頁各面板共用的讀取 hook，從 `AdminPage.tsx` 移出，並可在資料變更時重新載入 |

兩個路由都限 `ADMIN`（學生 `403`、未登入 `401`），只讀不寫，不產生稽核紀錄。

## 二、還沒分發也能登錄成績

授課教師可在「我的授課」的「初選登記（待分發）」名單先登錄或修改成績。

| 檔案 | 變更 |
|---|---|
| `alembic/versions/0008_application_grades.py`（新增） | `application_grades(application_id PK/FK, score numeric(5,2) CHECK 0–100, graded_by_user_id, created_at, updated_at)`；`course_app` 可讀寫，`course_public` 無權限。降級時若已有待分發成績則拒絕，避免遺失資料 |
| `api/instructor.py` | 新增 `PUT /instructor/terms/{term_id}/sections/{section_id}/applications/{application_id}/grade` |
| `services/instructor.py` | 名單的 `pending_items` 附 `application_id`、`score`、`graded_at`。`set_pending_grade` 與正式選課的 `set_grade` 共用 `save_score`：只限本人授課的班（`403 NOT_SECTION_INSTRUCTOR`），0–100、兩位小數，相同分數不變更，新增與修改都寫稽核。已分發或取消的登記回 `404 APPLICATION_NOT_FOUND` |
| `services/registration.py` | 分發錄取時 `carry_application_grade` 在同一交易把成績移到新的選課（`grades`），保留原評分教師與時間，記 `GRADE_CARRIED_OVER` 稽核。未錄取的成績不採用 |
| `TeachingPage.tsx` | 待分發名單加上「目前成績」與成績輸入欄，與正式名單共用同一個輸入元件 |

分發持有學期的排他鎖，待分發成績寫入先取學期共享鎖，兩者互斥：分發進行中送出的成績會等分發完成，不會寫到已處理的登記。取消登記後同一位學生再登記同一班時沿用原登記，先前的成績會再出現。

## 新增測試

| 測試 | 內容 |
|---|---|
| `test_admin_sees_each_students_courses_without_their_account` | 權限（學生 `403`、未登入 `401`）、搜尋、依學號排序、總數等於該學期有資格的學生數；管理員看到的課表與學生「我的課表」相同；不寫入稽核；未知學生 `404`、未知學期 `404`、`page_size` 超過 100 回 `422` |
| `test_pending_students_can_be_graded_before_allocation_and_keep_the_grade` | 待分發學生登分、相同分數不變更、修改、超出範圍 `422`、其他教師 `403`、學生 `403`；稽核順序 `GRADE_ASSIGNED`、`GRADE_UPDATED`；取消登記後 `404`，再登記後成績恢復；分發後錄取者的成績出現在正式名單並記 `GRADE_CARRIED_OVER`，原待分發成績已移除，舊路徑回 `404`，可在正式名單繼續修改 |
| `ui-state.spec.ts`「教務可搜尋學生並查看課表，不用登入學生帳號」 | 面板列出學生與學分、搜尋參數、課表對話框的正式與待分發課程，沒有加退選按鈕 |
| `teacher-spec.spec.ts`「初選還沒分發也能登錄與修改成績」 | 在測試環境由學生初選登記，教師在待分發名單登錄、修正錯誤輸入、修改成績，重新整理後保留 |

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 261 passed，0 skipped |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端型別與編譯 | `npx tsc --noEmit`、`npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫與 API） | 26 passed |
| Migration `0008` | `alembic downgrade 0007` 後再 `upgrade head`；已有待分發成績時降級 | 升降級成功；有資料時拒絕降級並維持 `0008` |
| 實際資料 | 隔離測試伺服器上以種子資料查詢學生清單與課表 | 學分與門數和學生本人的課表一致 |

## 部署

在既有部署目錄執行 `sudo ./deploy.sh --skip-seed`，migration `0008` 會自動套用。

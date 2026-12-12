# CourseFlow v3.6.8 驗收：所有課程改由 teacher01～teacher04 授課

本文件記錄 v3.6.8 相對於 v3.6.7 的變更。新增 migration `0010`（只轉移資料，不改資料表結構），選課與成績資料不變；`.env` 不需修改。v3.6.7 的驗收見 [v3.6.7 驗證報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.7/docs/verification-v3.6.7.md)。

## 需求與決定

| 項目 | 決定 |
|---|---|
| 授課教師 | 所有班別都由 `teacher01`～`teacher04` 授課；原本由這四位負責的課程（CS101、EE101、研究方向示範課等）不變 |
| 三校課庫 41 班的分配 | 依系所：資工類 NTU-CS、NTUST-CS → `teacher01`（8 班），NTNU-CS → `teacher02`（5 班）；電機／電子／電信類 NTU-EE、NTU-ET、NTUST-EE → `teacher03`（14 班），NTU-TE、NTNU-EE、NTUST-ET → `teacher04`（14 班）。與原本 `teacher01`、`teacher02` 屬資工系、`teacher03`、`teacher04` 屬電子系一致 |
| 教師名稱 | 教師主檔（課程查詢、班別詳情）與帳號名稱（教師名單）都改為登入帳號 `teacher01`～`teacher04` |
| 原本 9 個三校示範教師帳號 | 停用（不能登入），不刪除：用這些帳號登錄的成績與稽核紀錄保留原本的登錄者 |

## 變更

| 檔案 | 變更 |
|---|---|
| `cli/seed.py` | `TEACHERS` 的名稱改為登入帳號；新增 `CATALOG_TEACHERS`（三校課庫各組 → 授課教師），新安裝不再建立 9 位三校示範教師與帳號；移除 `reference_teacher_login` 與 `seed_university_catalog` 不再使用的 `password` 參數 |
| `alembic/versions/0010_teacher_accounts.py`（新增） | 既有部署：四位示範教師仍是種子名稱時才改名（管理員改過的名稱保留）；9 位三校示範教師的班別依上表轉給 `teacher01`～`teacher04`（目標教師不存在時不動）；班別轉完的舊帳號停用。降級時恢復舊帳號、依課號前綴把三校班別還給原教師並恢復名稱 |
| `services/catalog.py` | 教務「新增／編輯開課」的教師選單不列出帳號已停用、且沒有授課班別的教師 |
| `services/admin.py` | 新增或改派班別給帳號已停用的教師時回 `422 INSTRUCTOR_INACTIVE`；原本就由該教師授課的班別仍可修改其他欄位 |
| README、需求說明書、架構文件 | 帳號表、各教師負責的課程、部署說明（migration `0010`）；版本 3.6.8 |

## 複查修正

| 問題 | 影響 | 修正 |
|---|---|---|
| migration `0010` 停用 9 個舊帳號後，教務開課的教師選單仍列出這 9 位（名稱都是「國立臺灣大學 - 示範教師」等） | 管理員可能把新班別指派給無法登入的教師，該班沒有人能查名單或登成績 | 選單排除帳號已停用且沒有授課班別的教師；後端拒絕新指派（`INSTRUCTOR_INACTIVE`）。測試在修正前會失敗 |

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 303 passed，0 skipped |
| Migration `0010` | `test_migration_0010_moves_the_catalog_to_teacher01_04_and_deactivates_old_accounts`：先降級到 `0009` 並重建 v3.6.7 的資料（9 位三校教師、帳號、各自的班別，以及一筆舊帳號登錄的成績），再升級 | 41 班依系所轉給 `teacher01`～`teacher04`、名稱更新；9 個舊帳號仍在但停用，登入回 `401`；成績保留原登錄者，`teacher04` 可查看並修改；再降級時班別、帳號與名稱還原 |
| 種子資料 | `test_every_selectable_section_has_an_instructor_who_can_sign_in` | 所有可選班別的教師都是 `teacher01`～`teacher04`，教師名稱等於帳號，不建立 `teacher-*` 帳號；`teacher04` 可為 NTUST-ET-001 A 登分，`teacher03` 只能查看名單 |
| 停用教師 | `test_sections_cannot_be_given_to_an_instructor_whose_account_is_disabled` | 選單不列出、新增與改派回 `422`；既有班別仍可修改 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫、API、通知 Worker 與測試用 Mailpit） | 28 passed |

前端程式沒有變更，所以沒有重跑型別檢查與編譯。

## 部署

在既有部署目錄執行 `sudo ./deploy.sh --skip-seed`（使用 HTTPS 時加 `--https`），migration `0010` 會自動套用。之後以學生身分在課程查詢確認三校課程的授課教師顯示 `teacher01`～`teacher04`；以 `teacher04` 登入「我的授課」可看到 NTUST-ET 等班別；`teacher-ntu-ee` 等舊帳號無法登入。預設資料把三校課庫放在 115-1，所以 `teacher01` 在 115-1 會有 17 班（原本 4 班、研究方向示範課 5 班、三校課庫 8 班）。

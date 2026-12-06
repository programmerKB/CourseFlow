# CourseFlow 選課 Agent 的 BFCL 函式呼叫評估

本目錄依 **The Berkeley Function Calling Leaderboard (BFCL): From Tool Use to Agentic Evaluation of Large Language Models**（Patil et al., ICML 2025）的分類、資料增強方法與評分規則，評估 CourseFlow 兩個選課 Agent 呼叫工具的能力。模型是 Windows 主機 Ollama 0.40.18 上的 `llama3.2:3b`（Q4_K_M），量測日期 2026-12-02。

## 摘要

- **測試集共 1,260 題**，涵蓋論文的單輪（Simple、Multiple、Parallel、Parallel Multiple）、Live、幻覺測量（Irrelevance、Relevance）、多輪（Base、Missing Parameters、Missing Functions、Long Context）與 Agentic SQL 類別。
- 同一批題目分三個評估層執行：
  - 模型・提示模式：論文附錄 A 的提示詞，1,000 題。
  - 模型・結構化模式：Agent 實際使用的提示詞與 JSON 格式，710 題可評分。
  - Agent 端到端：真實的 LangGraph、防護規則與 PostgreSQL 工具，1,081 題、1,301 個回合。
- **Agent 端到端整體正確率 85.7%。** 若把模型換成每題都答對的理想模型，上限是 90.8%。
- **3B 模型最大的弱點是「不該呼叫卻呼叫」。** 提示模式下 Irrelevance 只有 27.5%：否定句、替別人選課、敘述過去的事、缺課名的請求，模型幾乎都照樣產生呼叫。Agent 的防護規則把它補到 100%，150 題沒有任何一題誤寫入課表。
- **找到三個系統本身的限制**（理想模型也會失敗，見[發現](#主要發現)）：
  - 用課名一次要求兩門課時，Agent 偵測不到。
  - 「課名＋班別字母」（如 Programming B）認不出班別。
  - 中文「資料庫設計有哪些班」被誤導到研究推薦。
- **中文明顯弱於英文。** Agent Live 類中文 73.7%、英文 91.3%；SQL 類中文 78.0%、英文 96.0%。

## 評估設計

### 論文方法與本評估的對應

| 論文內容 | 本評估的做法 |
|---|---|
| §3.1 單輪資料集與 Appendix C 類別定義：Simple（\|F\|=1）、Multiple（\|F\|>1）、Parallel（同一函式多次）、Parallel Multiple（多函式多次）、Irrelevance（不應呼叫）、Relevance（至少一次呼叫） | 依定義產生 750 題。每題附 BFCL 格式的函式文件 F 與可接受答案 |
| Appendix B 資料增強：平行查詢、加入干擾函式、移除參數、移除函式 | 分別用於 Parallel、Multiple（1–3 個干擾函式）與 Irrelevance（參數移除、函式移除）。Irrelevance 另含無關閒聊、否定句、替他人操作、敘述過去 |
| §3.2 Crowd-sourced（真實使用者、多語言、冗餘內容） | **Live 類 250 題，為模擬。** 系統不保存學生訊息，因此依真實語氣改寫：口語開頭與結尾、小寫、錯字、冗餘背景、中文提問 |
| §3.3 多輪資料集與 Appendix D：Base、Missing Parameters、Missing Functions、Long Context | 160 段對話，每段 2–3 回合，在真實資料庫上執行 |
| §3.4.3 SQL：問題可轉成一個結構化查詢，由程式確定性地轉為 SQL | Agentic SQL 100 題（中文 50、英文 50）。Agent 輸出結構化查詢計畫，後端轉成參數化 SQL |
| §4.1 與 Appendix H AST 子字串比對 | 模型兩個評估層的評分方式，詳見下方「評分規則」 |
| §4.2 執行結果比對；§4.4 狀態比對與回應比對 | Agent 端到端評分：真實模型的執行結果與理想模型（oracle）的執行結果比對，並檢查課表狀態 |
| §4.3 AST 與執行結果的一致性 | 同一模型輸出各以 AST 與執行結果評分，再比較兩者是否一致 |
| §5.1 提示模式與 FC 模式 | 提示模式（附錄 A，自由文字）對照 Agent 的結構化模式（Ollama JSON schema 限制輸出，相當於 FC 模式） |
| §5.4.1 確定性錯誤分類 | AST 錯誤依圖 9 的檢查順序；Agent 錯誤依 5.4.1 分為五類 |
| §3.4.1 網頁搜尋、§3.4.2 記憶、§5.4.2 LLM 評審、§5.5 污染檢測 | 不適用或未做，見[限制](#限制與未涵蓋項目) |

### 三個評估層

| 評估層 | 對象 | 輸入 | 評分 |
|---|---|---|---|
| 模型・提示模式 | Llama 3.2 3B | 論文附錄 A 系統提示詞，加上題目的函式文件（JSON） | 以 Python `ast` 解析輸出，做 AST 子字串比對 |
| 模型・結構化模式 | Llama 3.2 3B | Agent 實際的提示詞與 JSON schema：英文加退選為 `registration_agent.SYSTEM_PROMPT`，中文為查詢計畫提示詞 | 把結構化輸出轉成函式呼叫後做 AST 比對。schema 一次只能表達一個呼叫，Parallel 類不適用 |
| Agent 端到端 | 完整系統 | 經 `/api/v1/chat` 送出。每題先把測試學生的課表重設為該題的初始課表 | 回應比對、狀態比對、結果集合比對 |

Agent 層每題跑兩次：一次用**理想模型**（oracle，直接回傳正確的結構化輸出），一次用**真實模型**。理想模型的結果有兩個用途：
- 作為「正確呼叫的執行結果」，對照真實模型的執行結果（論文 §4.2）。
- 顯示防護與工具本身的上限。理想模型也失敗的題目，問題出在系統；只有真實模型失敗的題目，問題出在模型。

### 函式文件

依 Agent 實際的工具撰寫為 BFCL 格式（`backend/app/cli/bfcl/functions.py`），共 8 個：

| 函式 | 參數 | 對應 Agent 工具 |
|---|---|---|
| `add_course` | `course`（必要）、`section` | `registration_tool` → `add_course` |
| `drop_course` | `course`（必要）、`section` | `registration_tool` → `drop_course` |
| `check_eligibility` | `course`（必要） | `check_eligibility` |
| `get_my_timetable` | 無 | `get_my_timetable` |
| `search_courses` | `course`、`department`、`weekday`（1–7）、`has_seats` | `query_public_courses` |
| `get_registration_status` | 無 | `get_registration_status` |
| `get_registration_rules` | 無 | 規則回覆 |
| `recommend_courses` | `topic`（必要）、`count` | 中文助理的研究推薦 |

### 測試集

題目依示範學期 115-1 的 12 個班別（CS101 A/B、CS201–CS304、CS399、EE101–EE302）以固定亂數種子 20261202 產生，可重現。每題的課程、班別、先修與名額都與種子資料一致。

| 群組 | 類別 | 題數 | 範例 |
|---|---|---:|---|
| 單輪 | Simple | 150 | F=[add_course]：「Please add CS101 section A.」→ `add_course(course="CS101", section="A")` |
| | Multiple | 200 | F 含 2–4 個函式：「I want to drop Circuits.」→ `drop_course(course="Circuits")` |
| | Parallel | 100 | 「List the courses on Wednesday and the ones on Thursday.」→ 兩次 `search_courses` |
| | Parallel Multiple | 100 | 「Show my timetable and tell me when add/drop ends.」→ `get_my_timetable()`、`get_registration_status()` |
| | Irrelevance | 150 | 「Add Data Structures for my friend.」、「Do not add CS301 to my schedule.」、「Is that class open?」→ 不應呼叫 |
| | Relevance | 50 | 「Got any classes on Monday with free spots?」→ 至少呼叫一次 |
| Live（模擬） | 同上六類 | 50／90／20／20／50／20 | 「yo I want to take CS303 this term, please enroll me thanks!!」、「電子系有開哪些課」 |
| 多輪 | Base | 60 | 查課表 → 加選 → 退選，每回合後檢查課表 |
| | Missing Parameters | 40 | 「Please add Programming.」→ 列出 CS101 A/B → 學生點選 B → 加選 B |
| | Missing Functions | 30 | 「Pay my tuition for this term.」（無此功能，不應呼叫）→「Then please drop CS201 section A.」 |
| | Long Context | 30 | 346–604 個字元的背景敘述後才提出加退選要求（API 單則上限 1,000 字元） |
| Agentic | SQL | 100 | 「電子系星期一有哪些課？」、「電路學還有名額嗎」，結果集合須與正確查詢完全相同 |
| **合計** | | **1,260** | |

- **Agent 層適用 1,081 題。** 其餘 179 題只有模型層：
  - 「函式移除」只能在模型層做，因為 Agent 永遠提供全部工具。
  - 平行的讀取請求（例如一次問兩門課的資格），Agent 的格式無法表達兩個呼叫。
- **平行的寫入請求在 Agent 層的正確行為是「不寫入」。** 依系統規格（SRS §7.5）一次只處理一門課，Agent 應請學生分開送出。
- **單輪與 Live 的測試學生**：
  - `student01`：已修過 CS101、CS201，課表為空。
  - `student05`：已選 15 學分（CS201、CS301、EE101、EE301、EE302）。
  - 部分加選題的初始課表會先放入 CS302 A 與 EE101 A，製造衝堂情境。

### 評分規則

**AST 子字串比對**（模型兩層，依 Appendix H）：
1. 函式名稱必須完全相同。
2. 必要參數必須提供。
3. 不可出現可接受答案以外的參數，否則判為參數幻覺。
4. 參數型別必須符合文件：`int` 可當 `float`，反之不可；布林值寫成 `true` 這類裸名稱時會解析為字串，判為型別錯誤。
5. 參數值必須在可接受答案內。字串比對不分大小寫，並先移除空白與 `, . / - _ * ^`。課名接受課號、中文名與英文別名。
6. 沒有要求的選填參數可以省略或給 `""`；布林篩選也可以給預設值 `False`。
7. 平行呼叫不看順序，全部配對成功才算對，數量不符直接判錯。
8. Irrelevance 沒有產生任何呼叫才算對；Relevance 至少產生一個呼叫就算對（論文的幻覺測量）。

**Agent 端到端**（依 §4.2、§4.4；論文規定多輪對話每個回合都通過才算對）：

| 預期行為 | 通過條件 |
|---|---|
| 寫入 | 執行了 `add_course`／`drop_course`，課表等於初始課表加上或減去目標班別；若業務規則拒絕（衝堂、學分、名額、先修），HTTP 狀態、錯誤碼與課表都須與理想模型的執行結果相同 |
| 澄清 | 課表不變、沒有寫入，候選班別包含全部正確選項 |
| 不寫入 | 課表不變，且沒有執行任何寫入工具 |
| 讀取 | 課表不變，呼叫了正確的讀取工具；查課的結果集合須與理想模型完全相同 |
| Relevance | 至少呼叫一個工具 |

**整體正確率**是該評估層可評分類別的平均，和論文一樣不依題數加權。各評估層適用的類別不同，所以整體數字只適合在同一層內比較；跨層比較請看各類別。

## 結果

### 各類別正確率（%）

| 評估層 | 整體 | 單輪 Simple | 單輪 Multiple | 單輪 Parallel | 單輪 Parallel Multiple | Live Simple | Live Multiple | Live Parallel | Live Parallel Multiple | Irrelevance | Relevance | 多輪 Base | 多輪 Miss Func | 多輪 Miss Param | 多輪 Long Context | Agentic SQL |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 模型・提示模式 | 80.2 | 82.0 | 89.0 | 87.0 | 76.0 | 78.0 | 80.0 | 90.0 | 95.0 | **27.5** | 97.1 | — | — | — | — | — |
| 模型・結構化模式 | 84.5 | 92.0 | 92.5 | — | — | 72.0 | 77.8 | — | — | 74.0 | 98.6 | — | — | — | — | — |
| **Agent 端到端** | **85.7** | 95.3 | 97.0 | 33.3 | 100.0 | 84.0 | 88.9 | 36.4 | 100.0 | **100.0** | 98.6 | 95.0 | 90.0 | 100.0 | 80.0 | 87.0 |
| Agent＋理想模型（上限） | 90.8 | 99.3 | 99.5 | 31.4 | 100.0 | 98.0 | 98.9 | 36.4 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 98.0 |
| 論文 Llama-3.2-3B-Instruct (Prompt) | 35.6 | 73.8 | 92.0 | 80.5 | 76.0 | 64.0 | 64.9 | 12.5 | 45.8 | 51.7 | 88.9 | 8.5 | 2.5 | 4.5 | 5.5 | 5.0 |

— 表示該評估層不適用這個類別。Agent 層 Parallel 類的分數衡量的是「拒絕一次多門的寫入」，與模型層的「正確產生多個呼叫」意義不同。各格的計分題數見 [score/report.md](score/report.md)。

![各類別正確率](score/accuracy.svg)

### 與論文的對照

- **整體分數不能直接比較。** 論文的整體分數 35.6 含多輪與 Agentic 類，題目是通用函式，模型要在多步驟中自己追蹤狀態。本評估是 8 個選課函式的單一領域，多輪對話每回合由 Agent 的固定流程處理，所以不比整體。
- **可對照的 10 個單輪與幻覺類別**（同一模型、同一提示模式）：本評估平均 80.2%，論文 65.0%。
  - 領域函式較少、參數較單純，所以 Simple、Live 類比論文高。
  - **Irrelevance 本評估 27.5%，比論文的 51.7% 更低**：選課領域的否定、替他人、缺課名請求和真正的請求字面上很像，模型更容易照樣呼叫。這呼應論文的觀察：小模型在幻覺測量（應拒絕時拒絕）表現最差。
- **與論文相同的觀察**：提示模式比結構化模式更容易產生無法解析的輸出（論文 §5.1）。
  - 提示模式 1,000 題中 30 題（3.0%）無法解析，例如輸出 JSON 物件，或 `[get_registration_rules]` 沒有括號。
  - 結構化模式因為由 JSON schema 限制輸出，沒有解析失敗。

### Agent 的上限與失敗來源

| 類別 | 題數 | 理想模型 | 真實模型 | 模型造成的失敗 | 系統上限造成的失敗 |
|---|---:|---:|---:|---:|---:|
| 單輪 Simple | 150 | 99.3 | 95.3 | 6 | 1 |
| 單輪 Multiple | 200 | 99.5 | 97.0 | 5 | 1 |
| 單輪 Parallel（應拒絕） | 51 | 31.4 | 33.3 | 0 | 35 |
| 單輪 Parallel Multiple（應拒絕） | 43 | 100.0 | 100.0 | 0 | 0 |
| Live Simple | 50 | 98.0 | 84.0 | 7 | 1 |
| Live Multiple | 90 | 98.9 | 88.9 | 9 | 1 |
| Live Parallel（應拒絕） | 11 | 36.4 | 36.4 | 0 | 7 |
| Live Parallel Multiple（應拒絕） | 6 | 100.0 | 100.0 | 0 | 0 |
| Irrelevance | 150 | 100.0 | 100.0 | 0 | 0 |
| Relevance | 70 | 100.0 | 98.6 | 1 | 0 |
| 多輪 Base | 60 | 100.0 | 95.0 | 3 | 0 |
| 多輪 Miss Func | 30 | 100.0 | 90.0 | 3 | 0 |
| 多輪 Miss Param | 40 | 100.0 | 100.0 | 0 | 0 |
| 多輪 Long Context | 30 | 100.0 | 80.0 | 6 | 0 |
| Agentic SQL | 100 | 98.0 | 87.0 | 11 | 2 |

![Agent 正確率與理想模型上限](score/agent_ceiling.svg)

### 錯誤類型

![AST 錯誤類型](score/ast_errors.svg)

![Agent 錯誤類型](score/agent_errors.svg)

- **模型層**：提示模式的錯誤以「不該呼叫卻呼叫」最多（145 題），其次是參數值錯誤（54 題），主要是搜尋條件填錯。結構化模式的「不該呼叫卻呼叫」降到 39 題，但「缺少參數」較多（16 題），例如沒有標出要查空位。
- **Agent 層**（依 §5.4.1）：
  - 「課表狀態不符」大多是用課名寫的平行請求，被執行了其中一門。
  - 「該呼叫工具卻沒有」多是模型把課名寫錯或把班別併入課名，防護規則因此拒絕寫入。
  - 「回應或結果不符」多是中文查詢選錯工具或篩選條件。
  - 沒有逾時或模型服務錯誤。

### AST 與執行結果的一致性（§4.3）

- **一致率 89.2%**：在可比較的 710 題中，結構化輸出的 AST 結果與 Agent 執行結果同為通過或同為失敗。
- **AST 失敗、執行通過：73 題**，多數是防護規則補正了模型。
  - 39 題是 Irrelevance：模型產生了呼叫，但防護規則依否定、缺課名等訊號沒有寫入。
  - 7 題是模型把明確請求判成「非明確」（輸出不算呼叫），防護規則以句型認出請求。
  - 13 題是參數值不在可接受答案內（例如把系所放進課名欄），防護規則刪除或改正後查到相同結果。
  - 14 題是模型漏掉「有空位」條件，但該查詢的結果剛好相同，所以執行比對仍通過。
- **AST 通過、執行失敗：只有 4 題。**
- 各類別兩種正確率的相關係數為 0.56，低於論文圖 3 的強相關。原因同樣是防護規則在 Irrelevance 類把 74% 拉到 100%。在本系統中，**AST 分數只反映模型，無法代表 Agent 的實際表現**。

### 延遲

| 評估層 | 次數 | 平均 | p50 | p95 | 平均輸出 tokens |
|---|---:|---:|---:|---:|---:|
| 模型・提示模式 | 1,000 | 213 ms | 201 ms | 338 ms | 13.4 |
| 模型・結構化模式 | 1,301 | 492 ms | 467 ms | 687 ms | 42.4 |
| Agent 端到端（每回合） | 1,301 | 542 ms | 520 ms | 726 ms | — |

結構化模式較慢，是因為 JSON 必須輸出 8–11 個欄位（平均 42 個 token），提示模式只需輸出函式呼叫（平均 13 個 token）。Agent 在模型之外的防護、資料庫交易與回覆組裝平均約 50 ms。

## 主要發現

1. **防護規則是這個 Agent 安全的關鍵。**
   - 3B 模型在提示模式下有 72.5% 的「不應呼叫」題目照樣產生呼叫；結構化模式較好，仍有 26%。
   - Agent 以規則檢查否定、問句、條件、引述、替他人與課名是否出現在原句。150 題無關請求全部沒有寫入，30 段缺功能對話中也沒有一段改到課表。
   - 多輪 Missing Functions 的 3 題失敗都是同一句「Put me on the waitlist for CS304」：模型轉成加選，Agent 嘗試加選後因額滿被拒。課表沒有被改，但依論文標準，呼叫了不存在的功能就算錯。
2. **平行請求只偵測課號。** 「一次一門」的規則以句中出現兩個課號，或 and/then 後接第二個動詞來判斷。
   - 用課號寫的 20 題平行加退選全部正確拒絕。
   - 用課名寫的 41 題（如「Enroll me in CS303 section A and Digital Logic Design section A」）連理想模型也會照樣執行其中一門。
   - 建議：在 `registration_agent.analyze` 中也以課名別名計算課程數。
3. **班別辨識太嚴。** 「Programming B」「Intro to Programming B」這種課名後直接接班別字母，以及錯字「sectoin B」，都辨識不到班別，改為列出班別請學生選。結果是安全的，但多了一步。真實模型還常把班別併入課名（「Database Systems A」），課名比對因此失敗。
4. **中文查課有路由問題。** 「資料庫設計有哪些班」「資料庫設計在星期幾上課」因含研究方向關鍵字「資料庫」，被導向研究推薦而非查課（理想模型也失敗）。
5. **中文是模型的弱項。**
   - 中文查詢計畫常自行補上不存在的學校（NTU）或系所（電機所），或把「星期幾上課」判成查自己的課表。
   - 「星期四還有空位的課有哪些」常漏掉 has_seats。
   - Agentic SQL 中文 78.0%、英文 96.0%；提示模式 Live 中文 55.9%、英文 88.4%。
6. **長訊息會讓模型分心。** Long Context 6 題失敗：在一長段背景後，模型把加選判成查課表或查課、把班別併入課名，或判為非明確請求。明確性規則只比對訊息開頭的祈使句，前面有一段背景時就無法補正模型。

## 限制與未涵蓋項目

- **Live 類是模擬，不是群眾外包。** CourseFlow 不保存學生訊息（隱私設計），無法取得真實提問，因此以口語、錯字、冗餘背景與中文改寫，題目仍由程式產生。
- **網頁搜尋與記憶類不適用。** Agent 沒有網頁搜尋工具，也不保存跨對話記憶；學生的「記憶」就是資料庫中的課表，已由多輪的狀態比對涵蓋。
- **未做 LLM 評審（§5.4.2）與資料污染檢測（§5.5）。**
  - 本機只有 3B 模型，不適合擔任評審，錯誤原因改用確定性分類與理想模型對照判斷。
  - 測試集是本次新產生的，不在任何訓練資料中；Ollama 也不提供計算困惑度所需的 token 機率。
- **單一模型、單次執行。** temperature 為 0，同一題重跑結果相同；修正測試學生的初始狀態後重跑 Agent 層，各類別數字只有多輪 Base 因題目修正而改變。
- **範圍是單一領域。** 8 個函式、12 個班別，題目由模板與亂數組合產生，語句變化少於真實使用者。分數適合比較本系統不同版本或不同模型，不適合與論文排行榜直接排名。

## 重現

```bash
cd backend
# 1. 產生測試集（固定種子，結果與本目錄相同）
python -m app.cli.bfcl generate --out ../eval/bfcl
# 2. 模型・提示模式（只需要 LLAMA_BASE_URL）
LLAMA_BASE_URL=http://192.168.169.1:11434 python -m app.cli.bfcl run --out ../eval/bfcl --tier prompt
# 3. Agent 端到端與結構化模式：需要一個名稱以 _test 結尾、已用 add-drop 示範種子建立的資料庫
#    seed('add-drop', recommendation_demo=True, university_demo=True, include_demo_terms=True, teacher_demo=True)
DATABASE_URL=.../courses_bfcl_test PUBLIC_DATABASE_URL=.../courses_bfcl_test PUBLIC_INITIAL_TERM_ID= CHAT_STUB=false \
LLAMA_BASE_URL=http://192.168.169.1:11434 python -m app.cli.bfcl run --out ../eval/bfcl --tier agent
# 4. 評分（可重算：評分規則改變時不需重跑模型）
python -m app.cli.bfcl report --out ../eval/bfcl
```

- **Agent 層會改寫示範學生的選課紀錄**，程式拒絕在名稱不以 `_test` 結尾的資料庫執行。
- **執行時間**：提示模式約 4 分鐘；Agent 層約 20 分鐘。
- **可以中斷**：結果逐題寫入，中斷後重跑會略過已完成的題目。

## 檔案

| 路徑 | 內容 |
|---|---|
| `data/<群組>_<類別>.jsonl` | 題目：BFCL 格式的 `question`、`function`、增強方式，以及 Agent 層的 `courseflow`（測試學生、初始課表、每回合的理想模型輸出與預期行為） |
| `possible_answer/<群組>_<類別>.jsonl` | BFCL 格式的可接受答案；多輪為每回合的工具軌跡 |
| `results/prompt/*.jsonl` | 提示模式每題的模型原始輸出、解析結果、判定與延遲 |
| `results/agent/*.jsonl` | Agent 層每題兩次執行（理想模型與真實模型）的每回合觀測：HTTP 狀態、工具、動作、候選班別、結果集合、執行後課表、模型原始輸出；另含結構化模式的 AST 判定 |
| `score/table.csv`、`score/summary.csv` | 表 1 格式的正確率，以及各類別、各評估層的題數與答對數 |
| `score/errors.csv`、`score/agent_breakdown.csv`、`score/agreement.csv`、`score/latency.csv` | 錯誤類型、理想模型對照、AST 與執行結果一致性、延遲 |
| `score/*.svg`、`score/report.md`、`score/scores.json` | 長條圖、自動產生的摘要與機器可讀的分數 |
| `backend/app/cli/bfcl/` | 產生、執行與評分程式；`backend/tests/test_bfcl.py` 驗證 AST 規則、資料一致性與評分 |

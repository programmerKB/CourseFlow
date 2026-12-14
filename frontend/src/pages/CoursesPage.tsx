// 【檔案用途】課程查詢頁：選課階段與時段、篩選條件（學校、系所、主題、教師、星期）、分頁的班別表。
// 【對應老師需求】T-02 網頁加退選（班別旁的加選 / 退選按鈕由 App.tsx 的 sectionAction 提供）。
/** Course search (課程查詢): summary tiles, registration periods, filters and the paged section table. */
import type { Dispatch, SetStateAction } from "react";
import {
  DAYS,
  PHASES,
  dateTime,
  type Application,
  type Department,
  type Page,
  type Registration,
  type School,
  type Timetable,
  type Topic,
} from "../api";
import { Badge, Meetings, State } from "../components/common";
import { EMPTY_FILTERS, applicationsFull, type Filters, type SectionAction } from "../shared";

// 課程查詢頁本體。
export default function CoursesPage({
  catalog,
  student,
  apps,
  table,
  reg,
  filters,
  setFilters,
  schools,
  departments,
  topics,
  loading,
  error,
  refresh,
  onOpenSection,
  sectionAction,
  page,
  setPage,
}: {
  catalog: Page | null;
  student: boolean;
  apps: Application[];
  table: Timetable | null;
  reg: Registration | null;
  filters: Filters;
  setFilters: Dispatch<SetStateAction<Filters>>;
  schools: School[];
  departments: Department[];
  topics: Topic[];
  loading: boolean;
  error: string;
  refresh: () => void;
  onOpenSection: (id: string) => void;
  sectionAction: SectionAction;
  page: number;
  setPage: Dispatch<SetStateAction<number>>;
}) {
  return (
    <>
      <div className="stats">
        {[
          ["本次查詢課程", catalog?.total ?? "—", "班"],
          [
            "初選待分發",
            student
              ? apps.filter((a) => a.status === "PENDING").length
              : "—",
            "班",
          ],
          [
            "正式選課",
            student ? (table?.items.length ?? 0) : "—",
            "班",
          ],
          [
            "本學期總學分",
            student ? (table?.total_credits ?? 0) : "—",
            "學分",
          ],
        ].map(([label, value, unit], i) => (
          <div className="stat" key={String(label)}>
            <div>
              <span>{label}</span>
              <i className={"stat-icon c" + i}>
                {["▦", "◷", "✓", "◇"][i]}
              </i>
            </div>
            <strong>
              {value}
              <small>{unit}</small>
            </strong>
          </div>
        ))}
      </div>
      <div className="phase-banner">
        <div className="banner-icon">▤</div>
        <div>
          <strong>{PHASES[reg?.phase || ""] || "選課時程"}</strong>
          <p>
            {reg?.phase === "INITIAL"
              ? "初選登記為待分發，登記時間不影響分發順序。"
              : reg?.phase === "ADD_DROP"
                ? "加選成功即納入正式課表；退選後立即釋出名額。"
                : "請依公告時程辦理選課，正式課表以有效選課紀錄為準。"}
          </p>
        </div>
        <div className="periods">
          {reg?.periods.map((p) => (
            <p key={p.kind}>
              <b>{p.kind === "INITIAL" ? "初選" : "加退選"}</b>
              {dateTime(p.starts_at)} ～ {dateTime(p.ends_at)}
            </p>
          ))}
        </div>
      </div>
      <section className="panel">
        <div className="panel-title">
          <div>
            <h2>找到適合你的課程</h2>
            <p>模擬選課 · 依學校、系所、主題和上課時段查詢</p>
          </div>
          <span className="muted">
            共 {catalog?.total ?? 0} 個班別
          </span>
        </div>
        <div className="filters">
          <label className="search">
            <span className="sr-only">課程名稱或代碼</span>
            <input
              placeholder="搜尋課程名稱或代碼…"
              value={filters.q}
              onChange={(e) =>
                setFilters({ ...filters, q: e.target.value })
              }
            />
          </label>
          <label>
            <span className="sr-only">開課學校</span>
            <select value={filters.school_code} onChange={(e) =>
              setFilters({ ...filters, school_code: e.target.value, department_id: "" })
            }>
              <option value="">所有學校</option>
              {schools.map((school) => <option key={school.code} value={school.code}>{school.name}</option>)}
            </select>
          </label>
          <label>
            <span className="sr-only">開課系所</span>
            <select
              value={filters.department_id}
              onChange={(e) =>
                setFilters({
                  ...filters,
                  department_id: e.target.value,
                })
              }
            >
              <option value="">所有系所</option>
              {departments.filter((d) => !filters.school_code || d.school_code === filters.school_code).map((d) => (
                <option value={d.id} key={d.id}>
                  {d.name}{!filters.school_code && d.school_name ? ` · ${d.school_name}` : ""}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="sr-only">課程主題</span>
            <select value={filters.topic_code} onChange={(e) => setFilters({ ...filters, topic_code: e.target.value })}>
              <option value="">所有主題</option>
              {topics.map((topic) => <option key={topic.code} value={topic.code}>{topic.label}</option>)}
            </select>
          </label>
          <label>
            <span className="sr-only">教師名稱</span>
            <input
              placeholder="教師名稱"
              value={filters.instructor}
              onChange={(e) =>
                setFilters({ ...filters, instructor: e.target.value })
              }
            />
          </label>
          <label>
            <span className="sr-only">上課星期</span>
            <select
              value={filters.weekday}
              onChange={(e) =>
                setFilters({ ...filters, weekday: e.target.value })
              }
            >
              <option value="">所有星期</option>
              {DAYS.slice(1).map((d, i) => (
                <option value={i + 1} key={d}>
                  星期{d}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="filter-note">
          <span>選課名額以成功提交的交易為準</span>
          <button
            className="text"
            onClick={() => setFilters(EMPTY_FILTERS)}
          >
            清除篩選
          </button>
        </div>
        <State
          loading={loading}
          error={error}
          retry={refresh}
          empty={
            !catalog?.items.length ? "查無符合條件的課程" : undefined
          }
        >
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>課程資訊</th>
                  <th>教師 / 系所</th>
                  <th>上課時段</th>
                  <th>學分</th>
                  <th>剩餘名額</th>
                  <th>選課操作</th>
                </tr>
              </thead>
              <tbody>
                {catalog?.items.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <button
                        className="course-title"
                        onClick={() => onOpenSection(s.id)}
                      >
                        {s.title}
                      </button>
                      <small>
                        {s.code} · 班別 {s.section_no}
                      </small>
                      {!s.is_selectable && <Badge>未開放選課</Badge>}
                    </td>
                    <td>
                      {s.instructor_name}
                      <small>{s.school_name} {s.department_name}</small>
                    </td>
                    <td>
                      <Meetings items={s.meetings} />
                    </td>
                    <td>{s.credits}</td>
                    <td>
                      <div
                        className={
                          "seats " + (s.remaining === 0 ? "full" : "")
                        }
                      >
                        <strong>{s.remaining}</strong> / {s.capacity}
                        <progress
                          value={s.enrolled_count}
                          max={Math.max(1, s.capacity)}
                          aria-label="已選人數比例"
                        />
                      </div>
                      {reg?.phase === "INITIAL" && s.application_limit != null && (
                        <small className={applicationsFull(s) ? "initial-limit full" : "initial-limit"}>
                          初選登記 {s.application_count ?? 0} / {s.application_limit}
                        </small>
                      )}
                    </td>
                    <td>{sectionAction(s)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </State>
        <div className="pagination">
          <span>
            名額查詢時間：{dateTime(catalog?.as_of)}（臺北）
          </span>
          <div>
            <button
              className="small"
              disabled={page === 1 || loading}
              onClick={() => setPage((p) => p - 1)}
            >
              上一頁
            </button>
            <span>
              {page} /{" "}
              {Math.max(1, Math.ceil((catalog?.total || 0) / 20))}
            </span>
            <button
              className="small"
              disabled={page * 20 >= (catalog?.total || 0) || loading}
              onClick={() => setPage((p) => p + 1)}
            >
              下一頁
            </button>
          </div>
        </div>
      </section>
    </>
  );
}

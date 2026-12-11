// 【檔案用途】教務管理的「學生選課」面板：搜尋本學期的學生，查看每人的正式選課與待分發課程（唯讀），
//   不需登入學生帳號。
// 【呼叫者】pages/admin/AdminPage.tsx
import { useState, type FormEvent } from "react";
import type { Section, Term, Timetable } from "../../api";
import { Badge, Meetings, Modal, State } from "../../components/common";
import { useAdminQuery } from "./useAdminQuery";

// GET /admin/terms/{id}/students 的一位學生。
type StudentSummary = {
  id: string;
  student_no: string;
  name: string;
  login: string;
  department_name: string;
  school_name: string;
  credit_limit: number | string;
  enrolled_count: number;
  total_credits: number | string;
  pending_count: number;
};

type StudentPage = { items: StudentSummary[]; total: number; page: number; page_size: number };

// GET /admin/terms/{id}/students/{student}/timetable：學生資料加上與「我的課表」相同的內容。
type StudentTimetable = Timetable & {
  student: Pick<StudentSummary, "id" | "student_no" | "name" | "login">;
};

const PAGE_SIZE = 50;

export default function AdminStudents({ term, revision }: { term: Term; revision: number }) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<StudentSummary | null>(null);
  const params = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
  if (query) params.set("q", query);
  const students = useAdminQuery<StudentPage>(`/admin/terms/${term.id}/students?${params}`, revision);
  const total = students.data?.total ?? 0;

  function search(event: FormEvent) {
    event.preventDefault();
    setQuery(input.trim());
    setPage(1);
  }

  return (
    <section className="panel" aria-label="學生選課">
      <div className="panel-title">
        <div>
          <h2>學生選課</h2>
          <p>查看每位學生本學期的正式選課與待分發課程，不需登入學生帳號（唯讀）。</p>
        </div>
        <span className="muted">共 {total} 位學生</span>
      </div>
      <form className="filters" onSubmit={search} role="search">
        <label className="search">
          <span className="sr-only">學號、姓名或帳號</span>
          <input
            placeholder="搜尋學號、姓名或帳號…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
        </label>
        <div>
          <button className="small">搜尋</button>
        </div>
      </form>
      <State loading={students.loading} error={students.error} retry={students.refresh}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>學號 / 姓名</th>
                <th>學校 / 系所</th>
                <th>正式選課</th>
                <th>待分發</th>
                <th>課表</th>
              </tr>
            </thead>
            <tbody>
              {students.data?.items.map((s) => (
                <tr key={s.id}>
                  <td>
                    {s.student_no} {s.name}
                    <small>帳號 {s.login}</small>
                  </td>
                  <td>
                    {s.school_name}
                    <small>{s.department_name}</small>
                  </td>
                  <td>
                    {s.enrolled_count} 門 · {s.total_credits} / {s.credit_limit} 學分
                  </td>
                  <td>{s.pending_count ? `${s.pending_count} 門` : "—"}</td>
                  <td>
                    <button className="small" onClick={() => setSelected(s)}>
                      查看課表
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!students.data?.items.length && (
          <div className="state">{query ? "找不到符合的學生" : "本學期尚無學生"}</div>
        )}
        <div className="pagination">
          <span>共 {total} 位學生</span>
          <div>
            <button className="small" disabled={page === 1} onClick={() => setPage((p) => p - 1)}>
              上一頁
            </button>
            {page}
            <button
              className="small"
              disabled={page * PAGE_SIZE >= total}
              onClick={() => setPage((p) => p + 1)}
            >
              下一頁
            </button>
          </div>
        </div>
      </State>
      {selected && (
        <StudentCourses
          term={term}
          student={selected}
          revision={revision}
          onClose={() => setSelected(null)}
        />
      )}
    </section>
  );
}

// 一位學生的課表對話框：正式選課與待分發分開列出。
function StudentCourses({
  term,
  student,
  revision,
  onClose,
}: {
  term: Term;
  student: StudentSummary;
  revision: number;
  onClose: () => void;
}) {
  const table = useAdminQuery<StudentTimetable>(
    `/admin/terms/${term.id}/students/${student.id}/timetable`,
    revision,
  );
  return (
    <Modal title={`${student.student_no} ${student.name} 的課表`} onClose={onClose}>
      <div className="detail">
        <p>
          {term.code} · 帳號 {student.login} · {student.school_name} {student.department_name}
        </p>
        <State loading={table.loading} error={table.error} retry={table.refresh}>
          {table.data && (
            <>
              <p>
                正式選課 <strong>{table.data.total_credits}</strong> / {table.data.credit_limit} 學分
                {table.data.pending_items.length > 0 && `，另有 ${table.data.pending_items.length} 門待分發`}
              </p>
              <CourseTable title="正式選課" status="ENROLLED" items={table.data.items} empty="尚無正式選課" />
              {table.data.pending_items.length > 0 && (
                <CourseTable title="初選待分發" status="PENDING" items={table.data.pending_items} />
              )}
            </>
          )}
        </State>
      </div>
      <div className="modal-actions">
        <button onClick={onClose}>關閉</button>
      </div>
    </Modal>
  );
}

function CourseTable({
  title,
  status,
  items,
  empty,
}: {
  title: string;
  status: "ENROLLED" | "PENDING";
  items: Section[];
  empty?: string;
}) {
  return (
    <>
      <h3>
        {title} <Badge status={status}>{items.length} 門</Badge>
      </h3>
      {items.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>課程 / 班別</th>
                <th>教師 / 時段</th>
                <th>學分</th>
              </tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.id}>
                  <td>
                    {s.code} {s.title}
                    <small>
                      {s.section_no} 班 · {s.school_name} {s.department_name}
                    </small>
                  </td>
                  <td>
                    {s.instructor_name}
                    <Meetings items={s.meetings} />
                  </td>
                  <td>{s.credits}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>{empty}</p>
      )}
    </>
  );
}

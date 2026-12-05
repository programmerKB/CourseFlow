// 【檔案用途】我的選課頁：初選登記（待分發）與分發結果（錄取 / 未錄取與原因）。
/** My applications (我的選課): initial applications and their allocation results. */
import type { ReactNode } from "react";
import { dateTime, type Application, type Timetable } from "../api";
import { Badge, State } from "../components/common";
import type { SectionAction } from "../shared";

// 列出初選登記，待分發的可以取消。
export default function ApplicationsPage({
  refresh,
  privateGate,
  personalLoading,
  personalError,
  apps,
  onOpenSection,
  table,
  sectionAction,
}: {
  refresh: () => void;
  privateGate: ReactNode;
  personalLoading: boolean;
  personalError: string;
  apps: Application[];
  onOpenSection: (id: string) => void;
  table: Timetable | null;
  sectionAction: SectionAction;
}) {
  return (
    <section className="panel">
      <div className="panel-title">
        <div>
          <h2>初選登記與歷史結果</h2>
        </div>
        <button className="small" onClick={refresh}>
          重新整理
        </button>
      </div>
      {privateGate || (
        <State
          loading={personalLoading}
          error={personalError}
          retry={refresh}
          empty={!apps.length ? "尚無初選登記或分發結果" : undefined}
        >
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>課程</th>
                  <th>初選狀態</th>
                  <th>原因 / 決定時間</th>
                  <th>目前正式選課</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {apps.map((a) => (
                  <tr key={a.application_id}>
                    <td>
                      <button
                        className="course-title"
                        onClick={() => onOpenSection(a.id)}
                      >
                        {a.title}
                      </button>
                      <small>
                        {a.code} · {a.section_no}
                      </small>
                    </td>
                    <td>
                      <Badge status={a.status} />
                      <small>登記 {dateTime(a.submitted_at)}</small>
                    </td>
                    <td>
                      {a.reason || "—"}
                      <small>{dateTime(a.decided_at)}</small>
                    </td>
                    <td>
                      {table?.items.some((s) => s.id === a.id) ? (
                        <Badge status="ENROLLED" />
                      ) : (
                        <span className="muted">尚未正式選課</span>
                      )}
                    </td>
                    <td>
                      {a.status === "PENDING" ? (
                        sectionAction(a, "PENDING")
                      ) : (
                        <button
                          className="small"
                          onClick={() => onOpenSection(a.id)}
                        >
                          查看班別
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </State>
      )}
    </section>
  );
}

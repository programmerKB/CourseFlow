// 【檔案用途】我的課表頁：週課表（已選上與待分發）、總學分與上限、寄送課表按鈕、退選按鈕。
/** My timetable (我的課表): weekly grid of enrolled and pending sections, credits and the email button. */
import type { ReactNode } from "react";
import { DAYS, short, type Section, type Timetable } from "../api";
import { State } from "../components/common";
import type { SectionAction } from "../shared";

// 把班別依星期與時段排進週課表格。
export default function TimetablePage({
  privateGate,
  personalLoading,
  personalError,
  refresh,
  table,
  busy,
  emailTimetable,
  schedule,
  onOpenSection,
  sectionAction,
}: {
  privateGate: ReactNode;
  personalLoading: boolean;
  personalError: string;
  refresh: () => void;
  table: Timetable | null;
  busy: boolean;
  emailTimetable: () => Promise<void>;
  schedule: { section: Section; status: "ENROLLED" | "PENDING" }[];
  onOpenSection: (id: string) => void;
  sectionAction: SectionAction;
}) {
  return (
    privateGate || (
      <State
        loading={personalLoading}
        error={personalError}
        retry={refresh}
      >
        <div className="credit-summary">
          <span>本學期正式選課</span>
          <strong>
            {table?.total_credits ?? 0}
            <small> / {table?.credit_limit ?? 0} 學分上限</small>
          </strong>
          <div className="action timetable-actions">
            <button className="small" onClick={refresh}>
              更新課表
            </button>
            <button
              className="primary small"
              disabled={busy || !table}
              onClick={emailTimetable}
            >
              寄送課表
            </button>
          </div>
        </div>
        <section className="panel">
          <div className="panel-title">
            <div>
              <h2>每週課表</h2>
              <p>上課時間以臺北時間顯示</p>
            </div>
          </div>
          <div className="week-wrap">
            <div className="week">
              {DAYS.slice(1).map((day, i) => {
                const meetings = schedule
                  .flatMap(({ section, status }) =>
                    section.meetings
                      .filter((meeting) => meeting.weekday === i + 1)
                      .map((meeting, index) => ({ section, status, meeting, index })),
                  )
                  .sort((a, b) => a.meeting.start_time.localeCompare(b.meeting.start_time));
                return (
                  <section key={day}>
                    <h3>星期{day}</h3>
                    {meetings.map(({ section, status, meeting, index }) => (
                      <button
                        className={status === "PENDING" ? "class-block pending" : "class-block"}
                        key={meeting.id ?? section.id + index}
                        onClick={() => onOpenSection(section.id)}
                      >
                        <span>
                          {short(meeting.start_time)}–{short(meeting.end_time)}
                        </span>
                        <strong>{section.title}</strong>
                        <small>{[meeting.room, status === "PENDING" ? "待分發" : ""].filter(Boolean).join(" · ")}</small>
                      </button>
                    ))}
                    {!meetings.length && <p className="no-class">尚無課程</p>}
                  </section>
                );
              })}
            </div>
          </div>
          <div className="enrolled-list">
            {schedule.map(({ section, status }) => (
              <div key={section.id}>
                <button
                  className="course-title"
                  onClick={() => onOpenSection(section.id)}
                >
                  {section.code} {section.title}
                </button>
                <span>{section.section_no} 班 · {section.credits} 學分</span>
                {sectionAction(section, status)}
              </div>
            ))}
          </div>
        </section>
      </State>
    )
  );
}

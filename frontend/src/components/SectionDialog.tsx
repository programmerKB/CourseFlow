/** Section detail dialog: meetings, seats, syllabus, prerequisites and the eligibility check. */
import type { Dispatch, SetStateAction } from "react";
import { dateTime, type Eligibility, type Section } from "../api";
import type { SectionAction } from "../shared";
import { Badge, Meetings, Modal, State } from "./common";

export default function SectionDialog({
  detail,
  setSelectedId,
  detailError,
  refresh,
  student,
  busy,
  checking,
  checkEligibility,
  check,
  sectionAction,
}: {
  detail: Section | null;
  setSelectedId: Dispatch<SetStateAction<string | null>>;
  detailError: string;
  refresh: () => void;
  student: boolean;
  busy: boolean;
  checking: boolean;
  checkEligibility: (sectionId: string) => Promise<void>;
  check: Eligibility | null;
  sectionAction: SectionAction;
}) {
  return (
    <Modal
      title={detail ? `${detail.title} · ${detail.section_no}` : "班別詳情"}
      onClose={() => setSelectedId(null)}
    >
      <State
        loading={!detail && !detailError}
        error={detailError}
        retry={refresh}
      >
        {detail && (
          <>
            <div className="detail">
              <p className="eyebrow">
                {detail.code} / {detail.school_name} {detail.department_name}
              </p>
              <div className="detail-chips">
                <Badge>模擬選課</Badge>
                <Badge>{detail.instructor_name}</Badge>
                <Badge>{detail.credits} 學分</Badge>
                <Badge>
                  {detail.is_selectable ? "開放選課" : "未開放選課"}
                </Badge>
              </div>
              <div className="detail-grid">
                <section>
                  <h3>上課時間與教室</h3>
                  <Meetings items={detail.meetings} />
                </section>
                <section>
                  <h3>班別名額</h3>
                  <strong className="seat-big">
                    {detail.remaining}
                    <small> / {detail.capacity} 名</small>
                  </strong>
                  <p>已選 {detail.enrolled_count} 人</p>
                </section>
              </div>
              <h3>課程大綱</h3>
              <p>{detail.description}</p>
              {detail.source_url && <p><a href={detail.source_url} target="_blank" rel="noreferrer">校方課程來源</a></p>}
              {detail.topics?.length > 0 && <p>主題 {detail.topics.map((topic) => topic.label).join("、")}</p>}
              <h3>先修條件</h3>
              <p>
                {detail.prerequisites.length
                  ? detail.prerequisites
                      .map((p) => `${p.code} ${p.title}`)
                      .join("、")
                  : "無指定先修科目"}
              </p>
              {student && (
                <button
                  disabled={busy || checking}
                  onClick={() => checkEligibility(detail.id)}
                >
                  {checking ? "檢查中…" : "檢查目前選課條件"}
                </button>
              )}
              {check && (
                <p role="status" className="notice">
                  {check.message}
                  <small>查詢時間 {dateTime(check.as_of)}</small>
                </p>
              )}
            </div>
            <div className="modal-actions">
              <small>查詢時間：{dateTime(detail.as_of)}</small>
              {sectionAction(detail)}
            </div>
          </>
        )}
      </State>
    </Modal>
  );
}

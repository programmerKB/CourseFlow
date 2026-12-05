// 【檔案用途】新增 / 編輯班別的對話框；課程目錄公開後只能修改名額。
/** Dialog for creating or editing a section; once the catalog is published only the capacity can change. */
import { useState, type FormEvent } from "react";
import { DAYS, short, type Meeting, type Section, type Term } from "../../api";
import { Modal } from "../../components/common";
import { message, type CatalogOptions, type Mutation } from "../../shared";

// 班別表單：課程、教師、班別序號、名額、上課時段、先修。
export default function SectionEditor({
  section,
  term,
  options,
  busy,
  mutate,
  onClose,
  onSaved,
  onError,
}: {
  section: Section | null;
  term: Term;
  options: CatalogOptions;
  busy: boolean;
  mutate: Mutation;
  onClose: () => void;
  onSaved: () => void;
  onError: (s: string) => void;
}) {
  const [form, setForm] = useState({
    course_id: section?.course_id || options.courses[0]?.id || "",
    section_no: section?.section_no || "A",
    instructor_id: section?.instructor_id || options.instructors[0]?.id || "",
    credits: String(section?.credits || 3),
    capacity: section?.capacity ?? 30,
    is_selectable: section?.is_selectable ?? true,
    prerequisite_course_ids: section?.prerequisites.map((p) => p.id) || [],
  });
  const [meetings, setMeetings] = useState<Meeting[]>(
    section?.meetings.map(({ weekday, start_time, end_time, room }) => ({
      weekday,
      start_time: short(start_time),
      end_time: short(end_time),
      room,
    })) || [{ weekday: 1, start_time: "09:00", end_time: "12:00", room: "" }],
  );
  const frozen = !!term.catalog_published_at;
  // 儲存班別（新增 POST / 修改 PATCH）。
  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      const payload = frozen
        ? { capacity: form.capacity }
        : { ...form, meetings };
      await mutate(
        `/admin/terms/${term.id}/sections${section ? "/" + section.id : ""}`,
        section ? "PATCH" : "POST",
        payload,
      );
      onSaved();
    } catch (e) {
      onError(message(e));
    }
  }
  // 修改某一個上課時段的欄位。
  function change(i: number, key: keyof Meeting, value: string | number) {
    setMeetings((m) => m.map((v, j) => (i === j ? { ...v, [key]: value } : v)));
  }
  return (
    <Modal
      title={
        frozen ? "調整班別容量" : section ? "編輯開課班別" : "新增開課班別"
      }
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <form className="form-body" onSubmit={save}>
        {frozen && (
          <p>
            {section?.code} {section?.title} · 已選 {section?.enrolled_count} 人
          </p>
        )}
        <div className="form-grid">
          <label>
            班別容量
            <input
              type="number"
              min={section?.enrolled_count || 0}
              max={10000}
              required
              value={form.capacity}
              onChange={(e) =>
                setForm({ ...form, capacity: Number(e.target.value) })
              }
            />
          </label>
        </div>
        {!frozen && (
          <>
            <div className="form-grid">
              <label>
                課程
                <select
                  required
                  value={form.course_id}
                  onChange={(e) =>
                    setForm({ ...form, course_id: e.target.value })
                  }
                >
                  {options.courses.map((c) => (
                    <option value={c.id} key={c.id}>
                      {c.code} {c.title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                班別序號
                <input
                  required
                  value={form.section_no}
                  onChange={(e) =>
                    setForm({ ...form, section_no: e.target.value })
                  }
                />
              </label>
              <label>
                授課教師
                <select
                  required
                  value={form.instructor_id}
                  onChange={(e) =>
                    setForm({ ...form, instructor_id: e.target.value })
                  }
                >
                  {options.instructors.map((i, index) => (
                    <option value={i.id} key={i.id}>
                      {i.name} · {options.departments.find((d) => d.id === i.department_id)?.name} · {index + 1}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                學分
                <input
                  type="number"
                  min="0.1"
                  max="99.9"
                  step="0.1"
                  required
                  value={form.credits}
                  onChange={(e) =>
                    setForm({ ...form, credits: e.target.value })
                  }
                />
              </label>
            </div>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={form.is_selectable}
                onChange={(e) =>
                  setForm({ ...form, is_selectable: e.target.checked })
                }
              />
              開放選課
            </label>
            <fieldset>
              <legend>先修科目（可複選）</legend>
              <div className="prereq-options">
                {options.courses
                  .filter((c) => c.id !== form.course_id)
                  .map((c) => (
                    <label className="checkbox" key={c.id}>
                      <input
                        type="checkbox"
                        checked={form.prerequisite_course_ids.includes(c.id)}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            prerequisite_course_ids: e.target.checked
                              ? [...form.prerequisite_course_ids, c.id]
                              : form.prerequisite_course_ids.filter(
                                  (id) => id !== c.id,
                                ),
                          })
                        }
                      />
                      {c.code} {c.title}
                    </label>
                  ))}
              </div>
            </fieldset>
            <h3>每週上課時段</h3>
            {meetings.map((m, i) => (
              <div className="meeting-form" key={i}>
                <label>
                  星期
                  <select
                    value={m.weekday}
                    onChange={(e) =>
                      change(i, "weekday", Number(e.target.value))
                    }
                  >
                    {DAYS.slice(1).map((d, j) => (
                      <option value={j + 1} key={d}>
                        週{d}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  開始
                  <input
                    type="time"
                    required
                    value={m.start_time}
                    onChange={(e) => change(i, "start_time", e.target.value)}
                  />
                </label>
                <label>
                  結束
                  <input
                    type="time"
                    required
                    value={m.end_time}
                    onChange={(e) => change(i, "end_time", e.target.value)}
                  />
                </label>
                <label>
                  教室
                  <input
                    value={m.room}
                    onChange={(e) => change(i, "room", e.target.value)}
                  />
                </label>
                <button
                  type="button"
                  className="danger small"
                  disabled={meetings.length === 1}
                  onClick={() =>
                    setMeetings((ms) => ms.filter((_, j) => j !== i))
                  }
                >
                  移除
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={() =>
                setMeetings((m) => [
                  ...m,
                  {
                    weekday: 1,
                    start_time: "13:00",
                    end_time: "14:00",
                    room: "",
                  },
                ])
              }
            >
              新增時段
            </button>
          </>
        )}
        <div className="modal-actions">
          <button type="button" disabled={busy} onClick={onClose}>
            取消
          </button>
          <button className="primary" disabled={busy}>
            {busy ? "儲存中…" : "儲存班別"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

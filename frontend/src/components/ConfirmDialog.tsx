// 【檔案用途】送出前的確認對話框：初選登記、取消登記、加選、退選前再確認一次。
/** Confirmation dialog before an initial application, cancellation, add or drop is submitted. */
import type { Dispatch, SetStateAction } from "react";
import type { Confirmation } from "../shared";
import { Meetings, Modal } from "./common";

// 顯示班別、學分與動作說明，按「確定」才送出。
export default function ConfirmDialog({
  confirmation,
  busy,
  setConfirmation,
  commit,
}: {
  confirmation: Confirmation;
  busy: boolean;
  setConfirmation: Dispatch<SetStateAction<Confirmation | null>>;
  commit: () => Promise<void>;
}) {
  return (
    <Modal
      title={
        {
          apply: "確認登記初選",
          cancel: "確認取消初選登記",
          add: "確認加選課程",
          drop: "確認退選課程",
        }[confirmation.action]
      }
      onClose={() => {
        if (!busy) setConfirmation(null);
      }}
    >
      <div className="detail">
        <h3>
          {confirmation.section.code} {confirmation.section.title}
        </h3>
        <p>
          {confirmation.section.credits} 學分 ·{" "}
          {confirmation.section.instructor_name}
        </p>
        <Meetings items={confirmation.section.meetings} />
        <p>
          {confirmation.action === "apply"
            ? "登記後會在課表顯示「待分發」。"
            : confirmation.action === "drop"
              ? "成功退選後即釋出名額。再次加選須依當時資格與剩餘名額重新審核。"
              : confirmation.action === "add"
                ? "提交時重新檢查先修條件、衝堂、學分上限與名額。"
                : "取消後可在初選期限內重新登記其他班別。"}
        </p>
      </div>
      <div className="modal-actions">
        <button onClick={() => setConfirmation(null)} disabled={busy}>
          返回
        </button>
        <button
          className={confirmation.action === "drop" ? "danger" : "primary"}
          disabled={busy}
          onClick={commit}
        >
          {busy ? "處理中…" : "確認提交"}
        </button>
      </div>
    </Modal>
  );
}

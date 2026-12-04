/** Small UI pieces shared by every page: status badge, loading / error / empty state, modal dialog and meeting times. */
import { useEffect, useRef, type ReactNode } from "react";
import { DAYS, STATUS, short, type Meeting } from "../api";

export function Badge({
  status,
  children,
}: {
  status?: string;
  children?: ReactNode;
}) {
  return (
    <span className={"badge " + (status || "")}>
      {children || STATUS[status || ""] || status}
    </span>
  );
}

export function State({
  loading,
  error,
  retry,
  empty,
  children,
}: {
  loading?: boolean;
  error?: string;
  retry?: () => void;
  empty?: string;
  children: ReactNode;
}) {
  return loading ? (
    <div className="state" role="status">
      <span className="spinner" />
      載入資料中…
    </div>
  ) : error ? (
    <div className="state error" role="alert">
      <strong>無法載入資料</strong>
      <p>{error}</p>
      <button onClick={retry}>重試</button>
    </div>
  ) : empty ? (
    <div className="state">
      <span className="empty-mark">▦</span>
      <h3>{empty}</h3>
      <p>可調整查詢條件或前往課程查詢。</p>
    </div>
  ) : (
    <>{children}</>
  );
}

export function Modal({
  title,
  children,
  onClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const callback = useRef(onClose);
  callback.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    ref.current?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") callback.current();
      if (e.key === "Tab") {
        const nodes = Array.from(
          ref.current?.querySelectorAll<HTMLElement>(
            "button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),a[href]",
          ) || [],
        );
        const first = nodes[0],
          last = nodes[nodes.length - 1];
        if (
          e.shiftKey &&
          (document.activeElement === first ||
            document.activeElement === ref.current)
        ) {
          e.preventDefault();
          last?.focus();
        } else if (
          !e.shiftKey &&
          (document.activeElement === last ||
            document.activeElement === ref.current)
        ) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("keydown", key);
      document.body.style.overflow = overflow;
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={ref}
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
      >
        <header>
          <h2>{title}</h2>
          <button className="icon" onClick={onClose} aria-label="關閉對話框">
            ×
          </button>
        </header>
        {children}
      </div>
    </div>
  );
}

export function Meetings({ items }: { items: Meeting[] }) {
  return (
    <div className="meetings">
      {items.map((m, i) => (
        <div key={m.id || i}>
          <span>
            週{DAYS[m.weekday]} {short(m.start_time)}–{short(m.end_time)}
          </span>
          <small>{m.room || "教室待公告"}</small>
        </div>
      ))}
    </div>
  );
}

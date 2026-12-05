// 【檔案用途】左側導覽列：網站名稱、各頁面連結（含待分發登記數量）。
/** Left navigation: brand, page links (with the pending-application count) and the footer note. */
import type { Application } from "../api";
import type { NavItem, View } from "../shared";

// 依角色顯示可用的頁面連結。
export default function Sidebar({
  navItems,
  view,
  navigate,
  apps,
}: {
  navItems: NavItem[];
  view: View;
  navigate: (next: View) => void;
  apps: Application[];
}) {
  return (
    <aside className="sidebar">
      <a
        className="brand"
        href="/courses"
        onClick={(e) => {
          e.preventDefault();
          navigate("courses");
        }}
      >
        <span className="brand-logo">
          C<span>f</span>
        </span>
        <div>
          <strong>CourseFlow</strong>
          <small>大學選課系統</small>
        </div>
      </a>
      <p className="nav-caption">學期規劃 · 自主學習</p>
      <nav aria-label="主要導覽">
        {navItems.map((n) => (
          <button
            key={n.id}
            className={view === n.id ? "active" : ""}
            aria-current={view === n.id ? "page" : undefined}
            onClick={() => navigate(n.id)}
          >
            <span aria-hidden="true">{n.icon}</span>
            {n.label}
            {n.id === "applications" &&
              apps.filter((a) => a.status === "PENDING").length > 0 && (
                <b aria-hidden="true">
                  {apps.filter((a) => a.status === "PENDING").length}
                </b>
              )}
          </button>
        ))}
      </nav>
      <div className="sidebar-note">
        <span>每一堂課，都是新的可能</span>
        <p>
          確認時段與先修條件，
          <br />
          安排屬於你的學期。
        </p>
        <small>
          國立臺灣科技大學
          <br />
          資料庫設計期末專題 · 虛構資料
        </small>
      </div>
    </aside>
  );
}

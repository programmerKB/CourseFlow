/** Top bar: breadcrumb, term selector and the signed-in user (login / logout). */
import type { Dispatch, SetStateAction } from "react";
import type { Term, User } from "../api";
import { Badge } from "./common";

export default function Topbar({
  viewLabel,
  terms,
  termId,
  setTermId,
  setSelectedId,
  term,
  boot,
  user,
  admin,
  instructor,
  logout,
  busy,
  setLoginOpen,
}: {
  viewLabel?: string;
  terms: Term[];
  termId: string;
  setTermId: Dispatch<SetStateAction<string>>;
  setSelectedId: Dispatch<SetStateAction<string | null>>;
  term?: Term;
  boot: boolean;
  user: User | null;
  admin: boolean;
  instructor: boolean;
  logout: () => Promise<void>;
  busy: boolean;
  setLoginOpen: Dispatch<SetStateAction<boolean>>;
}) {
  return (
    <header className="topbar">
      <div className="breadcrumb">
        學習工作台 <span>/</span>{" "}
        <strong>{viewLabel}</strong>
      </div>
      <div className="top-actions">
        {terms.length > 1 ? (
          <label>
            <select
              aria-label="選擇學期"
              value={termId}
              onChange={(e) => {
                setTermId(e.target.value);
                setSelectedId(null);
              }}
            >
              {terms.map((t) => (
                <option value={t.id} key={t.id}>
                  {t.code}
                  {!t.catalog_published_at ? "（草稿）" : ""}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <Badge>
            {term?.code || (boot ? "載入學期中…" : "尚無學期")}
            {term && !term.catalog_published_at && "（草稿）"}
          </Badge>
        )}
        {user ? (
          <>
            <span className="avatar">{user.display_name.slice(0, 1)}</span>
            <span className="user-name">
              {user.display_name}
              <small>{admin ? "教務管理員" : instructor ? "授課教師" : user.login}</small>
            </span>
            <button className="small" onClick={logout} disabled={busy}>
              登出
            </button>
          </>
        ) : (
          <button
            className="primary small"
            onClick={() => setLoginOpen(true)}
          >
            登入帳號
          </button>
        )}
      </div>
    </header>
  );
}

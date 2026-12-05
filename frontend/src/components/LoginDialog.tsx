// 【檔案用途】登入對話框（列出示範帳號）。
/** Login dialog (demo accounts are listed in the dialog). */
import type { Dispatch, FormEvent, SetStateAction } from "react";
import { Modal } from "./common";

// 帳號密碼表單，錯誤時顯示訊息。
export default function LoginDialog({
  setLoginOpen,
  auth,
  login,
  setLogin,
  password,
  setPassword,
  loginError,
  busy,
}: {
  setLoginOpen: Dispatch<SetStateAction<boolean>>;
  auth: (e: FormEvent) => Promise<void>;
  login: string;
  setLogin: Dispatch<SetStateAction<string>>;
  password: string;
  setPassword: Dispatch<SetStateAction<string>>;
  loginError: string;
  busy: boolean;
}) {
  return (
    <Modal title="登入選課系統" onClose={() => setLoginOpen(false)}>
      <form className="form-body" onSubmit={auth}>
        <p>
          示範帳號：student01～student20 / teacher01～teacher04 / admin
          <br />
          共用密碼：Demo123!
        </p>
        <label>
          帳號
          <input
            required
            autoComplete="username"
            value={login}
            onChange={(e) => setLogin(e.target.value)}
          />
        </label>
        <label>
          密碼
          <input
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {loginError && (
          <p className="error" role="alert">
            {loginError}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {busy ? "登入中…" : "登入帳號"}
        </button>
      </form>
    </Modal>
  );
}

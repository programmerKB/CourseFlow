// 【檔案用途】教務管理各面板共用的讀取 hook：各自載入、各自重試，忽略已過期的請求結果。
import { useEffect, useState } from "react";
import { api } from "../../api";
import { message } from "../../shared";

type QueryResult<T> = { path: string } & ({ data: T; error?: never } | { data?: never; error: string });

// Each panel can retry independently. Ignore results from an earlier selection or request.
// reload：外部資料變更時（例如選課或分發後）遞增，面板會重新載入。
export function useAdminQuery<T>(path: string, reload = 0) {
  const [result, setResult] = useState<QueryResult<T>>();
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api<T>(path, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setResult({ path, data });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setResult({ path, error: message(error) });
      });
    return () => controller.abort();
  }, [path, revision, reload]);

  const current = result?.path === path ? result : undefined;
  return {
    data: current?.data,
    error: current?.error,
    loading: !current,
    refresh() {
      setResult(undefined);
      setRevision((value) => value + 1);
    },
  };
}

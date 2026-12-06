// 【檔案用途】管理頁的「LLM 推論效能」：每個 Agent 的耗時、tokens/s、RAM / VRAM、長條圖、最近推論與 CSV 下載。
import { useEffect, useState } from "react";
import { api, dateTime } from "../../api";

// 一個 Agent 的統計摘要。
type Summary = {
  group: string;
  label: string;
  calls: number;
  ok: number;
  failed: number;
  cold_starts: number;
  mean_client_ms: number | null;
  p50_client_ms: number | null;
  p95_client_ms: number | null;
  mean_load_ms: number | null;
  mean_prompt_eval_ms: number | null;
  mean_eval_ms: number | null;
  mean_prompt_tokens: number | null;
  cache_hit_pct: number | null;
  mean_output_tokens: number | null;
  mean_prompt_tps: number | null;
  mean_output_tps: number | null;
};

// 一次推論紀錄。
type Call = {
  occurred_at: string;
  purpose: string;
  status: string;
  client_ms: number | null;
  load_ms: number | null;
  prompt_tokens: number | null;
  cached_prompt_tokens: number | null;
  output_tokens: number | null;
  output_tps: number | null;
  vram_bytes: number | null;
  ram_bytes: number | null;
};

// 記憶體取樣統計（MB）。
type MemoryStats = { samples: number; min_mb: number; mean_mb: number; peak_mb: number };

// GET /admin/llm-metrics 的回應。
type Metrics = {
  enabled: boolean;
  days: number;
  model: string;
  cold_load_ms: number;
  summary: Summary[];
  memory: {
    model?: MemoryStats;
    vram?: MemoryStats;
    ram?: MemoryStats;
    api_rss?: MemoryStats;
    capacity?: { vram_mb: number | null; ram_mb: number | null; api_host_mb: number | null };
  };
  recent: Call[];
};

// Agent 用途代碼 → 中文。
const PURPOSE: Record<string, string> = {
  english_intent: "英文加退選",
  chinese_intent: "中文加退選",
  course_plan: "查詢計畫",
};
// 三張長條圖與說明。
const CHARTS = [
  ["latency", "平均耗時拆解長條圖：模型載入、提示處理、生成輸出與其他"],
  ["speed", "推論速度長條圖：生成速度，以及提示處理速度或提示詞快取命中率"],
  ["memory", "記憶體長條圖：GPU VRAM、系統 RAM 與 API 程序的峰值用量對照最大容量"],
] as const;

// 數字格式（沒有值顯示 —）。
const num = (value: number | null | undefined, digits = 0) =>
  value == null ? "—" : value.toLocaleString("zh-TW", { maximumFractionDigits: digits, minimumFractionDigits: digits });
// MB 數字格式。
const mb = (bytes: number | null) => (bytes == null ? "—" : num(bytes / 1048576));
// 用量占容量的百分比。
const share = (value: number, limit: number) => {
  const pct = (100 * value) / limit;
  return pct > 0 && pct < 1 ? "<1%" : `${Math.round(pct)}%`;
};

// 取樣說明文字。
function sampleText(stats: MemoryStats) {
  return stats.min_mb === stats.peak_mb
    ? `${stats.samples} 次取樣皆相同`
    : `${stats.samples} 次取樣：最小 ${num(stats.min_mb)} · 平均 ${num(stats.mean_mb)} MB`;
}

// 記憶體卡片：峰值、平均與容量。
function MemoryTile({
  title,
  stats,
  capacity,
  missing,
  extra,
}: {
  title: string;
  stats?: MemoryStats;
  capacity?: number | null;
  missing: string;
  extra?: string;
}) {
  return (
    <div>
      <dt>{title}</dt>
      <dd>
        {stats ? num(stats.peak_mb) : "—"}
        {capacity ? ` / ${num(capacity)}` : ""} MB
        <small>
          {stats && capacity ? `占最大容量 ${share(stats.peak_mb, capacity)}` : capacity ? "尚無取樣" : missing}
        </small>
        {stats && <small>{sampleText(stats)}</small>}
        {extra && <small>{extra}</small>}
      </dd>
    </div>
  );
}

// 效能統計區塊本體（可切換統計天數）。
export default function LlmMetrics({ revision }: { revision: number }) {
  const [days, setDays] = useState(7),
    [data, setData] = useState<Metrics | null>(null),
    [error, setError] = useState(""),
    [stamp, setStamp] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    api<Metrics>(`/admin/llm-metrics?days=${days}`)
      .then((d) => active && setData(d))
      .catch((e) => active && setError(e instanceof Error ? e.message : "無法讀取效能統計。"));
    return () => {
      active = false;
    };
  }, [days, revision, stamp]);
  const memory = data?.memory || {};
  const capacity = memory.capacity;
  // Agents reuse the cached system prompt; prompt speed is shown only when every group has it.
  const promptSpeed = !!data?.summary.length && data.summary.every((row) => row.mean_prompt_tps != null);
  return (
    <section className="panel" aria-labelledby="llm-metrics-title">
      <div className="panel-title">
        <div>
          <h2 id="llm-metrics-title">LLM 推論效能</h2>
          <p>
            選課助理 Agent 呼叫本機 {data?.model || "Llama"} 的耗時、tokens/s 與記憶體（Ollama 回報）· 不記錄學生訊息
          </p>
        </div>
        <div className="metric-actions">
          <label>
            <span className="sr-only">統計期間</span>
            <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
              <option value={1}>最近 1 天</option>
              <option value={7}>最近 7 天</option>
              <option value={30}>最近 30 天</option>
              <option value={90}>最近 90 天</option>
            </select>
          </label>
          <button className="small" onClick={() => setStamp(Date.now())}>
            更新
          </button>
          <a className="button-link small" href={`/api/v1/admin/llm-metrics/export.csv?days=${days}`} download>
            下載 CSV
          </a>
        </div>
      </div>
      {error && <div className="state">{error}</div>}
      {data && !data.enabled && (
        <p className="notice metric-note">LLM_METRICS_ENABLED=false：目前不記錄新的推論，以下為先前的紀錄。</p>
      )}
      {data && (
        <>
          <dl className="metric-tiles">
            <div>
              <dt>推論次數</dt>
              <dd>{num(data.summary.reduce((sum, row) => sum + row.calls, 0))}</dd>
            </div>
            <MemoryTile
              title="GPU VRAM（峰值）"
              stats={memory.vram}
              capacity={capacity?.vram_mb}
              missing="未設定 LLM_HOST_VRAM_MB"
              extra={memory.model ? `模型共 ${num(memory.model.peak_mb)} MB` : undefined}
            />
            <MemoryTile
              title="系統 RAM（模型部分）"
              stats={memory.ram}
              capacity={capacity?.ram_mb}
              missing="未設定 LLM_HOST_RAM_MB"
            />
            <MemoryTile
              title="API 程序 RSS（峰值）"
              stats={memory.api_rss}
              capacity={capacity?.api_host_mb}
              missing="無法讀取主機容量"
            />
          </dl>
          <div className="table-wrap metric-table">
            <table>
              <caption className="sr-only">各 Agent 的推論效能摘要</caption>
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>次數（失敗）</th>
                  <th>平均 / p95 等待</th>
                  <th>載入 · 提示 · 生成</th>
                  <th>提示 / 輸出 tokens</th>
                  <th>快取命中</th>
                  <th>生成速度</th>
                  {promptSpeed && <th>提示處理速度</th>}
                </tr>
              </thead>
              <tbody>
                {data.summary.map((row) => (
                  <tr key={row.group}>
                    <td>{row.label}</td>
                    <td>
                      {row.calls}（{row.failed}）
                    </td>
                    <td>
                      {num(row.mean_client_ms)} / {num(row.p95_client_ms)} ms
                    </td>
                    <td>
                      {num(row.mean_load_ms)} · {num(row.mean_prompt_eval_ms)} · {num(row.mean_eval_ms)} ms
                    </td>
                    <td>
                      {num(row.mean_prompt_tokens)} / {num(row.mean_output_tokens)}
                    </td>
                    <td>{row.cache_hit_pct == null ? "—" : `${num(row.cache_hit_pct)}%`}</td>
                    <td>{num(row.mean_output_tps, 1)} tok/s</td>
                    {promptSpeed && <td>{num(row.mean_prompt_tps, 1)} tok/s</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!data.summary.length && <div className="state">此期間尚無 Agent 推論紀錄。學生使用選課助理後會自動記錄。</div>}
          {data.summary.length > 0 && (
            <div className="metric-charts">
              {CHARTS.map(([name, alt]) => (
                <img
                  key={name + stamp + revision}
                  src={`/api/v1/admin/llm-metrics/charts/${name}.svg?days=${days}&v=${stamp}`}
                  alt={alt}
                  loading="lazy"
                />
              ))}
            </div>
          )}
          {data.recent.length > 0 && (
            <details className="metric-recent">
              <summary>最近 {data.recent.length} 次推論</summary>
              <div className="table-wrap metric-table">
                <table>
                  <thead>
                    <tr>
                      <th>時間</th>
                      <th>Agent</th>
                      <th>結果</th>
                      <th>等待</th>
                      <th>載入</th>
                      <th>提示（快取）/ 輸出 tokens</th>
                      <th>生成速度</th>
                      <th>VRAM / RAM</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.recent.map((row, index) => (
                      <tr key={row.occurred_at + index}>
                        <td>{dateTime(row.occurred_at)}</td>
                        <td>{PURPOSE[row.purpose] || row.purpose}</td>
                        <td>{row.status === "OK" ? "成功" : row.status}</td>
                        <td>{num(row.client_ms)} ms</td>
                        <td>
                          {num(row.load_ms)} ms
                          {(row.load_ms || 0) >= data.cold_load_ms && <small>冷啟動</small>}
                        </td>
                        <td>
                          {num(row.prompt_tokens)}（{num(row.cached_prompt_tokens)}）/ {num(row.output_tokens)}
                        </td>
                        <td>{row.output_tps == null ? "—" : `${num(row.output_tps, 1)} tok/s`}</td>
                        <td>
                          {mb(row.vram_bytes)} / {mb(row.ram_bytes)} MB
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
          <p className="metric-note">
            CSV 為逐次紀錄；完整報表（CSV、長條圖、Markdown）可在 API 容器執行{" "}
            <code>python -m app.cli.llm_perf export</code>，固定題目的基準測試為 <code>python -m app.cli.llm_perf benchmark</code>。
          </p>
        </>
      )}
    </section>
  );
}

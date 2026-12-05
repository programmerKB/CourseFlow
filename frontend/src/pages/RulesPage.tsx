/** Registration rules (選課規則): static explanation of the phases and the admission checks. */

export default function RulesPage() {
  return (
    <section className="panel rules">
      <p className="eyebrow">SRS 4.0 · 選課規則</p>
      <h2>從登記，到正式選課</h2>
      <div className="rule-grid">
        {[
          [
            "初選登記",
            "開放期間可登記或取消。每門課只能保留一個待分發班別。登記當下即檢查先修、衝堂與 18 學分，待分發的登記也一併計算；登記不代表選上。",
          ],
          [
            "固定種子分發",
            "管理員於初選截止後分發。以 SHA-256(v1|seed|student_id|section_id) 升冪決定順序，登記時間不影響排序。",
          ],
          [
            "即時加退選",
            "分發公布且加退選期間開放時，可在網頁或英文選課助理加選、退選，兩者執行同一套檢查。加選成功後以 Gmail 寄出選課確認信。",
          ],
        ].map(([h, p]) => (
          <div key={h}>
            <h3>{h}</h3>
            <p>{p}</p>
          </div>
        ))}
      </div>
      <h3>錄取依序檢查</h3>
      <ol>
        <li>班別屬於該學期，且開放選課。</li>
        <li>同學期尚未正式選上相同課程（不同班別也算重複）。</li>
        <li>所有先修科目已於先前結束的學期通過。</li>
        <li>全部上課時段均未衝堂；首尾相接的時段可以同時選。</li>
        <li>加選後總學分不超過 18 學分，也不超過個人本學期上限；剛好 18 學分可受理。</li>
        <li>班別有效選課人數小於容量。</li>
      </ol>
      <p>
        所有期限採 [開始時間,
        截止時間)，到達截止時刻即不再受理。畫面名額為查詢當下快照，以資料庫交易提交結果為準。
      </p>
      <p>
        初選結果與目前正式選課分開保存。退選後仍可查閱當初分發結果。候補、收藏、授權碼與多志願順位不在本版功能範圍。
      </p>
    </section>
  );
}

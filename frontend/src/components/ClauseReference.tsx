import type { ClauseCitation } from '../utils/citation'

export default function ClauseReference({ citation }: { citation?: ClauseCitation | null }) {
  if (!citation) return null
  return (
    <details>
      <summary>规程 {citation.document_id} · 版本 {citation.version} · 条款 {citation.clause_id} · 第 {citation.page} 页</summary>
      <div style={{ whiteSpace: 'pre-wrap' }}>{citation.text}</div>
    </details>
  )
}

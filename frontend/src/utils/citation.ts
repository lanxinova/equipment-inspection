export interface ClauseCitation {
  document_id: string
  version: string
  clause_id: string
  page: number
  text: string
}

export function parseCitation(input: string): ClauseCitation {
  const value = JSON.parse(input)
  for (const key of ['document_id', 'version', 'clause_id', 'text']) {
    if (typeof value?.[key] !== 'string' || !value[key].trim()) {
      throw new Error(`缺少有效字段 ${key}`)
    }
  }
  if (!Number.isSafeInteger(value.page) || value.page < 1) throw new Error('页码须为正整数')
  const { document_id, version, clause_id, page, text } = value
  return { document_id, version, clause_id, page, text }
}

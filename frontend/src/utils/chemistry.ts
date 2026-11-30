import type { ChemistryRule } from '../types'

export function ruleLabel(rule: ChemistryRule): string {
  switch (rule.kind) {
    case 'SHIFT': return `每班 8 小时（起点 ${rule.anchor}）`
    case 'PERIOD': return `每 ${rule.interval_hours} 小时（起点 ${rule.anchor}）`
    case 'RUNTIME': return `累计运行每 ${rule.interval_hours} 小时`
    case 'CONDITION': return `${rule.metric} 达到 ${rule.threshold} ${rule.unit}`
  }
}

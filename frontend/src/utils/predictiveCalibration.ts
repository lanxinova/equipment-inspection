import type {
  CalibrationReport,
  FailureType,
  LabeledRiskSampleInput,
  ReliabilityBin,
} from '../types'

export const FAILURE_TYPE_LABELS: Record<FailureType, string> = {
  MAJOR_OR_CRITICAL_DEFECT: '重要或紧急缺陷（MAJOR / CRITICAL）',
  CRITICAL_DEFECT_ONLY: '仅紧急缺陷（CRITICAL）',
  ABNORMAL_INSPECTION_BURST: '严重异常点检（SEVERE）',
}

export const CALIBRATION_STATUS_META: Record<
  CalibrationReport['calibration_status'],
  { label: string; color: string; alertType: 'success' | 'warning' | 'error'; summary: string }
> = {
  CALIBRATED_VALIDATED: {
    label: '已通过时间留出校准',
    color: 'green',
    alertType: 'success',
    summary: 'Platt 校准模型在时间留出集上同时优于先验基线与未校准启发式基线，且 ECE 满足阈值要求。',
  },
  CALIBRATION_REJECTED_USE_BASELINE: {
    label: '校准未达标，已回退排序模式',
    color: 'orange',
    alertType: 'warning',
    summary: '校准结果未满足单调性、Brier 增益或 ECE 上限要求，自动禁用校准概率输出，仅作风险排序参考。',
  },
  DEGRADED_INSUFFICIENT_LABELS: {
    label: '样本不足，触发退化保护',
    color: 'gold',
    alertType: 'warning',
    summary: '历史有效样本或正负故障标签数量低于最低要求，无法拟合可靠概率校准曲线，已退化为未校准排序。',
  },
}

/**
 * 生成无未来信息泄漏的严格递增 UTC 回测截断时点：
 * 最新截断时点不晚于 anchorUtc - horizonDays，保证未来标签窗口 (as_of, as_of + horizonDays] 已完整观测。
 */
export function buildBacktestCutoffs(
  anchorUtcIso: string,
  count: number,
  stepDays: number,
  horizonDays: number,
): string[] {
  const safeCount = Math.max(2, Math.min(36, Math.floor(count)))
  const safeStep = Math.max(1, Math.floor(stepDays))
  const safeHorizon = Math.max(7, Math.min(90, Math.floor(horizonDays)))
  const anchorMs = Date.parse(anchorUtcIso)
  if (!Number.isFinite(anchorMs)) {
    throw new Error('无效的基准 UTC 时间')
  }
  const dayMs = 24 * 60 * 60 * 1000
  const latestCutoffMs = anchorMs - safeHorizon * dayMs
  const cutoffs: string[] = []
  for (let idx = safeCount - 1; idx >= 0; idx -= 1) {
    const dt = new Date(latestCutoffMs - idx * safeStep * dayMs)
    cutoffs.push(dt.toISOString())
  }
  return cutoffs
}

export type SyntheticPresetKey =
  | 'validated_demo'
  | 'insufficient_degraded'
  | 'overconfident_rejected'

/**
 * 构造确定性的合成带标签演练样本，用于在空库或少缺陷演示环境下
 * 直观验证 Platt 校准增益、样本不足退化与非单调拒收三条路径。
 */
export function buildSyntheticCalibrationPreset(
  preset: SyntheticPresetKey,
): LabeledRiskSampleInput[] {
  const baseMs = Date.parse('2026-01-01T00:00:00.000Z')
  const dayMs = 24 * 60 * 60 * 1000

  if (preset === 'insufficient_degraded') {
    return Array.from({ length: 10 }, (_, idx) => ({
      equipment_code: `EQ-SIM-${String((idx % 4) + 1).padStart(2, '0')}`,
      as_of: new Date(baseMs + idx * 10 * dayMs).toISOString(),
      risk_score: idx % 2 === 0 ? 78 : 22,
      outcome_occurred: idx % 3 === 0,
    }))
  }

  if (preset === 'overconfident_rejected') {
    // 刻意构造风险分与故障标签负相关（高分不故障、低分故障），触发非正斜率与基线未达标拒收
    return Array.from({ length: 40 }, (_, idx) => {
      const highScore = idx % 2 === 0
      return {
        equipment_code: `EQ-REV-${String((idx % 8) + 1).padStart(2, '0')}`,
        as_of: new Date(baseMs + Math.floor(idx / 4) * 14 * dayMs).toISOString(),
        risk_score: highScore ? 82 - (idx % 6) : 18 + (idx % 6),
        outcome_occurred: !highScore,
      }
    })
  }

  // validated_demo: 真实故障率相对未校准启发式 sigmoid 更平缓且具单调区分度（60 条按时间递增样本）
  // 风险分 30-45 的启发式 sigmoid 偏低/偏高，而高风险分 75-92 的故障率约 70%，低风险分 10-25 约 5%，
  // 中等风险分 45-65 约 25%（与默认 (score-50)/12 的过度乐观/过度悲观拉开差距，使 Platt 明显降低 Brier 与 ECE）。
  const pattern: Array<{ score: number; occurred: boolean }> = [
    { score: 15, occurred: false },
    { score: 20, occurred: false },
    { score: 24, occurred: false },
    { score: 52, occurred: false },
    { score: 56, occurred: false },
    { score: 58, occurred: true },
    { score: 62, occurred: false },
    { score: 78, occurred: true },
    { score: 85, occurred: true },
    { score: 90, occurred: true },
  ]
  const samples: LabeledRiskSampleInput[] = []
  for (let wave = 0; wave < 6; wave += 1) {
    const asOf = new Date(baseMs + wave * 35 * dayMs).toISOString()
    pattern.forEach((p, idx) => {
      const jitter = ((wave + idx) % 3) - 1
      samples.push({
        equipment_code: `EQ-CAL-${String(idx + 1).padStart(2, '0')}`,
        as_of: asOf,
        risk_score: Math.max(0, Math.min(100, p.score + jitter)),
        outcome_occurred: p.occurred,
      })
    })
  }
  return samples
}

export function extractReliabilitySeries(bins: ReliabilityBin[] | undefined): Array<[number, number]> {
  if (!bins) return []
  return bins
    .filter((b) => b.count > 0 && b.mean_predicted_prob !== null && b.empirical_failure_rate !== null)
    .map((b) => [
      Number((b.mean_predicted_prob! * 100).toFixed(1)),
      Number((b.empirical_failure_rate! * 100).toFixed(1)),
    ])
}

export interface BaselineComparisonRow {
  key: string
  model: string
  role: string
  brier_score: number
  log_loss: number
  ece: number
  roc_auc: number | null
  precision_at_top_k: number
  recall_at_top_k: number | null
  extra: string
}

export function buildBaselineComparisonRows(report: CalibrationReport): BaselineComparisonRow[] {
  if (!report.baselines || !report.calibrated_model) {
    return []
  }
  const prev = report.baselines.prevalence_baseline
  const heur = report.baselines.heuristic_sigmoid_baseline
  const cal = report.calibrated_model
  return [
    {
      key: 'prevalence',
      model: '先验发生率基线',
      role: '常数基准',
      brier_score: prev.brier_score,
      log_loss: prev.log_loss,
      ece: prev.ece,
      roc_auc: prev.roc_auc,
      precision_at_top_k: prev.precision_at_top_k,
      recall_at_top_k: prev.recall_at_top_k,
      extra: prev.predicted_rate !== undefined ? `训练集故障率 ${(prev.predicted_rate * 100).toFixed(1)}%` : '-',
    },
    {
      key: 'heuristic',
      model: '未校准启发式 Sigmoid',
      role: '原有规则映射',
      brier_score: heur.brier_score,
      log_loss: heur.log_loss,
      ece: heur.ece,
      roc_auc: heur.roc_auc,
      precision_at_top_k: heur.precision_at_top_k,
      recall_at_top_k: heur.recall_at_top_k,
      extra: 'sigmoid((score-50)/12)',
    },
    {
      key: 'platt',
      model: 'Platt 逻辑回归校准',
      role: report.is_calibrated ? '通过校准验证' : '未通过（已回退）',
      brier_score: cal.brier_score,
      log_loss: cal.log_loss,
      ece: cal.ece,
      roc_auc: cal.roc_auc,
      precision_at_top_k: cal.precision_at_top_k,
      recall_at_top_k: cal.recall_at_top_k,
      extra: `BSS ${cal.brier_skill_score_vs_prevalence ?? 0} / 较启发式 Brier 降 ${(cal.brier_improvement_vs_heuristic ?? 0).toFixed(4)}`,
    },
  ]
}

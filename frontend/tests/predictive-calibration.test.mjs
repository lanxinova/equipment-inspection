import assert from 'node:assert/strict'
import test from 'node:test'
import {
  buildBacktestCutoffs,
  buildBaselineComparisonRows,
  buildSyntheticCalibrationPreset,
  CALIBRATION_STATUS_META,
  extractReliabilitySeries,
} from '../src/utils/predictiveCalibration.ts'

test('buildBacktestCutoffs generates strictly increasing zero-leakage UTC cutoffs', () => {
  const anchor = '2026-12-01T00:00:00.000Z'
  const cutoffs = buildBacktestCutoffs(anchor, 4, 30, 30)
  assert.equal(cutoffs.length, 4)
  // Latest cutoff must leave a full 30-day label horizon before anchor
  assert.equal(cutoffs[3], '2026-11-01T00:00:00.000Z')
  assert.equal(cutoffs[0], '2026-08-03T00:00:00.000Z')
  for (let i = 1; i < cutoffs.length; i += 1) {
    assert.ok(Date.parse(cutoffs[i]) > Date.parse(cutoffs[i - 1]))
  }
})

test('synthetic calibration presets cover validated, insufficient, and rejected paths', () => {
  const valid = buildSyntheticCalibrationPreset('validated_demo')
  assert.equal(valid.length, 60)
  assert.ok(valid.some((s) => s.outcome_occurred))
  assert.ok(valid.some((s) => !s.outcome_occurred))

  const degraded = buildSyntheticCalibrationPreset('insufficient_degraded')
  assert.equal(degraded.length, 10)

  const rejected = buildSyntheticCalibrationPreset('overconfident_rejected')
  assert.equal(rejected.length, 40)
  assert.equal(rejected[0].risk_score > 70 && rejected[0].outcome_occurred === false, true)
})

test('extractReliabilitySeries drops empty bins and converts to percentage points', () => {
  const pts = extractReliabilitySeries([
    { bin_range: [0, 0.2], count: 0, mean_predicted_prob: null, empirical_failure_rate: null, abs_gap: null },
    { bin_range: [0.2, 0.4], count: 5, mean_predicted_prob: 0.264, empirical_failure_rate: 0.2, abs_gap: 0.064 },
    { bin_range: [0.8, 1.0], count: 4, mean_predicted_prob: 0.875, empirical_failure_rate: 0.75, abs_gap: 0.125 },
  ])
  assert.deepEqual(pts, [
    [26.4, 20.0],
    [87.5, 75.0],
  ])
})

test('buildBaselineComparisonRows handles both degraded and evaluated reports', () => {
  const degraded = buildBaselineComparisonRows({
    failure_type: 'MAJOR_OR_CRITICAL_DEFECT',
    failure_definition: 'def',
    horizon_days: 30,
    lookback_days: 90,
    validation_method: 'chronological_holdout_30pct',
    dataset_sha256: 'abc',
    total_samples: 10,
    policy: { min_total_samples: 20, min_class_count_train: 3, min_class_count_holdout: 2, max_validated_ece: 0.15 },
    calibration_status: 'DEGRADED_INSUFFICIENT_LABELS',
    is_calibrated: false,
    recommended_mode: 'HEURISTIC_RANKING_ONLY',
    degradation_reason: 'too few',
    platt_parameters: null,
    baselines: null,
    calibrated_model: null,
  })
  assert.deepEqual(degraded, [])
  assert.equal(CALIBRATION_STATUS_META.DEGRADED_INSUFFICIENT_LABELS.alertType, 'warning')

  const baseMetrics = {
    brier_score: 0.21,
    log_loss: 0.62,
    ece: 0.14,
    roc_auc: 0.82,
    top_k_count: 5,
    precision_at_top_k: 0.8,
    recall_at_top_k: 0.67,
    reliability_bins: [],
  }
  const rows = buildBaselineComparisonRows({
    failure_type: 'MAJOR_OR_CRITICAL_DEFECT',
    failure_definition: 'def',
    horizon_days: 30,
    lookback_days: 90,
    validation_method: 'chronological_holdout_30pct',
    dataset_sha256: 'abc',
    total_samples: 60,
    policy: { min_total_samples: 20, min_class_count_train: 3, min_class_count_holdout: 2, max_validated_ece: 0.15 },
    calibration_status: 'CALIBRATED_VALIDATED',
    is_calibrated: true,
    recommended_mode: 'CALIBRATED_PLATT',
    platt_parameters: { slope_a: 6.2, intercept_b: -3.5, score_scale: 100 },
    baselines: {
      prevalence_baseline: { ...baseMetrics, predicted_rate: 0.35, brier_score: 0.23 },
      heuristic_sigmoid_baseline: baseMetrics,
    },
    calibrated_model: {
      ...baseMetrics,
      brier_score: 0.12,
      ece: 0.06,
      brier_skill_score_vs_prevalence: 0.4783,
      brier_improvement_vs_heuristic: 0.09,
    },
  })
  assert.equal(rows.length, 3)
  assert.equal(rows[2].key, 'platt')
  assert.ok(rows[2].extra.includes('BSS 0.4783'))
})

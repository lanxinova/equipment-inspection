import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  InputNumber,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
  Progress,
  message,
} from 'antd'
import {
  ExperimentOutlined,
  LineChartOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import ReactECharts from 'echarts-for-react'
import { predictiveApi } from '../api'
import { formatPredictiveTooltip } from '../utils/chartTooltip'
import {
  buildBacktestCutoffs,
  buildBaselineComparisonRows,
  buildSyntheticCalibrationPreset,
  CALIBRATION_STATUS_META,
  extractReliabilitySeries,
  FAILURE_TYPE_LABELS,
  type SyntheticPresetKey,
} from '../utils/predictiveCalibration'
import type { CalibrationReport, FailureType, PredictiveRiskItem } from '../types'
import { SYSTEM_LABEL, CRITICALITY_LABEL, EquipmentSystem, Criticality } from '../types'

const { Text, Paragraph } = Typography

export default function PredictiveMaintenance() {
  const [items, setItems] = useState<PredictiveRiskItem[]>([])
  const [loading, setLoading] = useState(false)

  // PP-070 / PP-138 时间留出回测与 Platt 概率校准工作台状态
  const [failureType, setFailureType] = useState<FailureType>('MAJOR_OR_CRITICAL_DEFECT')
  const [horizonDays, setHorizonDays] = useState<number>(30)
  const [lookbackDays, setLookbackDays] = useState<number>(90)
  const [cutoffCount, setCutoffCount] = useState<number>(6)
  const [cutoffStepDays, setCutoffStepDays] = useState<number>(30)
  const [calLoading, setCalLoading] = useState(false)
  const [calSourceLabel, setCalSourceLabel] = useState<string>('')
  const [report, setReport] = useState<CalibrationReport | null>(null)

  const load = () => {
    setLoading(true)
    predictiveApi.ranking(30)
      .then((r) => setItems(r.data))
      .finally(() => setLoading(false))
  }

  useEffect(load, [])

  const runDbBacktest = async () => {
    setCalLoading(true)
    try {
      const cutoffs = buildBacktestCutoffs(
        new Date().toISOString(),
        cutoffCount,
        cutoffStepDays,
        horizonDays,
      )
      const res = await predictiveApi.backtest({
        failure_type: failureType,
        horizon_days: horizonDays,
        lookback_days: lookbackDays,
        cutoff_dates: cutoffs,
      })
      setReport(res.data)
      setCalSourceLabel(`数据库历史零泄漏回测（${cutoffs.length} 个截断时点）`)
      message.success('已完成数据库时间留出回测')
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '历史回测执行失败')
    } finally {
      setCalLoading(false)
    }
  }

  const runSyntheticExercise = async (preset: SyntheticPresetKey, title: string) => {
    setCalLoading(true)
    try {
      const samples = buildSyntheticCalibrationPreset(preset)
      const res = await predictiveApi.calibrate({
        failure_type: failureType,
        horizon_days: horizonDays,
        lookback_days: lookbackDays,
        samples,
      })
      setReport(res.data)
      setCalSourceLabel(`合成演练样本：${title}（${samples.length} 条）`)
      message.success(`已完成 ${title}`)
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '概率校准演练执行失败')
    } finally {
      setCalLoading(false)
    }
  }

  const high = items.filter((i) => i.risk_level === 'HIGH').length
  const medium = items.filter((i) => i.risk_level === 'MEDIUM').length
  const low = items.filter((i) => i.risk_level === 'LOW').length
  const avgHeuristic = items.length
    ? Math.round((items.reduce((s, i) => s + i.failure_probability, 0) / items.length) * 100)
    : 0
  const uncalibratedNotice = items.length === 0 || items.some((i) => i.is_calibrated_probability === false)

  const scatterOption = {
    tooltip: {
      trigger: 'item',
      formatter: (p: any) => {
        const d = p.data._raw as PredictiveRiskItem
        return formatPredictiveTooltip(d)
      },
    },
    grid: { left: 50, right: 30, top: 30, bottom: 50 },
    xAxis: { type: 'value', name: '健康度' },
    yAxis: { type: 'value', name: '风险分', min: 0, max: 100 },
    series: [{
      type: 'scatter',
      data: items.map((i) => ({
        value: [i.health_score, i.risk_score],
        _raw: i,
        itemStyle: {
          color: i.risk_level === 'HIGH' ? '#ff4d4f' : i.risk_level === 'MEDIUM' ? '#faad14' : '#52c41a',
        },
        symbolSize: i.criticality === 'A' ? 18 : i.criticality === 'B' ? 12 : 8,
      })),
    }],
  }

  const comparisonRows = useMemo(
    () => (report ? buildBaselineComparisonRows(report) : []),
    [report],
  )

  const reliabilityOption = useMemo(() => {
    if (!report?.baselines || !report.calibrated_model) return null
    const heurPts = extractReliabilitySeries(report.baselines.heuristic_sigmoid_baseline.reliability_bins)
    const calPts = extractReliabilitySeries(report.calibrated_model.reliability_bins)
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: ['理想校准线 (y=x)', '未校准启发式 Sigmoid', 'Platt 校准模型'], bottom: 0 },
      grid: { left: 55, right: 25, top: 25, bottom: 55 },
      xAxis: { type: 'value', name: '预测概率 (%)', min: 0, max: 100 },
      yAxis: { type: 'value', name: '实测故障率 (%)', min: 0, max: 100 },
      series: [
        {
          name: '理想校准线 (y=x)',
          type: 'line',
          data: [[0, 0], [100, 100]],
          symbol: 'none',
          lineStyle: { type: 'dashed', color: '#8c8c8c', width: 1.5 },
        },
        {
          name: '未校准启发式 Sigmoid',
          type: 'line',
          data: heurPts,
          smooth: false,
          symbolSize: 8,
          itemStyle: { color: '#fa8c16' },
        },
        {
          name: 'Platt 校准模型',
          type: 'line',
          data: calPts,
          smooth: false,
          symbolSize: 9,
          itemStyle: { color: '#1677ff' },
        },
      ],
    }
  }, [report])

  const levelTag = (l: string) => {
    if (l === 'HIGH') return <Tag color="red">高风险</Tag>
    if (l === 'MEDIUM') return <Tag color="orange">中风险</Tag>
    return <Tag color="green">低风险</Tag>
  }

  const statusMeta = report ? CALIBRATION_STATUS_META[report.calibration_status] : null

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      {uncalibratedNotice && (
        <Alert
          type="info"
          showIcon
          message="口径声明：下方 Top 30 风险排行输出为未校准启发式评分（HEURISTIC_UNCALIBRATED），非真实故障概率"
          description="当前排序基于近 90 天缺陷、点检异常与健康度规则打分并做 Sigmoid 平滑，面向未来 30 天内重要/紧急缺陷排查优先级；如需概率校准评估与基线对比，请使用下方“时间留出回测与 Platt 概率校准工作台”。"
        />
      )}

      <Card>
        <Row gutter={16}>
          <Col span={6}><Statistic title="高风险设备" value={high} valueStyle={{ color: '#ff4d4f' }} /></Col>
          <Col span={6}><Statistic title="中风险设备" value={medium} valueStyle={{ color: '#faad14' }} /></Col>
          <Col span={6}><Statistic title="低风险设备" value={low} valueStyle={{ color: '#52c41a' }} /></Col>
          <Col span={6}>
            <Statistic
              title="启发式风险均值（未校准）"
              value={avgHeuristic}
              suffix="%"
            />
          </Col>
        </Row>
      </Card>

      <Card
        data-testid="predictive-calibration-workbench"
        title={(
          <Space>
            <SafetyCertificateOutlined />
            <span>故障预测时间留出回测与 Platt 概率校准工作台</span>
            <Tag color="blue">离线模拟评估</Tag>
          </Space>
        )}
      >
        <Space direction="vertical" size={14} style={{ width: '100%' }}>
          <Row gutter={[12, 12]} align="middle">
            <Col xs={24} md={8}>
              <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>目标故障口径</Text>
              <Select
                style={{ width: '100%' }}
                value={failureType}
                onChange={setFailureType}
                options={(Object.keys(FAILURE_TYPE_LABELS) as FailureType[]).map((k) => ({
                  value: k,
                  label: FAILURE_TYPE_LABELS[k],
                }))}
              />
            </Col>
            <Col xs={12} md={4}>
              <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>预测窗口 (天)</Text>
              <InputNumber min={7} max={90} value={horizonDays} onChange={(v) => setHorizonDays(v ?? 30)} style={{ width: '100%' }} />
            </Col>
            <Col xs={12} md={4}>
              <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>特征回看 (天)</Text>
              <InputNumber min={30} max={180} value={lookbackDays} onChange={(v) => setLookbackDays(v ?? 90)} style={{ width: '100%' }} />
            </Col>
            <Col xs={12} md={4}>
              <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>回测截断数</Text>
              <InputNumber min={2} max={24} value={cutoffCount} onChange={(v) => setCutoffCount(v ?? 6)} style={{ width: '100%' }} />
            </Col>
            <Col xs={12} md={4}>
              <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>截断步长 (天)</Text>
              <InputNumber min={7} max={90} value={cutoffStepDays} onChange={(v) => setCutoffStepDays(v ?? 30)} style={{ width: '100%' }} />
            </Col>
          </Row>

          <Space wrap>
            <Button
              type="primary"
              icon={<LineChartOutlined />}
              loading={calLoading}
              onClick={runDbBacktest}
            >
              运行数据库零泄漏回测
            </Button>
            <Button
              icon={<ExperimentOutlined />}
              loading={calLoading}
              onClick={() => runSyntheticExercise('validated_demo', '良性合成验证集（Platt 校准）')}
            >
              合成验证集演练（Platt 校准）
            </Button>
            <Button
              loading={calLoading}
              onClick={() => runSyntheticExercise('insufficient_degraded', '小样本退化保护演练')}
            >
              小样本退化演练
            </Button>
            <Button
              loading={calLoading}
              onClick={() => runSyntheticExercise('overconfident_rejected', '非单调拒收演练')}
            >
              非单调拒收演练
            </Button>
          </Space>

          {report && statusMeta && (
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              <Alert
                type={statusMeta.alertType}
                showIcon
                message={(
                  <Space wrap>
                    <Tag color={statusMeta.color}>{statusMeta.label}</Tag>
                    <Text strong>{calSourceLabel}</Text>
                    <Tag>推荐输出模式：{report.recommended_mode}</Tag>
                  </Space>
                )}
                description={(
                  <div>
                    <div>{statusMeta.summary}</div>
                    {report.degradation_reason && (
                      <div style={{ marginTop: 4 }}><Text type="warning">退化原因：{report.degradation_reason}</Text></div>
                    )}
                    {report.rejection_reasons && report.rejection_reasons.length > 0 && (
                      <ul style={{ margin: '6px 0 0 18px', padding: 0 }}>
                        {report.rejection_reasons.map((r) => <li key={r}>{r}</li>)}
                      </ul>
                    )}
                  </div>
                )}
              />

              <Descriptions size="small" bordered column={{ xs: 1, sm: 2, md: 4 }}>
                <Descriptions.Item label="标签定义" span={2}>{report.failure_definition}</Descriptions.Item>
                <Descriptions.Item label="总样本 / 留出方法">{report.total_samples} 条 / {report.validation_method}</Descriptions.Item>
                <Descriptions.Item label="数据指纹">
                  <Text code>{report.dataset_sha256.slice(0, 16)}...</Text>
                </Descriptions.Item>
                {report.train_samples !== undefined && (
                  <>
                    <Descriptions.Item label="训练段（正例）">{report.train_samples} 条（{report.train_positives} 正）</Descriptions.Item>
                    <Descriptions.Item label="时间留出段（正例）">{report.holdout_samples} 条（{report.holdout_positives} 正）</Descriptions.Item>
                    <Descriptions.Item label="训练截止 UTC">{report.train_end_utc || '-'}</Descriptions.Item>
                    <Descriptions.Item label="留出起始 UTC">{report.holdout_start_utc || '-'}</Descriptions.Item>
                  </>
                )}
                {report.platt_parameters && (
                  <Descriptions.Item label="Platt 参数 (a, b)" span={4}>
                    slope_a = {report.platt_parameters.slope_a}，intercept_b = {report.platt_parameters.intercept_b}（score_scale = {report.platt_parameters.score_scale}）
                  </Descriptions.Item>
                )}
              </Descriptions>

              {comparisonRows.length > 0 && (
                <Row gutter={16}>
                  <Col xs={24} lg={14}>
                    <Table
                      rowKey="key"
                      size="small"
                      pagination={false}
                      dataSource={comparisonRows}
                      columns={[
                        { title: '评估对象', dataIndex: 'model', width: 155 },
                        { title: '口径角色', dataIndex: 'role', width: 115 },
                        { title: 'Brier ↓', dataIndex: 'brier_score', width: 85, render: (v: number) => v.toFixed(4) },
                        { title: 'ECE ↓', dataIndex: 'ece', width: 80, render: (v: number) => v.toFixed(4) },
                        { title: 'ROC-AUC ↑', dataIndex: 'roc_auc', width: 95, render: (v: number | null) => v === null ? '-' : v.toFixed(4) },
                        { title: 'Top-K 精度', dataIndex: 'precision_at_top_k', width: 95, render: (v: number) => `${(v * 100).toFixed(1)}%` },
                        { title: '说明 / 技能增益', dataIndex: 'extra' },
                      ]}
                      scroll={{ x: 760 }}
                    />
                  </Col>
                  <Col xs={24} lg={10}>
                    {reliabilityOption && (
                      <Card size="small" title="分箱可靠性曲线（Reliability Diagram）">
                        <ReactECharts option={reliabilityOption} style={{ height: 240 }} />
                      </Card>
                    )}
                  </Col>
                </Row>
              )}
            </Space>
          )}
        </Space>
      </Card>

      <Card title={<Space><ThunderboltOutlined />风险分布（健康度 × 风险分）</Space>}
        extra={<Button icon={<ReloadOutlined />} size="small" onClick={load}>刷新</Button>}>
        <ReactECharts option={scatterOption} style={{ height: 320 }} />
        <Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0, fontSize: 12 }}>
          点大小代表设备等级（A 最大），颜色代表风险等级。理想区域：右下（健康度高、风险分低）。
        </Paragraph>
      </Card>

      <Card title="重点关注 Top 30（未校准启发式风险排序）">
        <Table
          rowKey="equipment_id"
          loading={loading}
          dataSource={items}
          pagination={{ pageSize: 15 }}
          columns={[
            { title: '编号', dataIndex: 'code', width: 140 },
            { title: '设备', dataIndex: 'name' },
            {
              title: '系统', dataIndex: 'equipment_system', width: 100,
              render: (v) => SYSTEM_LABEL[v as EquipmentSystem] || v,
            },
            {
              title: '等级', dataIndex: 'criticality', width: 90,
              render: (v) => <Tag color={v === 'A' ? 'red' : v === 'B' ? 'orange' : 'default'}>{CRITICALITY_LABEL[v as Criticality]}</Tag>,
            },
            {
              title: '健康度', dataIndex: 'health_score', width: 110,
              render: (v) => <Progress percent={v} size="small" status={v < 60 ? 'exception' : v < 80 ? 'active' : 'success'} />,
            },
            { title: '90天缺陷', dataIndex: 'defects_90d', width: 90 },
            {
              title: '紧急', dataIndex: 'critical_90d', width: 70,
              render: (v) => v > 0 ? <Tag color="red">{v}</Tag> : v,
            },
            { title: '点检异常', dataIndex: 'abnormal_records_90d', width: 100 },
            {
              title: '启发式映射（未校准）',
              dataIndex: 'failure_probability',
              width: 150,
              render: (v: number, row: PredictiveRiskItem) => (
                <Space size={4}>
                  <Text strong style={{ color: v >= 0.6 ? '#ff4d4f' : v >= 0.4 ? '#faad14' : '#52c41a' }}>
                    {(v * 100).toFixed(1)}%
                  </Text>
                  {row.is_calibrated_probability === false && <Tag>未校准</Tag>}
                </Space>
              ),
            },
            {
              title: '风险分', dataIndex: 'risk_score', width: 90,
              render: (v: number) => <Text strong>{v}</Text>,
            },
            { title: '风险等级', dataIndex: 'risk_level', width: 100, render: (v) => levelTag(v) },
            { title: '建议', dataIndex: 'recommendation', ellipsis: true },
          ]}
          scroll={{ x: 1450 }}
        />
      </Card>
    </Space>
  )
}

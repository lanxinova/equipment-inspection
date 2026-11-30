import ClauseReference from '../components/ClauseReference'
import { parseCitation } from '../utils/citation'
import { useAuthStore, canWrite } from '../stores/auth'
import { useEffect, useState } from 'react'
import { Card, Table, Tag, Button, Space, Drawer, List, Typography, Modal, Input, InputNumber, DatePicker, message } from 'antd'
import { NodeIndexOutlined, ReloadOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import { ruleLabel } from '../utils/chemistry'
import { routeApi } from '../api'
import { InspectionRoute, InspectionPoint, SYSTEM_LABEL } from '../types'

const { Text, Paragraph } = Typography

const FREQ_LABEL: Record<string, string> = {
  SHIFT: '班次', DAILY: '每日', WEEKLY: '每周', MONTHLY: '每月',
}

export default function RouteList() {
  const [rows, setRows] = useState<InspectionRoute[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [detail, setDetail] = useState<InspectionRoute | null>(null)

  const writable = useAuthStore(s => canWrite(s.role))
  const [editingPoint, setEditingPoint] = useState<InspectionPoint | null>(null)
  const [reference, setReference] = useState('')
  const [observationAt, setObservationAt] = useState<dayjs.Dayjs | null>(null)
  const [value, setValue] = useState<number | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const rule = detail?.chemistry_rule
  const needsValue = rule?.kind === 'RUNTIME' || rule?.kind === 'CONDITION'

  const saveObservation = async () => {
    if (!detail || !observationAt || submitting || (needsValue && value === null)) return
    setSubmitting(true)
    try {
      const result = await routeApi.observe(detail.id, observationAt.toISOString(), needsValue ? value! : undefined)
      message.success(result.data.task_id ? `对应点检任务 #${result.data.task_id}` : '已核对，本次无需新任务')
      setObservationAt(null)
    } catch (err: any) {
      message.error(typeof err?.detail === 'string' ? err.detail : '提交失败，请核对观测值和时间')
    } finally {
      setSubmitting(false)
    }
  }

  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const saveCitation = async () => {
    if (!detail || !editingPoint || saving) return
    let citation
    try {
      citation = parseCitation(reference)
    } catch {
      setError('请粘贴 askdoc 导出的完整条款 JSON，包含文档、版本、条款、页码和原文。')
      return
    }
    setSaving(true)
    try {
      await routeApi.bindCitation(editingPoint.id, citation)
      setEditingPoint(null)
      message.success('已更新测点条款')
      await openDetail(detail.id)
    } catch {
      message.error('请刷新路线详情，核对条款保存结果')
    } finally {
      setSaving(false)
    }
  }

  const load = () => {
    setLoading(true)
    routeApi.list({ page, page_size: 15 })
      .then((r) => { setRows(r.data.items); setTotal(r.data.total) })
      .finally(() => setLoading(false))
  }
  useEffect(load, [page])

  const openDetail = async (id: number) => {
    const res = await routeApi.get(id)
    setValue(null)
    setObservationAt(null)
    setDetail(res.data)
    setDrawerOpen(true)
  }

  return (
    <Card title={<Space><NodeIndexOutlined />点检路线</Space>}
      extra={<Button icon={<ReloadOutlined />} onClick={load} />}>
      <Table
        rowKey="id"
        loading={loading}
        dataSource={rows}
        pagination={{ current: page, pageSize: 15, total, onChange: setPage }}
        columns={[
          { title: '编号', dataIndex: 'route_no', width: 100 },
          { title: '名称', dataIndex: 'name' },
          { title: '主要系统', dataIndex: 'equipment_system', width: 110,
            render: (v) => v ? (SYSTEM_LABEL[v as keyof typeof SYSTEM_LABEL] || v) : '-' },
          { title: '频率', dataIndex: 'frequency', width: 90,
            render: (v, row: InspectionRoute) => <Tag color="blue">{row.chemistry_rule ? ruleLabel(row.chemistry_rule) : FREQ_LABEL[v] || v}</Tag> },
          { title: '测点数', dataIndex: 'point_count', width: 90 },
          { title: '预计耗时', dataIndex: 'estimated_duration', width: 110, render: (v) => `${v} 分钟` },
          { title: '启用', dataIndex: 'is_active', width: 70,
            render: (v) => v ? <Tag color="green">是</Tag> : <Tag>否</Tag> },
          { title: '操作', width: 100, fixed: 'right' as const,
            render: (_: any, r: InspectionRoute) => (
              <Button size="small" onClick={() => openDetail(r.id)}>查看测点</Button>
            ) },
        ]}
      />

      <Drawer
        title={detail ? `${detail.route_no} · ${detail.name}` : '路线详情'}
        open={drawerOpen} onClose={() => setDrawerOpen(false)} width={620}
      >
        {detail && (
          <>
            <Paragraph type="secondary">
              {detail.equipment_system && <>{SYSTEM_LABEL[detail.equipment_system as keyof typeof SYSTEM_LABEL] || detail.equipment_system} · </>}
              {rule ? ruleLabel(rule) : FREQ_LABEL[detail.frequency]} · 预计 {detail.estimated_duration} 分钟
            </Paragraph>
            {rule && writable && detail.is_active && <Space wrap style={{ marginBottom: 12 }}>
              <DatePicker showTime value={observationAt} onChange={setObservationAt} placeholder="离线观测时间" />
              {needsValue && <InputNumber aria-label="观测值" placeholder={rule.kind === 'RUNTIME' ? '累计小时' : rule.unit}
                value={value} onChange={setValue} />}
              <Button loading={submitting} disabled={!observationAt || (needsValue && value === null)}
                onClick={saveObservation}>核对触发条件</Button>
            </Space>}
            <List
              dataSource={detail.points || []}
              renderItem={(p: InspectionPoint) => (
                <List.Item>
                  <List.Item.Meta
                    title={<Space><Tag>{p.point_no}</Tag><Text strong>#{p.sequence} {p.equipment_name}</Text><Text type="secondary">{p.equipment_code}</Text></Space>}
                    description={
                      <>
                        <div>检查项：{(p.check_items || []).map(c => `${c.name}${c.unit ? `(${c.unit})` : ''}`).join('、')}</div>
                        <ClauseReference citation={p.citation} />
                        {writable && <Button size="small" onClick={() => {
                          setEditingPoint(p)
                          setReference(p.citation ? JSON.stringify(p.citation, null, 2) : '')
                          setError('')
                        }}>绑定规程条款</Button>}
                        {p.standard && <div style={{ color: '#888' }}>标准：{p.standard}</div>}
                      </>
                    }
                  />
                </List.Item>
              )}
            />
          </>
        )}
      </Drawer>
      <Modal title="绑定规程条款" open={!!editingPoint} onOk={saveCitation}
        confirmLoading={saving} onCancel={() => setEditingPoint(null)}>
        <label htmlFor="citation-json">askdoc 条款 JSON</label>
        <Input.TextArea id="citation-json" value={reference} rows={7}
          onChange={event => { setReference(event.target.value); setError('') }} />
        {error && <Text type="danger" role="alert">{error}</Text>}
      </Modal>
    </Card>
  )
}

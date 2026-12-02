const dateTimeParts = {
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
}
const dateTime = new Intl.DateTimeFormat('zh-CN', dateTimeParts)
const fileDateTime = new Intl.DateTimeFormat('zh-CN', { ...dateTimeParts, second: '2-digit' })

export function shortTime(value, showSeconds = false) {
  if (!Number.isFinite(value)) return '—'
  const formatter = showSeconds ? fileDateTime : dateTime
  return formatter.format(new Date(value * 1000)).replace(/\//g, '-')
}

export function fullTime(value) {
  if (!Number.isFinite(value)) return '未知'
  return new Date(value * 1000).toLocaleString('zh-CN', { hour12: false })
}

export function resourceTimeTitle(row, key) {
  const value = row[key]
  return Number.isFinite(value) ? fullTime(value) + '（Windows 文件属性）' : '未知'
}

export function sizeText(value) {
  if (!Number.isFinite(value)) return '—'
  if (value < 1024) return value + ' B'
  const units = ['KB', 'MB', 'GB', 'TB']
  let amount = value / 1024
  let unit = 0
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024
    unit += 1
  }
  return amount.toFixed(2) + ' ' + units[unit]
}

export function sourceText(row) {
  return [row.source, row.status !== row.source ? row.status : null].filter(Boolean).join(' · ') || '—'
}

export const resourceColumns = [
  { key: 'name', label: '名称', minWidth: 190 },
  { key: 'category', label: '用途', minWidth: 102 },
  { key: 'extension', label: '类型', minWidth: 76 },
  { key: 'size', label: '大小', minWidth: 82 },
  { key: 'modified', label: '本机修改时间', minWidth: 132 },
  { key: 'created', label: '本机创建时间', minWidth: 132 },
  { key: 'observed', label: '首次观测', minWidth: 112 },
  { key: 'source', label: '状态 / 来源', minWidth: 110 },
]

export const objectColumns = [
  { key: 'name', label: '对象名称', minWidth: 214 },
  { key: 'type', label: '类型', minWidth: 110 },
  { key: 'size', label: '大小', minWidth: 88 },
  { key: 'id', label: '对象 ID', minWidth: 192 },
]

export function cellText(row, key) {
  if (key === 'size') return sizeText(row.size)
  if (key === 'modified' || key === 'created') return shortTime(row[key], true)
  if (key === 'observed') return shortTime(row.observed)
  if (key === 'extension' && row.kind === 'directory') return '文件夹'
  if (key === 'source') return sourceText(row)
  return row[key] || '—'
}

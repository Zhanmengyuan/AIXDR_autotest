export const CATEGORY_ORDER = ['detect', 'generate', 'query', 'qa']

export const CATEGORY_META = {
  detect: { label: '检测研判类', icon: '🔍' },
  generate: { label: '内容生成类', icon: '📝' },
  query: { label: '查询类', icon: '🔎' },
  qa: { label: '知识问答类', icon: '💬' },
}

// 配置接口不可用时的兜底，与 scoring_configs v1 保持一致
export const DEFAULT_CATEGORY_WEIGHTS = {
  detect: { accuracy: 90, reliability: 5, content_quality: 5 },
  generate: { accuracy: 70, reliability: 15, content_quality: 15 },
  query: { accuracy: 80, reliability: 10, content_quality: 10 },
  qa: { accuracy: 90, reliability: 5, content_quality: 5 },
}

export function weightsFor(config, category) {
  return (
    config?.category_weights?.[category] ||
    DEFAULT_CATEGORY_WEIGHTS[category] ||
    {}
  )
}

export function formatWeights(weights) {
  const w = weights || {}
  const value = (n) => (n === undefined || n === null ? '—' : n)
  return `准确性${value(w.accuracy)}% · 稳定性${value(w.reliability)}% · 格式合规${value(w.content_quality)}%`
}

export function formatRatingRules(rules) {
  if (!rules) {
    return 'S：≥90 且维度≥85；A：≥80 且维度≥70；B：≥70 且维度≥60；C：≥60；D：<60 或任意维度<60。'
  }
  const parts = []
  for (const key of ['S', 'A', 'B', 'C']) {
    const rule = rules[key]
    if (!rule) continue
    const minScore = rule.min_score ?? 0
    const minDimension = rule.min_dimension ?? 0
    parts.push(
      minDimension > 0
        ? `${key}：综合分≥${minScore} 且维度≥${minDimension}`
        : `${key}：综合分≥${minScore}`,
    )
  }
  if (rules.D) parts.push('D：其余情况（<60 或任意维度<60）')
  return `${parts.join('；')}。`
}

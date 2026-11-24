<template>
  <div>
    <div class="page-header-bar">
      <div>
        <div class="page-title">首页 · 概览</div>
        <div class="page-subtitle">最近完整批次、整体表现与历史批次</div>
      </div>
      <router-link class="btn btn-primary" to="/upload">+ 上传测试数据</router-link>
    </div>

    <div v-if="loading" class="state-box">加载中…</div>
    <div v-else-if="error" class="state-box error">{{ error }}</div>

    <div v-else-if="!latest" class="state-box">
      还没有批次数据，<router-link class="link" to="/upload">先上传一批测试数据 →</router-link>
    </div>

    <template v-else>
      <div class="model-banner">
        <span class="label">最新完整批次</span>
        <span class="value">{{ latest.model_display }}</span>
        <span class="banner-divider"></span>
        <span class="label">批次</span>
        <span class="value small">{{ latest.run_id }}</span>
        <span class="banner-divider"></span>
        <span class="label">测试日期</span>
        <span class="value small">{{ latest.test_date }}</span>
      </div>

      <div class="stat-grid">
        <div class="stat-card purple">
          <div class="num">{{ fmt(latest.overall.score) }}</div>
          <div class="label">整体综合分</div>
          <div class="stat-extra">
            <span class="rating-pill" :class="'rating-' + latest.overall.rating">
              评级 {{ latest.overall.rating }}
            </span>
          </div>
        </div>
        <div class="stat-card green stat-card-dimensions">
          <div class="dimension-title">各维度整体表现</div>
          <div class="dimension-row">
            <div>
              <div class="dimension-num">{{ fmtDim(dims.accuracy) }}</div>
              <div class="dimension-label">准确性</div>
            </div>
            <div>
              <div class="dimension-num">{{ fmtDim(dims.reliability) }}</div>
              <div class="dimension-label">稳定性</div>
            </div>
            <div>
              <div class="dimension-num">{{ fmtDim(dims.content_quality) }}</div>
              <div class="dimension-label">格式合规</div>
            </div>
          </div>
        </div>
        <div class="stat-card blue">
          <div class="num">{{ latest.agent_count }}</div>
          <div class="label">参测智能体</div>
        </div>
        <div class="stat-card orange">
          <div class="num">{{ totalSamples.toLocaleString() }}</div>
          <div class="label">测试样本数</div>
        </div>
      </div>

      <div class="home-grid">
        <div class="card">
          <div class="card-title">📈 综合分趋势（最近 5 批）</div>
          <div v-if="trendPoints.length" ref="chartRef" class="home-chart"></div>
          <div v-else class="empty-chart">暂无趋势数据</div>
        </div>

        <div class="card">
          <div class="card-title">🔄 与上一版本对比</div>
          <div v-if="compareLoading" class="state-box">对比数据加载中…</div>
          <div v-else-if="compare" class="compare-summary">
            <div class="summary-row">
              <span class="c-gray">整体综合分</span>
              <span>
                <span class="c-gray">{{ fmt(compare.run_a.overall_score) }} → </span>
                <span class="c-green strong">{{ fmt(compare.run_b.overall_score) }}</span>
                <span :class="deltaClass(compare.overall_delta)">{{ deltaText(compare.overall_delta) }}</span>
              </span>
            </div>
            <div class="summary-row">
              <span class="c-gray">提升智能体</span>
              <span class="c-green strong">{{ compareCounts.up }} 个</span>
            </div>
            <div class="summary-row">
              <span class="c-gray">退化智能体</span>
              <span class="c-red strong">{{ compareCounts.down }} 个</span>
            </div>
            <div class="summary-row">
              <span class="c-gray">持平智能体</span>
              <span class="c-gray">{{ compareCounts.flat }} 个</span>
            </div>
            <div class="summary-row">
              <span class="c-gray">版本判定</span>
              <span class="c-yellow strong">{{ compare.decision }}</span>
            </div>
            <router-link
              class="btn btn-outline"
              :to="{ path: '/compare', query: { a: compare.run_a.run_id, b: compare.run_b.run_id } }"
            >
              查看详细对比 →
            </router-link>
          </div>
          <div v-else class="state-box">暂无上一版本可对比</div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">📋 历史批次列表</div>
        <div class="filter-bar">
          <div class="form-group">
            <label class="form-label">模型</label>
            <select v-model="filters.model" class="form-control">
              <option value="">全部模型</option>
              <option v-for="m in modelOptions" :key="m.value" :value="m.value">
                {{ m.label }}
              </option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">评级</label>
            <select v-model="filters.rating" class="form-control">
              <option value="">全部</option>
              <option v-for="r in ['S', 'A', 'B', 'C', 'D']" :key="r" :value="r">{{ r }} 级</option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">开始日期</label>
            <input v-model="filters.startDate" type="date" class="form-control" />
          </div>
          <div class="form-group">
            <label class="form-label">结束日期</label>
            <input v-model="filters.endDate" type="date" class="form-control" />
          </div>
          <div class="form-group">
            <label class="form-label">关键字</label>
            <input v-model="filters.keyword" class="form-control" placeholder="搜索批次名" />
          </div>
          <div class="filter-actions">
            <button class="btn btn-primary" :disabled="filtersLoading" @click="applyFilters">
              {{ filtersLoading ? '查询中…' : '筛选' }}
            </button>
            <button class="btn btn-outline" :disabled="filtersLoading" @click="resetFilters">
              重置
            </button>
          </div>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>批次</th>
                <th>模型</th>
                <th>整体综合分</th>
                <th>评级</th>
                <th>参测智能体</th>
                <th>总样本数</th>
                <th>最近上传</th>
                <th>测试日期</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="b in filteredBatches" :key="b.run_id">
                <td class="agent-name">{{ b.run_id }}</td>
                <td>{{ b.model_display }}</td>
                <td :class="scoreClass(b.overall_score)" style="font-weight: 700">
                  {{ fmt(b.overall_score) }}
                </td>
                <td><span class="badge" :class="'badge-' + b.rating">{{ b.rating }}</span></td>
                <td>{{ b.agent_count }}</td>
                <td>{{ b.total_samples ? Number(b.total_samples).toLocaleString() : '—' }}</td>
                <td class="c-gray">{{ b.last_uploaded_at || '—' }}</td>
                <td>{{ b.test_date }}</td>
                <td>
                  <router-link class="link" :to="`/report/${encodeURIComponent(b.run_id)}`">
                    查看报告 →
                  </router-link>
                </td>
              </tr>
              <tr v-if="!filteredBatches.length">
                <td colspan="9" class="c-gray" style="text-align: center; padding: 20px">
                  没有符合条件的批次
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="hint">总样本数与最近上传时间由 GET /batches 直接返回；筛选条件由后端处理。</div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { getAgents, getBatchReport, getBatches, getCompare } from '../api/report'

const loading = ref(false)
const error = ref('')
const agents = ref([])
const batches = ref([])
const latest = ref(null)
const compare = ref(null)
const compareLoading = ref(false)
const tableBatches = ref([])
const filtersLoading = ref(false)
const chartRef = ref(null)
let chart = null

const filters = reactive({
  model: '',
  rating: '',
  startDate: '',
  endDate: '',
  keyword: '',
})

const dims = computed(() => latest.value?.overall?.dimension_scores || {})
const totalSamples = computed(() =>
  (latest.value?.agents || []).reduce((sum, a) => sum + (a.total_samples || 0), 0),
)

const modelOptions = computed(() => {
  const map = new Map()
  for (const b of batches.value) {
    if (b.model) map.set(b.model, b.model_display || b.model)
  }
  return [...map.entries()].map(([value, label]) => ({ value, label }))
})

const sortedBatchesByTestDateDesc = computed(() =>
  [...batches.value].sort((a, b) =>
    `${b.test_date}${b.run_id}`.localeCompare(`${a.test_date}${a.run_id}`),
  ),
)

const filteredBatches = computed(() => tableBatches.value)

const trendPoints = computed(() =>
  [...batches.value]
    .sort((a, b) => `${a.test_date}${a.run_id}`.localeCompare(`${b.test_date}${b.run_id}`))
    .slice(-5),
)

const compareCounts = computed(() => {
  const counts = { up: 0, down: 0, flat: 0 }
  for (const agent of compare.value?.agents || []) {
    if (agent.conclusion === '提升') counts.up += 1
    else if (agent.conclusion === '退化') counts.down += 1
    else counts.flat += 1
  }
  return counts
})

function completeBatches(descList) {
  const total = agents.value.length
  if (!total) return descList
  return descList.filter((b) => b.agent_count === total)
}

async function load() {
  loading.value = true
  error.value = ''
  compare.value = null
  compareLoading.value = false
  try {
    const [agentsRes, batchesRes] = await Promise.all([getAgents(''), getBatches('')])
    agents.value = agentsRes.data || []
    batches.value = batchesRes.data || []
    tableBatches.value = batches.value

    // 首页“最新完整批次”按测试日期取，不按上传时间；历史列表仍按最近上传排序
    const byTestDate = sortedBatchesByTestDateDesc.value
    const complete = completeBatches(byTestDate)
    const latestBatch = complete[0] || byTestDate[0]
    const previousBatch = complete[1] || byTestDate[1]

    if (!latestBatch) {
      latest.value = null
      return
    }

    const reportRes = await getBatchReport(latestBatch.run_id, '')
    latest.value = reportRes.data

    // 主内容先展示，对比卡片异步加载，避免阻塞首页
    loading.value = false
    await nextTick()
    renderChart()
    loadCompare(previousBatch, latestBatch)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function loadCompare(previousBatch, latestBatch) {
  if (!previousBatch || !latestBatch || previousBatch.run_id === latestBatch.run_id) {
    compare.value = null
    return
  }
  compareLoading.value = true
  try {
    const res = await getCompare(previousBatch.run_id, latestBatch.run_id, '')
    compare.value = res.data
  } catch (e) {
    compare.value = null
  } finally {
    compareLoading.value = false
  }
}

async function applyFilters() {
  const params = {}
  if (filters.model) params.model = filters.model
  if (filters.rating) params.rating = filters.rating
  if (filters.startDate) params.start_date = filters.startDate
  if (filters.endDate) params.end_date = filters.endDate
  if (filters.keyword.trim()) params.keyword = filters.keyword.trim()

  if (!Object.keys(params).length) {
    tableBatches.value = batches.value
    return
  }

  filtersLoading.value = true
  try {
    const res = await getBatches('', params)
    tableBatches.value = res.data || []
  } catch (e) {
    error.value = e.message
  } finally {
    filtersLoading.value = false
  }
}

function resetFilters() {
  filters.model = ''
  filters.rating = ''
  filters.startDate = ''
  filters.endDate = ''
  filters.keyword = ''
  tableBatches.value = batches.value
}

function renderChart(retry = 0) {
  const el = chartRef.value || document.querySelector('.home-chart')
  if (!el) {
    if (retry < 30) requestAnimationFrame(() => renderChart(retry + 1))
    return
  }
  if (!trendPoints.value.length) {
    if (chart) {
      chart.dispose()
      chart = null
    }
    return
  }
  if (!chart) chart = echarts.init(el)
  const points = trendPoints.value
  chart.setOption({
    tooltip: {
      trigger: 'axis',
      formatter: (items) => {
        const p = points[items[0].dataIndex]
        return `${p.run_id}<br/>${p.model_display} · ${p.test_date}<br/>综合分：${fmt(p.overall_score)}（${p.rating}）`
      },
    },
    grid: { left: 42, right: 16, top: 28, bottom: 48 },
    xAxis: {
      type: 'category',
      data: points.map((p) => p.run_id),
      axisLabel: { color: '#6b7280', fontSize: 10 },
      axisLine: { lineStyle: { color: '#e5e7eb' } },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      splitLine: { lineStyle: { color: '#f3f4f6' } },
      axisLabel: { color: '#9ca3af' },
    },
    series: [
      {
        type: 'bar',
        barWidth: 26,
        data: points.map((p) => ({
          value: p.overall_score,
          itemStyle: {
            color: latest.value?.run_id === p.run_id ? '#10b981' : '#9ca3af',
            borderRadius: [4, 4, 0, 0],
          },
        })),
        label: { show: true, position: 'top', fontSize: 10, color: '#6b7280' },
      },
    ],
  })
}

function fmt(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Number(value).toFixed(1)
}

function fmtDim(value) {
  return value === null || value === undefined ? '—' : Number(value).toFixed(1)
}

function scoreClass(score) {
  const n = Number(score)
  if (n >= 90) return 'c-green'
  if (n >= 80) return 'c-blue'
  if (n >= 70) return 'c-yellow'
  return 'c-red'
}

function deltaClass(delta) {
  if (delta > 0) return 'delta-up'
  if (delta < 0) return 'delta-down'
  return 'delta-flat'
}

function deltaText(delta) {
  if (delta > 0) return `↑ +${Number(delta).toFixed(1)}`
  if (delta < 0) return `↓ ${Number(delta).toFixed(1)}`
  return '→ 0.0'
}

watch(
  trendPoints,
  () => {
    nextTick(() => renderChart())
  },
  { flush: 'post' },
)

onMounted(load)
onBeforeUnmount(() => {
  if (chart) chart.dispose()
})
</script>

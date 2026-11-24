<template>
  <div>
    <div class="page-header-bar">
      <div>
        <div class="page-title">趋势分析</div>
        <div class="page-subtitle">查看智能体综合分历史变化（维度趋势接口待实现）</div>
      </div>
      <button class="btn btn-outline" @click="loadTrend" :disabled="loading">刷新</button>
    </div>

    <div class="card">
      <div class="form-group" style="max-width: 360px; margin-bottom: 0">
        <label class="form-label">选择智能体</label>
        <select class="form-control" v-model="selectedAgentId" @change="loadTrend">
          <option v-for="agent in agents" :key="agent.agent_id" :value="agent.agent_id">
            {{ agent.name }}（{{ agent.agent_id }}）
          </option>
        </select>
      </div>
    </div>

    <div v-if="loading" class="state-box">加载中…</div>
    <div v-else-if="error" class="state-box error">{{ error }}</div>

    <template v-else-if="trend">
      <div class="card">
        <div class="card-title">📈 {{ trend.name }} · 综合分趋势</div>
        <div v-if="trend.points.length" ref="chartRef" class="trend-chart"></div>
        <div v-else class="empty-chart">暂无历史批次数据</div>
      </div>

      <div class="card">
        <div class="card-title">历史分数明细</div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>批次</th>
                <th>模型</th>
                <th>测试日期</th>
                <th>综合分</th>
                <th>评级</th>
                <th>变化</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="point in trend.points" :key="point.run_id">
                <td class="agent-name">{{ point.run_id }}</td>
                <td>{{ point.model_display }}</td>
                <td class="c-gray">{{ point.test_date }}</td>
                <td :class="scoreClass(point.score)" style="font-weight: 700">
                  {{ fmt(point.score) }}
                </td>
                <td><span class="badge" :class="'badge-' + point.rating">{{ point.rating }}</span></td>
                <td :class="deltaClass(point.delta)">
                  {{ point.delta === null ? '— 首测' : deltaText(point.delta) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <div v-else class="state-box">请选择智能体查看趋势。</div>
  </div>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { getAgents, getTrend } from '../api/report'

const agents = ref([])
const selectedAgentId = ref('')
const trend = ref(null)
const loading = ref(false)
const error = ref('')
const chartRef = ref(null)
let chart = null

async function loadAgents() {
  const res = await getAgents('')
  agents.value = res.data || []
  if (!selectedAgentId.value && agents.value.length) {
    selectedAgentId.value = agents.value[0].agent_id
  }
}

async function loadTrend() {
  if (!selectedAgentId.value) return
  loading.value = true
  error.value = ''
  try {
    const res = await getTrend(selectedAgentId.value)
    trend.value = res.data
    await nextTick()
    renderChart()
  } catch (e) {
    trend.value = null
    error.value = e.message
  } finally {
    loading.value = false
  }
}

function renderChart(retry = 0) {
  const el = chartRef.value || document.querySelector('.trend-chart')
  if (!el) {
    if (retry < 30) requestAnimationFrame(() => renderChart(retry + 1))
    return
  }
  if (!trend.value || !trend.value.points.length) {
    if (chart) {
      chart.dispose()
      chart = null
    }
    return
  }
  if (!chart) {
    chart = echarts.init(el)
  }
  const points = trend.value.points
  chart.setOption({
    tooltip: {
      trigger: 'axis',
      formatter: (items) => {
        const item = items[0]
        const point = points[item.dataIndex]
        const delta = point.delta === null ? '首测' : deltaText(point.delta)
        return `${point.run_id}<br/>${point.model_display} · ${point.test_date}<br/>综合分：${fmt(point.score)}（${point.rating}）<br/>变化：${delta}`
      },
    },
    grid: { left: 48, right: 64, top: 32, bottom: 48 },
    xAxis: {
      type: 'category',
      data: points.map((p) => p.test_date),
      axisLine: { lineStyle: { color: '#d1d5db' } },
      axisLabel: { color: '#6b7280' },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      splitLine: { lineStyle: { color: '#f0f0f0' } },
      axisLabel: { color: '#6b7280' },
    },
    series: [
      {
        type: 'line',
        data: points.map((p) => p.score),
        smooth: true,
        symbolSize: 8,
        lineStyle: { color: '#667eea', width: 3 },
        itemStyle: { color: '#667eea' },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: 'rgba(102,126,234,0.22)' },
              { offset: 1, color: 'rgba(102,126,234,0.02)' },
            ],
          },
        },
        markLine: {
          silent: true,
          symbol: 'none',
          lineStyle: { type: 'dashed', color: '#d1d5db' },
          data: [
            { yAxis: 90, label: { formatter: 'S 90', color: '#10b981' } },
            { yAxis: 80, label: { formatter: 'A 80', color: '#3b82f6' } },
            { yAxis: 70, label: { formatter: 'B 70', color: '#f59e0b' } },
          ],
        },
      },
    ],
  })
  chart.resize()
}

function onResize() {
  if (chart) chart.resize()
}

const fmt = (value) =>
  value === null || value === undefined || Number.isNaN(Number(value))
    ? '—'
    : Number(value).toFixed(1)

const deltaText = (value) => {
  const num = Number(value || 0)
  return `${num > 0 ? '↑ +' : num < 0 ? '↓ ' : '→ '}${num.toFixed(1)}`
}

const deltaClass = (value) => {
  if (value === null || value === undefined) return 'c-gray'
  const num = Number(value)
  return num > 0 ? 'delta-up' : num < 0 ? 'delta-down' : 'delta-flat'
}

const scoreClass = (value) =>
  value >= 90 ? 'c-green' : value >= 80 ? 'c-blue' : value >= 70 ? 'c-yellow' : 'c-red'

watch(
  trend,
  () => {
    nextTick(() => renderChart())
  },
  { flush: 'post' },
)

onMounted(async () => {
  window.addEventListener('resize', onResize)
  try {
    await loadAgents()
    await loadTrend()
  } catch (e) {
    error.value = e.message
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  if (chart) {
    chart.dispose()
    chart = null
  }
})
</script>

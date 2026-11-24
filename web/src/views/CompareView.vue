<template>
  <div>
    <div class="page-header-bar">
      <div>
        <div class="page-title">版本对比</div>
        <div class="page-subtitle">对比两个批次的智能体测试结果，给出逐智能体变化与发布结论</div>
      </div>
      <button class="btn btn-outline" @click="loadCompare" :disabled="loading">刷新</button>
    </div>

    <div class="card">
      <div class="form-row">
        <div class="form-group" style="flex: 1; min-width: 240px; margin-bottom: 0">
          <label class="form-label">批次 A（旧版本）</label>
          <select class="form-control" v-model="runA">
            <option v-for="b in sortedBatches" :key="b.run_id" :value="b.run_id">
              {{ b.run_id }}（{{ b.model_display }} · {{ b.overall_score }} {{ b.rating }}）
            </option>
          </select>
        </div>
        <div class="compare-arrow">→</div>
        <div class="form-group" style="flex: 1; min-width: 240px; margin-bottom: 0">
          <label class="form-label">批次 B（新版本）</label>
          <select class="form-control" v-model="runB">
            <option v-for="b in sortedBatches" :key="b.run_id" :value="b.run_id">
              {{ b.run_id }}（{{ b.model_display }} · {{ b.overall_score }} {{ b.rating }}）
            </option>
          </select>
        </div>
        <button class="btn btn-primary" @click="loadCompare" :disabled="loading || !runA || !runB">
          对比
        </button>
      </div>
    </div>

    <div v-if="loading" class="state-box">加载中…</div>
    <div v-else-if="error" class="state-box error">{{ error }}</div>

    <template v-else-if="result">
      <div class="card">
        <div class="card-title">整体对比</div>
        <div class="compare-overall">
          <div class="compare-side">
            <div class="compare-label">{{ result.run_a.run_id }}</div>
            <div class="compare-num">{{ fmt(result.run_a.overall_score) }}</div>
            <div class="compare-sub">评级 {{ result.run_a.rating }}</div>
          </div>
          <div class="compare-delta" :class="deltaClass(result.overall_delta)">
            {{ deltaText(result.overall_delta) }}
          </div>
          <div class="compare-side">
            <div class="compare-label">{{ result.run_b.run_id }}</div>
            <div class="compare-num">{{ fmt(result.run_b.overall_score) }}</div>
            <div class="compare-sub">评级 {{ result.run_b.rating }}</div>
          </div>
        </div>
        <div class="decision-row">
          <span class="decision-badge" :class="decisionClass(result.decision)">{{ result.decision }}</span>
          <span v-if="result.guardrail_triggered" class="c-red">门禁已触发</span>
          <span v-else class="c-gray">门禁未触发</span>
        </div>
        <div class="compare-counts">
          <span class="c-green">提升 {{ summaryCounts.up }} 个</span>
          <span class="c-red">退化 {{ summaryCounts.down }} 个</span>
          <span class="c-gray">持平 {{ summaryCounts.flat }} 个</span>
        </div>
      </div>

      <div class="card">
        <div class="card-title">逐智能体对比</div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>智能体</th>
                <th>类别</th>
                <th>批次 A</th>
                <th>批次 B</th>
                <th>变化</th>
                <th>结论</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="agent in result.agents" :key="agent.agent_id">
                <td>
                  <div class="agent-name">{{ agent.name }}</div>
                  <div class="agent-sub">{{ agent.agent_id }}</div>
                </td>
                <td class="c-gray">{{ agent.category_display }}</td>
                <td>{{ fmt(agent.score_a) }}</td>
                <td>{{ fmt(agent.score_b) }}</td>
                <td :class="deltaClass(agent.delta)" style="font-weight: 700">
                  {{ deltaText(agent.delta) }}
                </td>
                <td :class="conclusionClass(agent.conclusion)">{{ agent.conclusion }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="hint">显著阈值按准确率类 2 分判断；门禁按指标配置的退化阈值判断。</div>
      </div>
    </template>

    <div v-else class="state-box">请选择两个批次进行对比。</div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { getBatches, getCompare } from '../api/report'

const route = useRoute()

const batches = ref([])
const runA = ref('')
const runB = ref('')
const result = ref(null)
const loading = ref(false)
const error = ref('')

const sortedBatches = computed(() =>
  [...batches.value].sort((a, b) =>
    `${a.test_date}${a.run_id}`.localeCompare(`${b.test_date}${b.run_id}`),
  ),
)

const summaryCounts = computed(() => {
  const counts = { up: 0, down: 0, flat: 0 }
  for (const agent of result.value?.agents || []) {
    if (agent.conclusion === '提升') counts.up += 1
    else if (agent.conclusion === '退化') counts.down += 1
    else counts.flat += 1
  }
  return counts
})

function initSelection() {
  const list = sortedBatches.value
  const queryA = String(route.query.a || '')
  const queryB = String(route.query.b || '')
  if (queryA && queryB && list.some((b) => b.run_id === queryA) && list.some((b) => b.run_id === queryB)) {
    runA.value = queryA
    runB.value = queryB
    return
  }
  // 默认优先选择最近两个“完整批次”，避免拿部分上传批次做对比
  const maxAgents = Math.max(...list.map((b) => b.agent_count || 0), 0)
  const complete = list.filter((b) => (b.agent_count || 0) === maxAgents)
  const preferred = complete.length >= 2 ? complete.slice(-2) : list
  if (preferred.length >= 2) {
    runA.value = preferred[0].run_id
    runB.value = preferred[preferred.length - 1].run_id
  } else if (preferred.length === 1) {
    runA.value = preferred[0].run_id
    runB.value = preferred[0].run_id
  }
}

async function loadBatches() {
  const res = await getBatches('')
  batches.value = res.data || []
  initSelection()
}

async function loadCompare() {
  if (!runA.value || !runB.value) return
  if (runA.value === runB.value) {
    error.value = '请选择两个不同的批次'
    result.value = null
    return
  }
  loading.value = true
  error.value = ''
  try {
    const res = await getCompare(runA.value, runB.value, '')
    result.value = res.data
  } catch (e) {
    result.value = null
    error.value = e.message
  } finally {
    loading.value = false
  }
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
  const num = Number(value || 0)
  return num > 0 ? 'delta-up' : num < 0 ? 'delta-down' : 'delta-flat'
}

const conclusionClass = (conclusion) =>
  conclusion === '提升' ? 'c-green' : conclusion === '退化' ? 'c-red' : 'c-gray'

const decisionClass = (decision) =>
  decision === '建议升级'
    ? 'decision-green'
    : decision === '谨慎升级'
      ? 'decision-yellow'
      : 'decision-red'

onMounted(async () => {
  try {
    await loadBatches()
    await loadCompare()
  } catch (e) {
    error.value = e.message
  }
})
</script>

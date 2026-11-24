<template>
  <div>
    <div class="page-header-bar">
      <div>
        <div class="page-title">批次报告</div>
        <div class="page-subtitle">按四类智能体展示综合评分、维度明细与性能数据</div>
      </div>
      <div class="actions">
        <router-link class="btn btn-outline" :to="{ path: '/compare' }">🔄 版本对比</router-link>
        <router-link class="btn btn-outline" to="/home">← 首页</router-link>
      </div>
    </div>

    <div class="card">
      <div class="form-row">
        <div class="form-group" style="min-width: 300px; margin-bottom: 0">
          <label class="form-label">选择批次</label>
          <select v-model="selectedRunId" class="form-control" @change="openRun(selectedRunId)">
            <option v-if="!batches.length" value="">暂无可用批次</option>
            <option v-for="b in batches" :key="b.run_id" :value="b.run_id">
              {{ b.run_id }}（{{ b.model_display }} · {{ fmt(b.overall_score) }} {{ b.rating }}）
            </option>
          </select>
        </div>
        <div class="form-group" style="min-width: 240px; margin-bottom: 0">
          <label class="form-label">批次 ID</label>
          <input
            v-model="runIdInput"
            class="form-control"
            placeholder="v190_20261118"
            @keyup.enter="openRun(runIdInput)"
          />
        </div>
        <div class="actions">
          <button class="btn btn-primary" :disabled="loading" @click="openRun(runIdInput)">
            查看
          </button>
        </div>
      </div>
    </div>

    <div v-if="loading" class="state-box">加载中…</div>
    <div v-else-if="error" class="state-box error">{{ error }}</div>

    <template v-else-if="report">
      <div class="model-banner">
        <span class="label">来源模型</span>
        <span class="value">{{ report.model_display }}</span>
        <span class="banner-divider"></span>
        <span class="label">批次</span>
        <span class="value small">{{ report.run_id }}</span>
        <span class="banner-divider"></span>
        <span class="label">测试日期</span>
        <span class="value small">{{ report.test_date }}</span>
      </div>

      <div class="stat-grid">
        <div class="stat-card purple">
          <div class="num">{{ fmt(report.overall.score) }}</div>
          <div class="label">整体综合分</div>
        </div>
        <div class="stat-card green">
          <div class="num">{{ report.overall.rating }}</div>
          <div class="label">整体评级</div>
        </div>
        <div class="stat-card blue">
          <div class="num">{{ totalSamples.toLocaleString() }}</div>
          <div class="label">总样本数</div>
        </div>
        <div class="stat-card orange">
          <div class="num">{{ report.agent_count }}</div>
          <div class="label">参测智能体</div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">
          📐 综合分与评级说明
          <button class="btn-link" @click="showExplain = !showExplain">
            {{ showExplain ? '收起' : '展开' }}
          </button>
        </div>
        <div v-if="showExplain" class="rating-explain">
          <div><strong>单个智能体：</strong>综合分 =（准确性 × 准确性权重 + 稳定性 × 稳定性权重 + 格式合规 × 格式合规权重）÷ 权重总和；性能指标只展示不计分。</div>
          <div><strong>平台整体：</strong>类内智能体取均值，四类等权再取均值。本批次各类均值为
            <strong>{{ categoryMeansText }}</strong>，整体综合分 <strong>{{ fmt(report.overall.score) }}</strong>。
          </div>
          <div><strong>评级规则：</strong>{{ ratingRulesText }} 当前评级 <strong>{{ report.overall.rating }}</strong>。</div>
          <div class="hint">分类权重与评级规则来自 {{ scoringConfigLabel }}。</div>
        </div>
      </div>

      <div v-for="group in categoryGroups" :key="group.key" class="card report-category-card">
        <div class="type-header" :class="group.key">
          {{ group.icon }} {{ group.label }}（{{ group.agents.length }} 个）
          <span class="type-header-weights">权重：{{ weightsText(group.key) }}</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr v-if="group.key === 'detect'">
                <th>智能体</th>
                <th>黑样本准确率</th>
                <th>白样本准确率</th>
                <th>准确性 F1</th>
                <th>稳定性</th>
                <th>格式合规</th>
                <th>综合分</th>
                <th>评级</th>
                <th>失败样本</th>
                <th>详情</th>
              </tr>
              <tr v-else>
                <th>智能体</th>
                <th>准确性</th>
                <th>稳定性</th>
                <th>格式合规</th>
                <th>综合分</th>
                <th>评级</th>
                <th>失败样本</th>
                <th>详情</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="agent in group.agents" :key="agent.agent_id">
                <tr
                  @click="toggle(agent.agent_id)"
                  :class="{ 'row-active': expanded === agent.agent_id }"
                >
                  <td>
                    <div class="agent-name">
                      {{ agent.name }}（样本数：{{ agent.total_samples }}）
                      <span class="c-gray">{{ expanded === agent.agent_id ? '▴' : '▾' }}</span>
                    </div>
                    <div class="agent-sub">{{ agent.agent_id }}</div>
                  </td>

                  <template v-if="group.key === 'detect'">
                    <td :class="scoreClass(agent.f1?.black_accuracy * 100)">
                      {{ pct(agent.f1?.black_accuracy) }}
                    </td>
                    <td :class="scoreClass(agent.f1?.white_accuracy * 100)">
                      {{ pct(agent.f1?.white_accuracy) }}
                    </td>
                    <td :class="scoreClass(agent.f1?.f1_score * 100)" style="font-weight: 700">
                      {{ fmtF1(agent.f1?.f1_score) }}
                    </td>
                    <td :class="scoreClass(dimValue(agent, 'reliability'))" style="font-weight: 700">
                      {{ fmtDim(dimValue(agent, 'reliability')) }}
                    </td>
                    <td :class="scoreClass(dimValue(agent, 'content_quality'))" style="font-weight: 700">
                      {{ fmtDim(dimValue(agent, 'content_quality')) }}
                    </td>
                  </template>
                  <template v-else>
                    <td :class="scoreClass(dimValue(agent, 'accuracy'))" style="font-weight: 700">
                      {{ fmtDim(dimValue(agent, 'accuracy')) }}
                    </td>
                    <td :class="scoreClass(dimValue(agent, 'reliability'))" style="font-weight: 700">
                      {{ fmtDim(dimValue(agent, 'reliability')) }}
                    </td>
                    <td :class="scoreClass(dimValue(agent, 'content_quality'))" style="font-weight: 700">
                      {{ fmtDim(dimValue(agent, 'content_quality')) }}
                    </td>
                  </template>

                  <td :class="scoreClass(agent.agent_score)" style="font-weight: 700">
                    {{ fmt(agent.agent_score) }}
                  </td>
                  <td><span class="badge" :class="'badge-' + agent.rating">{{ agent.rating }}</span></td>
                  <td :class="agent.failed_count ? 'c-red' : 'c-gray'">{{ agent.failed_count || 0 }}</td>
                  <td>
                    <router-link
                      class="link"
                      :to="`/samples/${encodeURIComponent(report.run_id)}/${encodeURIComponent(agent.agent_id)}`"
                      @click.stop
                    >
                      查看
                    </router-link>
                  </td>
                </tr>

                <tr v-if="expanded === agent.agent_id" class="detail-row">
                  <td :colspan="group.key === 'detect' ? 10 : 8">
                    <div class="detail-panel">
                      <div class="detail-block">
                        <div class="detail-title">各维度分值</div>
                        <table class="mini-table">
                          <thead>
                            <tr>
                              <th>维度</th>
                              <th>分值</th>
                              <th>权重</th>
                              <th>指标明细</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr v-for="dim in dimensionOrder" :key="dim">
                              <td>{{ dimLabel(dim) }}</td>
                              <td :class="scoreClass(dimValue(agent, dim))" class="strong">
                                {{ fmtDim(dimValue(agent, dim)) }}
                              </td>
                              <td>{{ weightOf(group.key, dim) }}</td>
                              <td>{{ metricNames(agent, dim) }}</td>
                            </tr>
                          </tbody>
                        </table>
                      </div>

                      <div class="detail-block">
                        <div class="detail-title">指标明细</div>
                        <div v-for="(metrics, dim) in agent.metric_details" :key="dim" class="metric-detail-group">
                          <div class="metric-detail-dim">{{ dimLabel(dim) }}</div>
                          <div v-for="(metric, key) in metrics" :key="key" class="kv">
                            <span>{{ metric.name_cn || key }}（{{ metric.type }}）</span>
                            <strong>{{ formatRaw(metric.raw_value) }} / {{ fmtDim(metric.score) }}</strong>
                          </div>
                        </div>
                        <div v-if="!Object.keys(agent.metric_details || {}).length" class="c-gray">无指标明细</div>
                      </div>

                      <div class="detail-block">
                        <div class="detail-title">样本与性能</div>
                        <div class="kv">
                          <span>总 / 有效样本</span>
                          <strong>{{ agent.total_samples }} / {{ agent.valid_samples }}</strong>
                        </div>
                        <div class="kv">
                          <span>失败 / 失效样本</span>
                          <strong>
                            <span class="c-red">{{ agent.failed_count || 0 }}</span> /
                            <span class="c-yellow">{{ agent.invalid_count || 0 }}</span>
                          </strong>
                        </div>
                        <div v-for="(value, key) in agent.performance" :key="key" class="kv">
                          <span>{{ performanceLabel(key) }}</span>
                          <strong>{{ formatRaw(value) }}</strong>
                        </div>
                        <div v-if="agent.f1 && agent.f1.tp !== undefined" class="kv">
                          <span>TP / FN / FP / TN</span>
                          <strong>{{ agent.f1.tp }} / {{ agent.f1.fn }} / {{ agent.f1.fp }} / {{ agent.f1.tn }}</strong>
                        </div>
                        <router-link
                          class="link"
                          :to="`/samples/${encodeURIComponent(report.run_id)}/${encodeURIComponent(agent.agent_id)}`"
                        >
                          查看样本测试详情 →
                        </router-link>
                      </div>

                      <div class="detail-block detail-block-wide">
                        <div class="detail-title">上传记录（只读）</div>
                        <div v-if="uploadState(agent.agent_id).loading" class="c-gray">加载中…</div>
                        <div v-else-if="uploadState(agent.agent_id).error" class="c-red">
                          {{ uploadState(agent.agent_id).error }}
                        </div>
                        <div v-else-if="!uploadState(agent.agent_id).items.length" class="c-gray">
                          暂无上传记录
                        </div>
                        <table v-else class="mini-table">
                          <thead>
                            <tr>
                              <th>时间</th>
                              <th>文件</th>
                              <th>样本数</th>
                              <th>状态</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr
                              v-for="item in uploadState(agent.agent_id).items"
                              :key="item.upload_id"
                              :class="{ 'row-deleted': item.is_deleted }"
                            >
                              <td>{{ item.uploaded_at || '—' }}</td>
                              <td>
                                {{
                                  item.file_name ||
                                  (item.payload_hash ? item.payload_hash.slice(0, 12) : '—')
                                }}
                              </td>
                              <td>{{ item.total_samples ?? '—' }}</td>
                              <td>
                                <span v-if="item.is_deleted" class="c-gray">已删除</span>
                                <span v-else class="c-green">成功</span>
                              </td>
                            </tr>
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-title">⏱️ 各智能体性能指标</div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>智能体</th>
                <th>首包响应时间</th>
                <th>平均响应时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="agent in report.agents" :key="'perf-' + agent.agent_id">
                <td class="agent-name">{{ agent.name }}</td>
                <td :class="agent.performance?.first_packet_time ? 'c-green' : 'c-gray'">
                  {{ formatSeconds(agent.performance?.first_packet_time) }}
                </td>
                <td :class="agent.performance?.avg_response_time ? 'c-green' : 'c-gray'">
                  {{ formatSeconds(agent.performance?.avg_response_time) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <div v-else class="state-box">
      还没有批次数据，<router-link class="link" to="/upload">去上传报告 JSON →</router-link>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getBatchReport, getBatches, getScoringConfig, getUploads } from '../api/report'
import {
  CATEGORY_META,
  CATEGORY_ORDER,
  formatRatingRules,
  formatWeights,
  weightsFor,
} from '../config/scoring'

const route = useRoute()
const router = useRouter()

const dimensionOrder = ['accuracy', 'reliability', 'content_quality', 'performance']

const batches = ref([])
const selectedRunId = ref('')
const runIdInput = ref('')
const report = ref(null)
const scoringConfig = ref(null)
const loading = ref(false)
const error = ref('')
const expanded = ref('')
const showExplain = ref(false)
const uploadRecords = ref({})

const categoryGroups = computed(() => {
  if (!report.value) return []
  return CATEGORY_ORDER.map((key) => ({
    key,
    ...CATEGORY_META[key],
    agents: (report.value.agents || []).filter((a) => a.category === key),
  })).filter((group) => group.agents.length)
})

const totalSamples = computed(() =>
  (report.value?.agents || []).reduce((sum, a) => sum + (a.total_samples || 0), 0),
)

const categoryMeansText = computed(() => {
  const means = report.value?.overall?.category_means || {}
  return CATEGORY_ORDER.filter((key) => means[key] !== undefined)
    .map((key) => `${CATEGORY_META[key].label} ${fmt(means[key])}`)
    .join(' + ')
})

const ratingRulesText = computed(() =>
  formatRatingRules(scoringConfig.value?.rating_rules),
)

const scoringConfigLabel = computed(() =>
  scoringConfig.value
    ? `GET /scoring-config（v${scoringConfig.value.version}）`
    : '本地默认值（配置接口不可用）',
)

function openRun(runId) {
  const target = String(runId || '').trim()
  if (!target) return
  router.push(`/report/${encodeURIComponent(target)}`)
  loadReport(target)
}

async function loadReport(runId) {
  loading.value = true
  error.value = ''
  uploadRecords.value = {}
  try {
    const res = await getBatchReport(runId, '')
    report.value = res.data
    selectedRunId.value = res.data.run_id
    runIdInput.value = res.data.run_id
  } catch (e) {
    report.value = null
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function loadBatches() {
  const res = await getBatches('')
  batches.value = res.data || []
}

async function loadScoringConfig() {
  try {
    const res = await getScoringConfig()
    scoringConfig.value = res.data || null
  } catch (e) {
    scoringConfig.value = null
  }
}

function toggle(agentId) {
  if (expanded.value === agentId) {
    expanded.value = ''
    return
  }
  expanded.value = agentId
  ensureUploadRecords(agentId)
}

function uploadState(agentId) {
  return uploadRecords.value[agentId] || { loading: false, loaded: false, error: '', items: [] }
}

async function ensureUploadRecords(agentId) {
  const existing = uploadRecords.value[agentId]
  if (existing?.loaded || existing?.loading) return
  const state = { loading: true, loaded: false, error: '', items: [] }
  uploadRecords.value = { ...uploadRecords.value, [agentId]: state }
  try {
    const res = await getUploads({
      run_id: report.value.run_id,
      agent_id: agentId,
      limit: 50,
    })
    state.items = res.data.items || []
    state.loaded = true
  } catch (e) {
    state.error = e.message
  } finally {
    state.loading = false
    uploadRecords.value = { ...uploadRecords.value, [agentId]: { ...state } }
  }
}

function dimValue(agent, dim) {
  const value = agent.dimension_scores?.[dim]
  return value === undefined || value === null ? null : Number(value)
}

function fmt(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Number(value).toFixed(1)
}

function fmtDim(value) {
  return value === null || value === undefined ? '—' : Number(value).toFixed(1)
}

function fmtF1(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Number(value).toFixed(3)
}

function pct(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return `${(Number(value) * 100).toFixed(2)}%`
}

function formatRaw(value) {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number') return Number(value).toFixed(2)
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function formatSeconds(value) {
  if (value === null || value === undefined || value === '') return '—'
  return `${Number(value).toFixed(2)}s`
}

function scoreClass(score) {
  if (score === null || score === undefined || Number.isNaN(Number(score))) return 'c-gray'
  const n = Number(score)
  if (n >= 90) return 'c-green'
  if (n >= 80) return 'c-blue'
  if (n >= 70) return 'c-yellow'
  return 'c-red'
}

function dimLabel(dim) {
  return (
    {
      accuracy: '准确性',
      reliability: '稳定性',
      content_quality: '格式合规',
      performance: '性能',
    }[dim] || dim
  )
}

function performanceLabel(key) {
  return (
    {
      first_packet_time: '首包响应时间',
      avg_response_time: '平均响应时间',
    }[key] || key
  )
}

function weightOf(category, dim) {
  const weight = weightsFor(scoringConfig.value, category)[dim]
  return weight === undefined ? '—' : `${weight}%`
}

function weightsText(category) {
  return formatWeights(weightsFor(scoringConfig.value, category))
}

function metricNames(agent, dim) {
  const metrics = agent.metric_details?.[dim]
  if (!metrics) return '—'
  return Object.values(metrics)
    .map((m) => m.name_cn || m.key)
    .join('、')
}

onMounted(async () => {
  try {
    await Promise.all([loadBatches(), loadScoringConfig()])
    const maxAgents = Math.max(...batches.value.map((b) => b.agent_count || 0), 0)
    const complete = batches.value
      .filter((b) => (b.agent_count || 0) === maxAgents)
      .sort((a, b) => `${b.test_date}${b.run_id}`.localeCompare(`${a.test_date}${a.run_id}`))
    const runId = String(
      route.params.runId || complete[0]?.run_id || batches.value[0]?.run_id || '',
    )
    if (runId) await loadReport(runId)
  } catch (e) {
    error.value = e.message
  }
})
</script>

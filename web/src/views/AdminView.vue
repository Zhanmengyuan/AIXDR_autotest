<template>
  <div>
    <div class="page-header-bar">
      <div>
        <div class="page-title">智能体管理</div>
        <div class="page-subtitle">按 config/agents/*.yaml 同步的智能体与指标配置（第一版只读）</div>
      </div>
      <button class="btn btn-outline" @click="loadAgents" :disabled="loading">刷新</button>
    </div>

    <div v-if="loading" class="state-box">加载中…</div>
    <div v-else-if="error" class="state-box error">{{ error }}</div>

    <template v-else>
      <div v-for="group in groupedAgents" :key="group.key" class="card report-category-card">
        <div class="type-header" :class="group.key">
          {{ group.icon }} {{ group.label }}（{{ group.agents.length }} 个）
          <span class="type-header-weights">{{ weightsText(group.key) }}</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>智能体</th>
                <th>agent_id</th>
                <th>准确性指标</th>
                <th>稳定性指标</th>
                <th>格式合规指标</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="agent in group.agents"
                :key="agent.agent_id"
                @click="selectedAgentId = agent.agent_id"
                :class="{ 'row-active': selectedAgentId === agent.agent_id }"
              >
                <td class="agent-name">{{ agent.name }}</td>
                <td class="c-gray">{{ agent.agent_id }}</td>
                <td>{{ metricNames(agent, 'accuracy') }}</td>
                <td>{{ metricNames(agent, 'reliability') }}</td>
                <td>{{ metricNames(agent, 'content_quality') }}</td>
                <td>
                  <span class="link">查看配置 →</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="selectedAgent" class="card">
        <div class="card-title">⚙️ {{ selectedAgent.name }} · 指标配置</div>
        <div class="agent-meta">
          <div><span class="meta-label">agent_id</span><strong>{{ selectedAgent.agent_id }}</strong></div>
          <div><span class="meta-label">分类</span><strong>{{ selectedAgent.category_display }}</strong></div>
          <div><span class="meta-label">配置版本</span><strong>v{{ selectedAgent.agent_config_version }}</strong></div>
          <div><span class="meta-label">状态</span><strong>{{ selectedAgent.status }}</strong></div>
          <div class="meta-wide">
            <span class="meta-label">描述</span><strong>{{ selectedAgent.description || '—' }}</strong>
          </div>
        </div>

        <div class="table-wrap" style="margin-top: 16px">
          <table class="metric-table">
            <thead>
              <tr>
                <th>指标</th>
                <th>key</th>
                <th>维度</th>
                <th>类型</th>
                <th>阈值</th>
                <th>必填字段</th>
                <th>子权重</th>
                <th>门禁</th>
                <th>退化阈值</th>
                <th>来源</th>
                <th>启用</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="metric in selectedAgent.metric_configs" :key="metric.key">
                <td class="agent-name">{{ metric.name_cn }}</td>
                <td class="c-gray">{{ metric.key }}</td>
                <td>{{ dimLabel(metric.dimension) }}</td>
                <td><span class="type-chip">{{ metric.type }}</span></td>
                <td class="c-gray">{{ formatThresholds(metric.thresholds) }}</td>
                <td class="c-gray">{{ (metric.required_fields || []).join(', ') || '—' }}</td>
                <td class="c-gray">{{ fmtWeight(metric.sub_weight) }}</td>
                <td :class="metric.is_guardrail ? 'c-red' : 'c-gray'">
                  {{ metric.is_guardrail ? '是' : '否' }}
                </td>
                <td class="c-gray">{{ metric.regression_threshold ?? '—' }}</td>
                <td><span class="source-chip">{{ sourceLabel(metric.source) }}</span></td>
                <td :class="metric.enabled ? 'c-green' : 'c-gray'">{{ metric.enabled ? '是' : '否' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="hint">
          说明：sub_weight 当前未参与算分（页面标注为预留）；score_based 目前按满分 100 归一化；
          查询类/问答类指标多为 external_upload，由团队上传汇总值。
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { getAgents, getScoringConfig } from '../api/report'
import {
  CATEGORY_META,
  CATEGORY_ORDER,
  formatWeights,
  weightsFor,
} from '../config/scoring'

const agents = ref([])
const scoringConfig = ref(null)
const selectedAgentId = ref('')
const loading = ref(false)
const error = ref('')

const CATEGORY_GROUPS = CATEGORY_ORDER.map((key) => ({
  key,
  ...CATEGORY_META[key],
}))

const groupedAgents = computed(() =>
  CATEGORY_GROUPS.map((meta) => ({
    ...meta,
    agents: agents.value.filter((agent) => agent.category === meta.key),
  })).filter((group) => group.agents.length),
)

const selectedAgent = computed(() =>
  agents.value.find((agent) => agent.agent_id === selectedAgentId.value),
)

const DIMENSION_LABELS = {
  accuracy: '准确性',
  reliability: '稳定性',
  content_quality: '格式合规',
  performance: '性能',
}

const SOURCE_LABELS = {
  framework_f1: '框架 F1',
  framework_llm_audit: '框架 LLM 审查',
  framework_stability: '框架稳定性',
  framework_pull: '框架 Pull 计算',
  external_upload: '团队上传',
}

const dimLabel = (dim) => DIMENSION_LABELS[dim] || dim
const sourceLabel = (source) => SOURCE_LABELS[source] || source || '—'
const fmtWeight = (value) =>
  value === null || value === undefined ? '—' : Number(value).toFixed(0)

function metricNames(agent, dim) {
  const names = (agent.metric_configs || [])
    .filter((metric) => metric.dimension === dim)
    .map((metric) => metric.name_cn || metric.key)
  return names.length ? names.join('、') : '—'
}

function weightsText(category) {
  return formatWeights(weightsFor(scoringConfig.value, category))
}

function formatThresholds(thresholds) {
  if (!thresholds || !Object.keys(thresholds).length) return '—'
  return Object.entries(thresholds)
    .map(([key, value]) => `${key}=${value}`)
    .join(', ')
}

async function loadAgents() {
  loading.value = true
  error.value = ''
  try {
    const [agentsRes, configRes] = await Promise.all([
      getAgents(''),
      getScoringConfig().catch(() => null),
    ])
    agents.value = agentsRes.data || []
    scoringConfig.value = configRes?.data || null
    if (!selectedAgentId.value && agents.value.length) {
      selectedAgentId.value = agents.value[0].agent_id
    }
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

onMounted(loadAgents)
</script>

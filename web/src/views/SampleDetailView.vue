<template>
  <div>
    <div class="page-header-bar">
      <div>
        <div class="page-title">{{ detail?.name || '样本测试详情' }}</div>
        <div class="page-subtitle">
          批次：{{ runId }} · 模型：{{ detail?.model_display || '—' }} ·
          类型：{{ detail?.category_display || '—' }} · agent_id：{{ agentId }}
        </div>
      </div>
      <div class="actions">
        <router-link class="btn btn-outline" :to="`/report/${encodeURIComponent(runId)}`">
          ← 返回批次报告
        </router-link>
      </div>
    </div>

    <div v-if="loading" class="state-box">加载中…</div>
    <div v-else-if="error" class="state-box error">{{ error }}</div>

    <template v-else-if="detail">
      <div class="stat-grid">
        <div class="stat-card purple">
          <div class="num">{{ (detail.total_samples || 0).toLocaleString() }}</div>
          <div class="label">测试样本总数</div>
        </div>
        <div class="stat-card green">
          <div class="num">{{ (detail.valid_samples || 0).toLocaleString() }}</div>
          <div class="label">有效样本数 · {{ validRate }}%</div>
        </div>
        <div class="stat-card orange">
          <div class="num">{{ detail.failed_count || 0 }}</div>
          <div class="label">失败样本数（AI 调用失败）</div>
        </div>
        <div class="stat-card blue">
          <div class="num">{{ detail.invalid_count || 0 }}</div>
          <div class="label">失效样本数（业务数据不存在）</div>
        </div>
      </div>

      <div class="card">
        <div class="tabs">
          <button class="tab" :class="{ active: activeTab === 'failed' }" @click="activeTab = 'failed'">
            失败样本（{{ detail.failed_count || 0 }}）
          </button>
          <button class="tab" :class="{ active: activeTab === 'invalid' }" @click="activeTab = 'invalid'">
            失效样本（{{ detail.invalid_count || 0 }}）
          </button>
        </div>

        <template v-if="activeSamples.length">
          <div class="card-title" style="margin-top: 16px">📉 原因分布</div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>原因</th>
                  <th>样本数</th>
                  <th>占比</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in reasonDistribution" :key="item.reason">
                  <td>{{ item.reason }}</td>
                  <td class="c-red strong">{{ item.count }}</td>
                  <td>{{ item.ratio }}%</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="card-title" style="margin-top: 24px">📋 样本明细</div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>样本编号</th>
                  <th>样本摘要</th>
                  <th>原因</th>
                  <th>失败详情</th>
                  <th>重试次数</th>
                  <th>原始记录</th>
                </tr>
              </thead>
              <tbody>
                <template v-for="sample in activeSamples" :key="sample.sample_id">
                  <tr>
                    <td class="agent-name">{{ sample.sample_id }}</td>
                    <td>{{ sample.summary || sample.truth || '—' }}</td>
                    <td>{{ sample.reason || '—' }}</td>
                    <td>{{ sample.detail || sample.error || '—' }}</td>
                    <td>{{ sample.retry_count ?? '—' }}</td>
                    <td>
                      <button
                        v-if="rawTextOf(sample)"
                        class="btn-link"
                        @click="toggleRaw(sample.sample_id)"
                      >
                        {{ expanded.has(sample.sample_id) ? '收起' : '查看' }}
                      </button>
                      <span v-else class="c-gray">—</span>
                    </td>
                  </tr>
                  <tr v-if="expanded.has(sample.sample_id)" class="detail-row">
                    <td colspan="6">
                      <pre class="raw-text">{{ rawTextOf(sample) }}</pre>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
        </template>
        <div v-else class="state-box">
          {{ activeTab === 'failed' ? '暂无失败样本' : '暂无失效样本' }}
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { getAgentDetail } from '../api/report'

const route = useRoute()
const runId = String(route.params.runId || '')
const agentId = String(route.params.agentId || '')

const detail = ref(null)
const loading = ref(false)
const error = ref('')
const activeTab = ref('failed')
const expanded = ref(new Set())

const activeSamples = computed(() => {
  if (!detail.value) return []
  return activeTab.value === 'failed'
    ? detail.value.failed_samples || []
    : detail.value.invalid_samples || []
})

const validRate = computed(() => {
  const total = Number(detail.value?.total_samples || 0)
  if (!total) return 0
  return Math.round((Number(detail.value?.valid_samples || 0) / total) * 1000) / 10
})

const reasonDistribution = computed(() => {
  const map = new Map()
  for (const sample of activeSamples.value) {
    const reason = sample.reason || '未知原因'
    map.set(reason, (map.get(reason) || 0) + 1)
  }
  const total = activeSamples.value.length || 1
  return [...map.entries()]
    .map(([reason, count]) => ({
      reason,
      count,
      ratio: Math.round((count / total) * 1000) / 10,
    }))
    .sort((a, b) => b.count - a.count)
})

function rawTextOf(sample) {
  return sample.raw_text || sample.full_text || ''
}

function toggleRaw(sampleId) {
  const next = new Set(expanded.value)
  if (next.has(sampleId)) next.delete(sampleId)
  else next.add(sampleId)
  expanded.value = next
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await getAgentDetail(runId, agentId)
    detail.value = res.data
    if (!detail.value.failed_count && detail.value.invalid_count) {
      activeTab.value = 'invalid'
    }
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

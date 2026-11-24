<template>
  <div>
    <div class="page-header-bar">
      <div>
        <div class="page-title">上传记录</div>
        <div class="page-subtitle">查看当前批次上传进度和历史上传记录</div>
      </div>
      <router-link class="btn btn-primary" to="/upload">+ 上传测试数据</router-link>
    </div>

    <div class="card">
      <div class="filter-bar">
        <div class="form-group">
          <label class="form-label">批次（必选）</label>
          <select v-model="selectedRunId" class="form-control">
            <option v-if="!batches.length" value="">暂无批次</option>
            <option v-for="b in batches" :key="b.run_id" :value="b.run_id">
              {{ b.run_id }}（{{ b.model_display }}）
            </option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">智能体（可选）</label>
          <select v-model="selectedAgentId" class="form-control">
            <option value="">全部智能体</option>
            <option v-for="a in agents" :key="a.agent_id" :value="a.agent_id">
              {{ a.name }}（{{ a.agent_id }}）
            </option>
          </select>
        </div>
        <div class="filter-actions">
          <button class="btn btn-primary" :disabled="!selectedRunId || loading" @click="queryAll">
            查询
          </button>
        </div>
      </div>
    </div>

    <div v-if="loading" class="state-box">加载中…</div>
    <div v-else-if="error" class="state-box error">{{ error }}</div>

    <template v-else-if="status">
      <div class="model-banner">
        <span class="label">当前批次</span>
        <span class="value small">{{ selectedRunId }}</span>
        <span class="banner-divider"></span>
        <span class="label">模型</span>
        <span class="value">{{ currentBatch?.model_display || '—' }}</span>
      </div>

      <div class="stat-grid">
        <div class="stat-card green">
          <div class="num">{{ uploadedCount }}</div>
          <div class="label">已上传</div>
        </div>
        <div class="stat-card orange">
          <div class="num">{{ pendingCount }}</div>
          <div class="label">待上传</div>
        </div>
        <div class="stat-card purple">
          <div class="num">{{ displayRows.length }}</div>
          <div class="label">总智能体</div>
        </div>
        <div class="stat-card blue">
          <div class="num">{{ progress }}%</div>
          <div class="label">上传进度</div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">📋 当前批次上传情况</div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>智能体</th>
                <th>状态</th>
                <th>模型</th>
                <th>上传时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in displayRows" :key="row.agent_id">
                <td>
                  <div class="agent-name">{{ agentName(row.agent_id) }}</div>
                  <div class="agent-sub">{{ row.agent_id }}</div>
                </td>
                <td>
                  <span v-if="row.status === 'uploaded'" class="c-green strong">✅ 已上传</span>
                  <span v-else class="c-yellow strong">⏳ 待上传</span>
                </td>
                <td>{{ currentBatch?.model_display || '—' }}</td>
                <td class="c-gray">{{ row.uploaded_at || '—' }}</td>
                <td>
                  <router-link
                    v-if="row.status === 'uploaded'"
                    class="link"
                    :to="`/report/${encodeURIComponent(selectedRunId)}`"
                  >
                    查看报告 →
                  </router-link>
                  <span v-else class="c-gray">—</span>
                </td>
              </tr>
              <tr v-if="!displayRows.length">
                <td colspan="5" class="c-gray" style="text-align: center; padding: 20px">
                  没有符合条件的智能体
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-title">
          📜 历史上传记录
          <label class="history-all-toggle">
            <input v-model="historyAll" type="checkbox" @change="loadHistory(true)" />
            全部批次
          </label>
        </div>

        <div v-if="historyLoading && !historyItems.length" class="state-box">加载中…</div>
        <div v-else-if="historyError" class="state-box error">{{ historyError }}</div>

        <template v-else>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>智能体</th>
                  <th>批次</th>
                  <th>模型</th>
                  <th>文件</th>
                  <th>样本数</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="item in historyItems"
                  :key="item.upload_id"
                  :class="{ 'row-deleted': item.is_deleted }"
                >
                  <td class="c-gray">{{ item.uploaded_at || '—' }}</td>
                  <td class="agent-name">{{ item.agent_name }}</td>
                  <td>{{ item.run_id }}</td>
                  <td>{{ item.model_display }}</td>
                  <td class="c-gray">
                    {{ item.file_name || (item.payload_hash ? item.payload_hash.slice(0, 12) : '—') }}
                  </td>
                  <td>{{ item.total_samples ?? '—' }}</td>
                  <td>
                    <span v-if="item.is_deleted" class="c-gray">已删除</span>
                    <span v-else class="c-green">✅ 成功</span>
                  </td>
                  <td>
                    <button
                      v-if="!item.is_deleted"
                      class="btn-link c-red"
                      :disabled="deletingId === item.upload_id"
                      @click="deleteRow(item)"
                    >
                      {{ deletingId === item.upload_id ? '删除中…' : '删除' }}
                    </button>
                    <span v-else class="c-gray">{{ item.deleted_at || '—' }}</span>
                  </td>
                </tr>
                <tr v-if="!historyItems.length">
                  <td colspan="8" class="c-gray" style="text-align: center; padding: 20px">
                    暂无上传记录
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="history-footer">
            <span class="c-gray">
              共 {{ historyTotal }} 条，已显示 {{ historyItems.length }} 条
            </span>
            <button
              v-if="historyItems.length < historyTotal"
              class="btn btn-outline"
              :disabled="historyLoading"
              @click="loadHistory(false)"
            >
              {{ historyLoading ? '加载中…' : '加载更多' }}
            </button>
          </div>
        </template>

        <div class="hint">仅展示成功上传；勾选“全部批次”可跨批次查看。</div>
      </div>
    </template>

    <div v-else class="state-box">请选择批次后查询。</div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { deleteUpload, getAgents, getBatches, getBatchStatus, getUploads } from '../api/report'

const route = useRoute()
const batches = ref([])
const agents = ref([])
const selectedRunId = ref('')
const selectedAgentId = ref('')
const status = ref(null)
const loading = ref(false)
const error = ref('')
const historyItems = ref([])
const historyTotal = ref(0)
const historyLoading = ref(false)
const historyError = ref('')
const historyAll = ref(false)
const deletingId = ref(null)
const HISTORY_PAGE_SIZE = 50

const currentBatch = computed(() => batches.value.find((b) => b.run_id === selectedRunId.value))

const displayRows = computed(() => {
  const rows = status.value?.agents || []
  if (!selectedAgentId.value) return rows
  return rows.filter((row) => row.agent_id === selectedAgentId.value)
})

const uploadedRows = computed(() =>
  displayRows.value.filter((row) => row.status === 'uploaded'),
)

const uploadedCount = computed(() => uploadedRows.value.length)
const pendingCount = computed(
  () => displayRows.value.filter((row) => row.status !== 'uploaded').length,
)
const progress = computed(() => {
  if (!displayRows.value.length) return 0
  return Math.round((uploadedCount.value / displayRows.value.length) * 1000) / 10
})

function agentName(agentId) {
  const agent = agents.value.find((a) => a.agent_id === agentId)
  return agent?.name || agentId
}

async function loadMeta() {
  loading.value = true
  error.value = ''
  try {
    const [batchesRes, agentsRes] = await Promise.all([getBatches(''), getAgents('')])
    batches.value = batchesRes.data || []
    agents.value = agentsRes.data || []

    const queryRunId = String(route.query.run_id || '')
    const queryAgentId = String(route.query.agent_id || '')
    if (queryRunId && batches.value.some((b) => b.run_id === queryRunId)) {
      selectedRunId.value = queryRunId
    } else if (batches.value.length) {
      selectedRunId.value = batches.value[0].run_id
    }
    if (queryAgentId) selectedAgentId.value = queryAgentId

    if (selectedRunId.value) await loadStatus()
    await loadHistory(true)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function queryAll() {
  await loadStatus()
  await loadHistory(true)
}

async function loadStatus() {
  if (!selectedRunId.value) return
  loading.value = true
  error.value = ''
  try {
    const res = await getBatchStatus(selectedRunId.value)
    status.value = res
  } catch (e) {
    status.value = null
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function loadHistory(reset = true) {
  if (reset) {
    historyItems.value = []
    historyTotal.value = 0
  }
  const params = {
    limit: HISTORY_PAGE_SIZE,
    offset: reset ? 0 : historyItems.value.length,
  }
  if (!historyAll.value && selectedRunId.value) params.run_id = selectedRunId.value
  if (selectedAgentId.value) params.agent_id = selectedAgentId.value

  historyLoading.value = true
  historyError.value = ''
  try {
    const res = await getUploads(params)
    const data = res.data || {}
    const items = data.items || []
    historyItems.value = reset ? items : [...historyItems.value, ...items]
    historyTotal.value = data.total ?? items.length
  } catch (e) {
    historyError.value = e.message
  } finally {
    historyLoading.value = false
  }
}

async function deleteRow(item) {
  const confirmed = window.confirm(
    `确认删除这次上传？\n${item.agent_name} · ${item.run_id}\n删除后将按剩余有效上传重新计算聚合分数。`,
  )
  if (!confirmed) return
  deletingId.value = item.upload_id
  try {
    await deleteUpload(item.upload_id)
    await loadStatus()
    await loadHistory(true)
  } catch (e) {
    historyError.value = e.message
  } finally {
    deletingId.value = null
  }
}

onMounted(loadMeta)
</script>

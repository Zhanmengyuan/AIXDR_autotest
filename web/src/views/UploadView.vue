<template>
  <div>
    <div class="page-header-bar">
      <div>
        <div class="page-title">数据上传</div>
        <div class="page-subtitle">上传 JSON 文件，支持各团队分批上传测试数据</div>
      </div>
      <div class="actions">
        <router-link class="btn btn-outline" to="/uploads">上传记录</router-link>
        <router-link class="btn btn-outline" :to="reportLink">查看报告</router-link>
      </div>
    </div>

    <div class="card">
      <div class="card-title">📤 上传测试数据</div>

      <div class="form-grid">
        <div class="form-group">
          <label class="form-label">智能体</label>
          <select v-model="form.agentId" class="form-control">
            <option v-if="!agents.length" value="">加载中…</option>
            <option v-for="agent in agents" :key="agent.agent_id" :value="agent.agent_id">
              {{ agent.name }}（{{ agent.agent_id }}）
            </option>
          </select>
        </div>

        <div class="form-group">
          <label class="form-label">批次</label>
          <input
            v-model="form.runId"
            class="form-control"
            list="batch-options"
            placeholder="v190_20261118"
          />
          <datalist id="batch-options">
            <option v-for="b in batches" :key="b.run_id" :value="b.run_id">
              {{ b.run_id }}（{{ b.model_display }}）
            </option>
          </datalist>
        </div>

        <div class="form-group">
          <label class="form-label">大模型</label>
          <input
            v-model="form.model"
            class="form-control"
            list="model-options"
            placeholder="190 / cloud / kimi-2.6"
          />
          <datalist id="model-options">
            <option v-for="m in modelOptions" :key="m.value" :value="m.value">
              {{ m.label }}
            </option>
          </datalist>
          <div class="hint">批次需以 v{model}_ 开头，例如 190 → v190_20261118</div>
        </div>
      </div>

      <div class="form-group">
        <label class="form-label">JSON 文件</label>
        <div
          class="file-upload-zone"
          :class="{ dragover: dragging }"
          @click="fileInput?.click()"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false"
          @drop.prevent="onDrop"
        >
          <div class="icon">📁</div>
          <div class="text">点击选择 JSON 文件，或拖拽文件到此处</div>
          <input
            ref="fileInput"
            type="file"
            class="file-input"
            accept=".json,application/json"
            @change="onFileChange"
          />
        </div>
        <div v-if="fileName" class="file-meta">
          <span class="c-blue">{{ fileName }}</span>
          <span v-if="sampleMeta" class="c-gray">
            · 总样本 {{ sampleMeta.total }} · 有效 {{ sampleMeta.valid }}
          </span>
        </div>
        <div v-if="fileError" class="state-box error" style="margin-top: 12px">{{ fileError }}</div>
      </div>

      <div class="actions">
        <button class="btn btn-primary" :disabled="submitting" @click="submit">
          {{ submitting ? '上传中…' : '上传' }}
        </button>
      </div>

      <div v-if="message" class="upload-result" :class="messageType">
        <div>{{ message }}</div>
        <router-link
          v-if="messageType === 'success' && form.runId.trim()"
          class="link"
          :to="reportLink"
          style="display: inline-block; margin-top: 8px"
        >
          查看批次报告 →
        </router-link>
        <router-link
          v-if="messageType !== 'success' && form.runId.trim()"
          class="link"
          :to="{ path: '/uploads', query: { run_id: form.runId.trim(), agent_id: form.agentId } }"
          style="display: inline-block; margin-top: 8px"
        >
          查看上传记录 →
        </router-link>
      </div>
    </div>

    <div class="card">
      <div class="card-title">💡 说明</div>
      <ul class="tips">
        <li>只支持选择本地 JSON 文件，不支持手工粘贴。</li>
        <li>同一批次 + 智能体可多次上传，后端按指标类型聚合：样本数累加、F1 黑白计数累加、标量按 valid_samples 加权、失败样本按 sample_id 去重。</li>
        <li>批次 ID 必须为 <code>v{model}_</code> 开头，例如模型 190 对应 <code>v190_20261118</code>。</li>
        <li>上传失败时可在“上传记录”页查看当前批次的上传状态。</li>
      </ul>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { getAgents, getBatches, uploadResult } from '../api/report'

const agents = ref([])
const batches = ref([])
const fileInput = ref(null)
const fileName = ref('')
const jsonData = ref(null)
const sampleMeta = ref(null)
const fileError = ref('')
const dragging = ref(false)
const submitting = ref(false)
const message = ref('')
const messageType = ref('')

const form = reactive({
  agentId: '',
  runId: '',
  model: '190',
})

const reportLink = computed(() =>
  form.runId.trim() ? `/report/${encodeURIComponent(form.runId.trim())}` : '/report',
)

const modelOptions = computed(() => {
  const standard = [
    { value: '180', label: '180一体机' },
    { value: '190', label: '190一体机' },
    { value: 'cloud', label: '云端大模型' },
  ]
  const map = new Map(standard.map((m) => [m.value, m.label]))
  for (const b of batches.value) {
    if (b.model && !map.has(b.model)) map.set(b.model, b.model_display || b.model)
  }
  return [...map.entries()].map(([value, label]) => ({ value, label }))
})

function parseFile(file) {
  fileError.value = ''
  jsonData.value = null
  sampleMeta.value = null
  fileName.value = file.name
  const reader = new FileReader()
  reader.onload = () => {
    try {
      const data = JSON.parse(String(reader.result || ''))
      jsonData.value = data
      sampleMeta.value = {
        total: data.total_samples ?? '—',
        valid: data.valid_samples ?? '—',
      }
    } catch (e) {
      fileError.value = `JSON 解析失败：${e.message}`
    }
  }
  reader.onerror = () => {
    fileError.value = '文件读取失败'
  }
  reader.readAsText(file, 'utf-8')
}

function onFileChange(event) {
  const file = event.target.files?.[0]
  if (file) parseFile(file)
}

function onDrop(event) {
  dragging.value = false
  const file = event.dataTransfer?.files?.[0]
  if (file) parseFile(file)
}

function validate() {
  if (!form.agentId) return '请选择智能体'
  const runId = form.runId.trim()
  const model = form.model.trim()
  if (!runId) return '请填写批次 ID'
  if (!model) return '请填写大模型'

  const prefix = runId.split('_')[0].toLowerCase()
  const expected = `v${model.toLowerCase()}`
  if (prefix !== expected) {
    return `批次 ID 必须以 ${expected}_ 开头，当前为 ${runId}`
  }
  if (!jsonData.value) return '请选择并解析 JSON 文件'
  return ''
}

async function submit() {
  const error = validate()
  if (error) {
    message.value = error
    messageType.value = 'fail'
    return
  }
  submitting.value = true
  message.value = ''
  messageType.value = ''
  try {
    const res = await uploadResult({
      agentId: form.agentId,
      runId: form.runId.trim(),
      model: form.model.trim(),
      data: jsonData.value,
      fileName: fileName.value,
    })
    message.value = `上传成功：${res.agent_id} → ${res.run_id}`
    messageType.value = 'success'
  } catch (e) {
    message.value = e.message
    messageType.value = 'fail'
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  try {
    const [agentsRes, batchesRes] = await Promise.all([getAgents(''), getBatches('')])
    agents.value = agentsRes.data || []
    batches.value = batchesRes.data || []
    if (agents.value.length) form.agentId = agents.value[0].agent_id
    if (batches.value.length) {
      form.runId = batches.value[0].run_id
      form.model = batches.value[0].model || form.model
    }
  } catch (e) {
    message.value = e.message
    messageType.value = 'fail'
  }
})
</script>

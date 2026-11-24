import client from './client'

export function getAgents(category = 'detect') {
  return client.get('/agents', { params: { category } })
}

export function getBatches(category = 'detect', params = {}) {
  return client.get('/batches', { params: { category, ...params } })
}

export function getBatchReport(runId, category = 'detect') {
  return client.get(`/batches/${encodeURIComponent(runId)}/report`, {
    params: { category },
  })
}

export function uploadResult({ agentId, runId, model, data, fileName }) {
  return client.post('/results', data, {
    params: {
      agent_id: agentId,
      run_id: runId,
      model,
      ...(fileName ? { file_name: fileName } : {}),
    },
  })
}

export function getCompare(runA, runB, category = '') {
  return client.get('/compare', {
    params: { run_a: runA, run_b: runB, category },
  })
}

export function getTrend(agentId) {
  return client.get(`/trend/${encodeURIComponent(agentId)}`)
}

export function getAgentDetail(runId, agentId) {
  return client.get(
    `/batches/${encodeURIComponent(runId)}/agents/${encodeURIComponent(agentId)}`,
  )
}

export function getBatchStatus(runId) {
  return client.get(`/batch/${encodeURIComponent(runId)}/status`)
}

export function getUploads(params = {}) {
  return client.get('/uploads', { params })
}

export function deleteUpload(uploadId) {
  return client.delete(`/uploads/${uploadId}`)
}

export function getScoringConfig() {
  return client.get('/scoring-config')
}

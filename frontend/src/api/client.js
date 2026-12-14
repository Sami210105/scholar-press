import axios from 'axios'

const API = axios.create({ baseURL: import.meta.env.VITE_API_URL || '', withCredentials: true })

export const createSession = () => API.post('/session')

export const uploadPapers = (sessionId, files) => {
  const form = new FormData()
  files.forEach(f => form.append('files', f))
  return API.post(`/upload/${sessionId}`, form, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

export const generateReport = (sessionId) => API.post(`/report/${sessionId}`)

export const getChunk = (sessionId, chunkIndex) =>
  API.get(`/chunk/${sessionId}/${chunkIndex}`)

export const deleteSession = (sessionId) => API.delete(`/session/${sessionId}`)

export const evaluate = (sessionId, questions) => API.post(`/evaluate/${sessionId}`, questions)

export const healthCheck = () => API.get('/health')
import { useState } from 'react'
import { motion } from 'framer-motion'
import { evaluate } from '../api/client'

const METRICS = [
  { key: 'faithfulness', label: 'Faithfulness', desc: 'Is the answer grounded in retrieved chunks?' },
  { key: 'answer_relevancy', label: 'Answer Relevancy', desc: 'Does the answer address the question?' },
  { key: 'context_precision', label: 'Context Precision', desc: 'Are retrieved chunks relevant?' },
  { key: 'context_recall', label: 'Context Recall', desc: 'Did retrieval find all needed info?' },
]

const DEFAULT_QUESTIONS = [
  { question: 'What is the main methodology used in the first music generation paper?', ground_truth: 'The paper proposes a transformer-based architecture for music generation using MIDI representations.' },
  { question: 'What datasets were used for evaluation?', ground_truth: 'The authors used the Lakh MIDI dataset and the Nottingham dataset for training and evaluation.' },
  { question: 'What are the key limitations mentioned?', ground_truth: 'The model struggles with long-term structure and requires significant computational resources for training.' },
]

export default function EvaluationPanel({ sessionId }) {
  const [questions, setQuestions] = useState(DEFAULT_QUESTIONS)
  const [running, setRunning] = useState(false)
  const [results, setResults] = useState(null)
  const [error, setError] = useState(null)

  const updateQuestion = (i, field, value) => {
    setQuestions(qs => qs.map((q, idx) => idx === i ? { ...q, [field]: value } : q))
  }

  const addQuestion = () => setQuestions(qs => [...qs, { question: '', ground_truth: '' }])
  const removeQuestion = (i) => setQuestions(qs => qs.filter((_, idx) => idx !== i))

  const runEvaluation = async () => {
    setRunning(true)
    setError(null)
    setResults(null)
    try {
      const payload = questions.filter(q => q.question.trim())
      const { data } = await evaluate(sessionId, payload)
      setResults(data)
    } catch (err) {
      setError(typeof err.response?.data?.detail === 'string' ? err.response.data.detail : 'Evaluation failed.')
    } finally {
      setRunning(false)
    }
  }

  const scoreColor = (s) => {
    if (s == null) return 'var(--color-ink-light)'
    if (s >= 0.7) return '#2e7d32'
    if (s >= 0.4) return '#b26a00'
    return '#c62828'
  }

  const scoreBar = (s) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
      <div style={{ flex: 1, height: '6px', background: 'var(--color-rule)', borderRadius: '3px', overflow: 'hidden' }}>
        <div style={{ width: `${(s || 0) * 100}%`, height: '100%', background: scoreColor(s), borderRadius: '3px', transition: 'width 0.5s ease' }} />
      </div>
      <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.7rem', color: scoreColor(s), minWidth: '2.5rem', textAlign: 'right' }}>
        {s != null ? s.toFixed(3) : 'N/A'}
      </span>
    </div>
  )

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <h3 style={{ fontFamily: 'var(--font-display)', fontWeight: 700, fontSize: '1rem', color: 'var(--color-ink)', marginBottom: '0.25rem' }}>RAG Evaluation</h3>
      <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.8rem', color: 'var(--color-ink-mid)', marginBottom: '1rem' }}>
        Evaluate retrieval + generation quality with LLM-as-judge metrics.
      </p>

      {/* Question editor */}
      <div style={{ marginBottom: '1rem' }}>
        {questions.map((q, i) => (
          <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: '0.5rem', marginBottom: '0.5rem', alignItems: 'start' }}>
            <div>
              <label style={{ fontFamily: 'var(--font-mono)', fontSize: '0.55rem', letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--color-ink-light)' }}>Question</label>
              <textarea
                value={q.question}
                onChange={e => updateQuestion(i, 'question', e.target.value)}
                rows={2}
                style={{ width: '100%', fontFamily: 'var(--font-body)', fontSize: '0.8rem', padding: '0.5rem', border: '1px solid var(--color-rule)', background: 'var(--color-paper)', color: 'var(--color-ink)', resize: 'vertical' }}
              />
            </div>
            <div>
              <label style={{ fontFamily: 'var(--font-mono)', fontSize: '0.55rem', letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--color-ink-light)' }}>Ground Truth (optional)</label>
              <textarea
                value={q.ground_truth}
                onChange={e => updateQuestion(i, 'ground_truth', e.target.value)}
                rows={2}
                style={{ width: '100%', fontFamily: 'var(--font-body)', fontSize: '0.8rem', padding: '0.5rem', border: '1px solid var(--color-rule)', background: 'var(--color-paper)', color: 'var(--color-ink)', resize: 'vertical' }}
              />
            </div>
            <button onClick={() => removeQuestion(i)} style={{ fontFamily: 'var(--font-mono)', fontSize: '0.7rem', color: 'var(--color-ink-light)', background: 'none', border: 'none', cursor: 'pointer', marginTop: '1.2rem' }}>✕</button>
          </div>
        ))}
        <button onClick={addQuestion} style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--color-ink-light)', background: 'none', border: 'none', cursor: 'pointer', padding: '0.25rem 0' }}>
          + Add Question
        </button>
      </div>

      <button
        onClick={runEvaluation}
        disabled={running}
        style={{ width: '100%', background: running ? 'var(--color-rule)' : 'var(--color-ink)', color: 'var(--color-parchment)', fontFamily: 'var(--font-mono)', fontSize: '0.65rem', letterSpacing: '0.15em', textTransform: 'uppercase', padding: '0.75rem 1.5rem', border: 'none', cursor: running ? 'wait' : 'pointer', transition: 'opacity 0.2s', marginBottom: '1rem' }}
      >
        {running ? 'Evaluating…' : 'Run Evaluation'}
      </button>

      {error && (
        <p style={{ fontFamily: 'var(--font-mono)', fontSize: '0.7rem', color: '#c62828', padding: '0.5rem', border: '1px solid #c62828', marginBottom: '1rem' }}>
          ⚠ {error}
        </p>
      )}

      {/* Results */}
      {results && (
        <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}>
          <h4 style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', letterSpacing: '0.15em', textTransform: 'uppercase', color: 'var(--color-ink)', marginBottom: '0.75rem', borderBottom: '2px solid var(--color-ink)', paddingBottom: '0.35rem' }}>
            Aggregate Scores ({results.num_evaluated}/{results.num_questions} evaluated)
          </h4>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', marginBottom: '1.5rem' }}>
            {METRICS.map(m => (
              <div key={m.key}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.25rem' }}>
                  <span style={{ fontFamily: 'var(--font-body)', fontSize: '0.8rem', fontWeight: 600, color: 'var(--color-ink)' }}>{m.label}</span>
                </div>
                {scoreBar(results.aggregate_scores?.[m.key])}
                <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.7rem', color: 'var(--color-ink-light)', marginTop: '0.15rem' }}>{m.desc}</p>
              </div>
            ))}
          </div>

          {/* Per-query details */}
          <h4 style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', letterSpacing: '0.15em', textTransform: 'uppercase', color: 'var(--color-ink)', marginBottom: '0.5rem' }}>
            Per-Query Results
          </h4>
          {results.per_query_results?.map((r, i) => (
            <div key={i} style={{ border: '1px solid var(--color-rule)', padding: '0.75rem', marginBottom: '0.5rem', background: 'var(--color-paper-2)' }}>
              <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.78rem', fontWeight: 600, color: 'var(--color-ink)', marginBottom: '0.35rem' }}>{r.question}</p>
              {r.error ? (
                <p style={{ fontFamily: 'var(--font-mono)', fontSize: '0.65rem', color: '#c62828' }}>⚠ Rate limited</p>
              ) : (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '0.35rem' }}>
                  {METRICS.map(m => (
                    <div key={m.key} style={{ display: 'flex', justifyContent: 'space-between', fontFamily: 'var(--font-mono)', fontSize: '0.6rem' }}>
                      <span style={{ color: 'var(--color-ink-light)' }}>{m.label}</span>
                      <span style={{ color: scoreColor(r.scores?.[m.key]) }}>{r.scores?.[m.key] != null ? r.scores[m.key].toFixed(2) : 'N/A'}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </motion.div>
      )}
    </motion.div>
  )
}

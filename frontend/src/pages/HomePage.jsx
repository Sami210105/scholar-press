import { useState, useRef } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { createSession, deleteSession, uploadPapers, generateReport } from '../api/client'
import { Landmark, PenLine } from 'lucide-react';

export default function HomePage({ onReportReady, onLoadingStart, onLoadingError }) {
  const [files, setFiles] = useState([])
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState(null)
  const inputRef = useRef(null)
  const pendingSession = useRef(null)

  const handleDrop = (e) => {
    e.preventDefault()
    setDragging(false)
    const dropped = Array.from(e.dataTransfer.files).filter(f => f.name.toLowerCase().endsWith('.pdf'))
    if (dropped.length) setFiles(prev => [...prev, ...dropped])
  }

  const handleChange = (e) => {
    const selected = Array.from(e.target.files)
    if (selected.length) setFiles(prev => [...prev, ...selected])
  }

  const handleRemove = (name) => setFiles(f => f.filter(x => x.name !== name))

  const handleSubmit = async () => {
    if (!files.length) return
    setError(null)
    onLoadingStart()
    try {
      const pending = pendingSession.current
      if (pending && pending.files !== files) {
        await deleteSession(pending.id)
        pendingSession.current = null
      }
      if (!pendingSession.current) {
        const { data } = await createSession()
        pendingSession.current = { id: data.session_id, files, uploaded: false }
      }
      const session = pendingSession.current
      const sessionId = session.id
      if (!session.uploaded) {
        await uploadPapers(sessionId, files)
        session.uploaded = true
      }
      const res = await generateReport(sessionId)
      onReportReady(res.data.report, sessionId)
    } catch (err) {
      const detail = err?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : 'Analysis failed. Please retry or check the backend logs.')
      onLoadingError()
    }
  }

  return (
    <main style={{ background: 'var(--color-paper)', minHeight: '100vh' }}>

      <div style={{ maxWidth: 1500, margin: '0 auto', padding: '0 1.5rem' }}>

        {/* HERO HEADLINE */}
        <section style={{ padding: '2rem 0 0' }}>
          <h2 style={{ fontFamily: 'var(--font-display)', fontWeight: 900, fontSize: 'clamp(1.8rem, 4vw, 3rem)', lineHeight: 1.15, color: 'var(--color-ink)', textAlign: 'center', maxWidth: 700, margin: '0 auto 0.5rem' }}>
            Every Paper Tells a Story. Together, They Reveal the Truth.
          </h2>
          <p style={{ fontFamily: 'var(--font-display)', fontStyle: 'italic', fontSize: '1rem', color: 'var(--color-ink-mid)', textAlign: 'center', maxWidth: 600, margin: '0 auto 1.25rem', lineHeight: 1.5 }}>
            Conduct multi-paper analysis with citation-grounded precision, expose agreements and contradictions, explore methodological frameworks, and transform scattered publications into coherent scholarly insight.
          </p>  
        </section>

        <div style={{ margin: '0 0 1rem 0' }}>
          <div style={{ borderTop: '3px solid var(--color-ink)' }} />
          <div style={{ borderTop: '1px solid var(--color-ink)', marginTop: '3px' }} />
        </div>

        {/* MAIN GRID: content + sidebar */}
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 2.2fr) minmax(0, 1fr)', gap: '1.5rem', alignItems: 'stretch', marginBottom: '3rem' }}>

          {/* LEFT: HERO + THREE-COLUMN FEATURES */}
          <div>
            {/* HERO IMAGE */}
            <section className="mb-4">
              <div className="relative overflow-hidden border border-[var(--color-rule)] max-h-100">
                <img
                  src="hero-sec-img.jpg"
                  alt="Research papers spread across a desk"
                  className="w-full h-100 object-cover"
                />
                <div className="absolute inset-0 flex items-end bg-gradient-to-t from-black/70 via-black/20 to-transparent p-5">
                  <p className="text-sm italic leading-relaxed text-stone-100">
                    Scholar Press ingests your PDFs, fragments them into indexed
                    chunks, and applies AI analysis to surface cross-paper
                    intelligence.
                  </p>
                </div>
              </div>
            </section>

            {/* THREE-COLUMN FEATURES */}
            <section style={{ marginTop: '1.5rem' }}>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '0', border: '1px solid var(--color-ink)' }}>
                {[
                  {
                    number: 'I.',
                    heading: 'Side-by-Side Comparison',
                    body: 'Every paper\'s summary, methodology, dataset, results, and limitations placed in a single table. Differences emerge at a glance without toggling between tabs or PDFs.',
                    page: '02',
                  },
                  {
                    number: 'II.',
                    heading: 'Agreement & Conflict Detection',
                    body: 'Scholar Press identifies where papers reinforce each other\'s findings and where they diverge — flagging each point with its exact supporting passage from the original text.',
                    page: '04',
                  },
                  {
                    number: 'III.',
                    heading: 'Methodology Flowcharts',
                    body: 'Each paper\'s research pipeline rendered as a visual flowchart with a plain-language step-by-step breakdown. No jargon — just what the paper actually did.',
                    page: '06',
                  },
                ].map((col, i) => (
                  <div key={i} style={{ padding: '1rem 1.25rem', borderRight: '1px solid var(--color-rule-light)', display: 'flex', flexDirection: 'column' }}>
                    <p style={{ fontFamily: 'var(--font-display)', fontWeight: 900, fontSize: '1.5rem', color: 'var(--color-ink)', lineHeight: 1, marginBottom: '0.4rem' }}>{col.number}</p>
                    <h3 style={{ fontFamily: 'var(--font-display)', fontWeight: 700, fontSize: '1rem', color: 'var(--color-ink)', marginBottom: '0.6rem', lineHeight: 1.3, textTransform: 'uppercase' }}>{col.heading}</h3>
                    <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.82rem', color: 'var(--color-ink-mid)', lineHeight: 1.7, marginBottom: '0.75rem' }}>{col.body}</p>
                    <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.78rem', fontWeight: 700, color: 'var(--color-ink)', marginTop: 'auto' }}>
                      <span style={{ marginRight: '0.35rem' }}>→</span>
                      <span style={{ borderBottom: '1px solid var(--color-ink)' }}>See Page {col.page}</span>
                    </p>
                  </div>
                ))}
              </div>
            </section>
          </div>

          {/* RIGHT: SIDEBAR */}
          <aside style={{ border: '1px solid var(--color-ink)', display: 'flex', flexDirection: 'column'}}>

            {/* LATEST EDITION */}
            <div style={{ padding: '1.1rem', borderBottom: '1px solid var(--color-rule)' }}>
              <h4 style={{ fontFamily: 'var(--font-display)', fontWeight: 900, fontSize: '0.95rem', letterSpacing: '0.05em', textAlign: 'center', color: 'var(--color-ink)', marginBottom: '0.35rem' }}>
                LATEST EDITION
              </h4>
              <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'flex-start', marginBottom: '0.9rem' }}>
                <Landmark size={32} strokeWidth={1.25} style={{ color: 'var(--color-ink)', flexShrink: 0 }} />
                <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.78rem', lineHeight: 1.6, color: 'var(--color-ink-mid)' }}>
                  Scholar Press is devoted to rigorous, citation-grounded analysis of academic literature across disciplines.
                </p>
              </div>
            </div>

            {/* RESEARCHER'S NOTE */}
            <div style={{ padding: '1.1rem', borderBottom: '1px solid var(--color-rule)' }}>
              <h4 style={{ fontFamily: 'var(--font-display)', fontWeight: 900, fontSize: '0.85rem', letterSpacing: '0.05em', textAlign: 'center', color: 'var(--color-ink)', marginBottom: '0.75rem' }}>
                RESEARCHER'S NOTE
              </h4>
              <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'flex-start' }}>
                <PenLine size={22} strokeWidth={1.25} style={{ color: 'var(--color-ink)', flexShrink: 0, marginTop: '0.2rem' }} />
                <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.78rem', lineHeight: 1.6, color: 'var(--color-ink-mid)' }}>
                  In an era of information overload, clarity is your greatest advantage. We bring structure to complexity — so you can focus on insight, not information hunting.
                </p>
              </div>
            </div>

            {/* TODAY'S HEADLINE */}
            <div style={{ padding: '1.1rem', display: 'flex', flexDirection: 'column', justifyContent: 'center'}}>
              <h4 style={{ fontFamily: 'var(--font-display)', fontWeight: 900, fontSize: '0.85rem', letterSpacing: '0.05em', textAlign: 'center', color: 'var(--color-ink)', marginBottom: '0.4rem' }}>
                &nbsp;&nbsp;TODAY'S HEADLINE&nbsp;&nbsp;
              </h4>
              <div
                style={{
                  marginTop: '0.5rem',
                  marginBottom: '0.5rem',
                  display: 'flex',
                  justifyContent: 'center',
                  alignItems: 'flex-end',
                  flex: 1,
                }}
              >
                <img
                  src="library.jpg"
                  alt="Library"
                  style={{
                    width: 'auto',
                    height: '250px',
                    objectFit: 'contain',
                  }}
                />
              </div>
              <p style={{ fontFamily: 'var(--font-display)', fontStyle: 'italic', fontWeight: 600, fontSize: '1.05rem', lineHeight: 1.5, textAlign: 'center', color: 'var(--color-ink)', marginBottom: '0.75rem' }}>
                "The best way to predict the future of research is to understand its past."
              </p>
              <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.75rem', textAlign: 'center', color: 'var(--color-ink-mid)' }}>
                — Scholar Press Editorial
              </p>
            </div>

          </aside>
        </div>

        {/* UPLOAD ZONE */}
        <section style={{ marginBottom: '3rem' }}>
            <div>
              <motion.div
                onClick={() => inputRef.current?.click()}
                onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
                onDragLeave={() => setDragging(false)}
                onDrop={handleDrop}
                whileHover={{ scale: 1.005 }}
                style={{
                  border: dragging ? '3px dashed var(--color-gold)' : '3px dashed var(--color-rule)',
                  background: dragging ? 'rgba(139,105,20,0.06)' : 'var(--color-parchment-2)',
                  padding: '2.5rem 2rem', textAlign: 'center', cursor: 'pointer',
                  transition: 'all 0.2s', position: 'relative',
                }}
              >
                <input ref={inputRef} type="file" multiple accept=".pdf" style={{ display: 'none' }} onChange={handleChange} />
                <div style={{ fontSize: '3rem', marginBottom: '1rem', lineHeight: 1 }}>{dragging ? '📰' : '📄'}</div>
                <h2 style={{ fontFamily: 'var(--font-display)', fontWeight: 700, fontSize: '1.3rem', color: 'var(--color-ink)', marginBottom: '0.5rem', lineHeight: 1.25 }}>
                  Drop Your Research Papers Here
                </h2>
                <p style={{ fontFamily: 'var(--font-body)', fontSize: '0.8rem', color: 'var(--color-ink-light)', fontStyle: 'italic', lineHeight: 1.6 }}>
                  Accepts PDF files · Up to 50 papers · Drag & drop or click to browse
                </p>
              </motion.div>

              <AnimatePresence>
                {files.length > 0 && (
                  <motion.div
                    style={{ marginTop: '1rem', border: '1px solid var(--color-rule)', background: 'var(--color-paper-2)' }}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                  >
                    <div style={{ borderBottom: '3px solid var(--color-ink)', padding: '0.5rem 1rem', background: 'var(--color-parchment-2)' }}>
                      <p style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', letterSpacing: '0.14em', textTransform: 'uppercase', color: 'var(--color-ink)' }}>
                        Table of Contents — {files.length} Paper{files.length > 1 ? 's' : ''} Queued
                      </p>
                    </div>

                    {files.map((file, i) => (
                      <motion.div
                        key={file.name}
                        style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.6rem 1rem', borderBottom: '1px solid var(--color-rule-light)' }}
                        initial={{ opacity: 0, x: -8 }}
                        animate={{ opacity: 1, x: 0 }}
                        transition={{ delay: i * 0.04 }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', minWidth: 0 }}>
                          <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', color: 'var(--color-gold)', flexShrink: 0 }}>{String(i + 1).padStart(2, '0')}</span>
                          <span style={{ fontFamily: 'var(--font-body)', fontSize: '0.8rem', color: 'var(--color-ink)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {file.name.replace('.pdf', '')}
                          </span>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexShrink: 0 }}>
                          <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', color: 'var(--color-ink-light)' }}>{(file.size / 1024 / 1024).toFixed(1)} MB</span>
                          <button onClick={() => handleRemove(file.name)} style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', color: 'var(--color-ink-light)', background: 'none', border: 'none', cursor: 'pointer' }}>
                            ✕
                          </button>
                        </div>
                      </motion.div>
                    ))}

                    <div style={{ padding: '0.75rem 1rem', borderTop: '1px solid var(--color-rule)' }}>
                      <button
                        onClick={handleSubmit}
                        style={{ width: '100%', background: 'var(--color-ink)', color: 'var(--color-parchment)', fontFamily: 'var(--font-mono)', fontSize: '0.65rem', letterSpacing: '0.15em', textTransform: 'uppercase', padding: '0.75rem 1.5rem', border: 'none', cursor: 'pointer', transition: 'opacity 0.2s' }}
                        onMouseEnter={e => e.currentTarget.style.opacity = '0.8'}
                        onMouseLeave={e => e.currentTarget.style.opacity = '1'}
                      >
                        Run Analysis
                      </button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>

              {error && (
                <p style={{ fontFamily: 'var(--font-mono)', fontSize: '0.7rem', color: 'var(--color-disagree)', marginTop: '0.75rem', padding: '0.5rem', border: '1px solid var(--color-disagree)' }}>
                  ⚠ {error}
                </p>
              )}
            </div>
        </section>
      </div>

      <footer style={{ borderTop: '4px double var(--color-ink)', background: '#67635a', padding: '0.75rem 1.5rem', display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', alignItems: 'center' }}>
        <span style={{ fontFamily: 'var(--font-display)', fontWeight: 900, fontStyle: 'italic', fontSize: '1.1rem', color: '#ede3c8' }}>Scholar Press</span>
        <p style={{ fontFamily: 'var(--font-mono)', fontSize: '0.55rem', letterSpacing: '0.1em', textTransform: 'uppercase', color: '#ede3c8', textAlign: 'center', lineHeight: 1.6 }}>Research Intelligence · All Rights Reserved · Established 2025</p>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', letterSpacing: '0.12em', textTransform: 'uppercase', color: '#ede3c8', textAlign: 'right' }}>Vol. I · No. 1</span>
      </footer>
    </main>
  )
}
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/masthead-dark.webp">
  <img src="docs/assets/readme/masthead.webp" width="880" alt="Scholar Press. Research Paper Analyser. Compare papers, trace the evidence.">
</picture>

**Scholar Press** compares research PDFs across methodology, datasets, results, and limitations. Open a report citation to read the excerpt behind a comparison, then review each paper’s methodology as a step-by-step flowchart.

[Run locally](#quick-start) · [How it works](#how-it-works) · [API](#api)

## From PDFs to a comparison

1. **Upload your papers.** Scholar Press extracts searchable text and builds a session-specific index.
2. **Compare the evidence.** The report retrieves relevant passages from each paper, giving shorter papers a chance to contribute even when a longer paper has more matching passages.
3. **Inspect the source.** Open a citation to see the indexed excerpt or use the methodology flowchart to review the steps in each paper.

[![Scholar Press report showing two synthetic papers and their comparison](docs/assets/readme/report.webp)](docs/assets/readme/report.webp)

*Report generated from two synthetic PDFs. The live Docker smoke test also checked queued ingestion, citation lookup, session isolation, and deletion.*

## Quick start

You’ll need Docker Desktop or Docker Engine with Compose, a configured LLM provider, and PDFs with selectable text.

**1. Copy the environment templates.** Keep any existing `.env` files.

```bash
cp .env.example .env
cp backend/.env.example backend/.env
```

In the root `.env`, set unique values for `RPA_STORAGE_ACCESS_KEY` and `RPA_STORAGE_SECRET_KEY`. In `backend/.env`, choose `LLM_PROVIDER` and configure that provider. For example, set `LLM_PROVIDER=groq` and supply `GROQ_API_KEY`. Gemini uses `GEMINI_API_KEY`. Ollama uses a reachable `OLLAMA_HOST` and an installed model.

**2. Build and start the stack.**

```bash
docker compose up -d --build --wait
docker compose ps
```

**3. Open [localhost](http://localhost).** Upload two text-based PDFs and select **Run Analysis**. The first analysis can take longer while the embedding model downloads. The [API docs](http://localhost:8000/docs) are also available locally.

## How it works

```mermaid
flowchart LR
    Browser["React"] --> Proxy["nginx"]
    Proxy --> API["FastAPI"]
    API --> Broker["Redis"]
    Broker --> Worker["Celery"]
    API --> Pipeline["Shared indexing and reporting"]
    Worker --> Pipeline
    Pipeline --> Objects["RustFS · PDFs"]
    Pipeline --> Vectors["Qdrant · vectors"]
    Pipeline --> Files["Session volume · citations"]
    Pipeline --> Model["Configured LLM"]
    API --> DB["Postgres · session records"]
    Worker --> DB
    classDef edge fill:#EDE3C8,stroke:#8B7540,color:#1C1208
    classDef core fill:#D8CCAA,stroke:#8B6914,color:#1C1208
    class Browser,Proxy,Objects,Vectors,Files,Model,DB edge
    class API,Broker,Worker,Pipeline core
```

The browser can request a report directly. API clients can queue ingestion or report generation and poll for progress. The API and worker share the citation volume and session locks so they use the same paper and citation data.

The browser’s HttpOnly ownership cookie scopes access to its sessions. Keep the cookie when using the API. Clearing it or letting it expire removes browser access to those sessions. The **Delete Analysis** action removes the stored PDFs, vectors, citations, evaluation output, and session records.

## API

| Method | Route | Purpose |
| --- | --- | --- |
| POST | `/session` | Create a session and receive its ownership cookie |
| POST | `/upload/{session_id}` | Upload PDFs as multipart `files` |
| POST | `/ingest/{session_id}` | Queue indexing |
| POST | `/report/{session_id}` | Generate a report in the request |
| POST | `/tasks/report/{session_id}` | Queue report generation |
| GET | `/tasks/{task_id}` | Check an owned task’s progress and result |
| GET | `/chunk/{session_id}/{chunk_index}` | Read a cited excerpt |
| POST | `/query/{session_id}` | Route a question using the indexed papers |
| DELETE | `/session/{session_id}` | Delete a session and its stored data |

## Development

- [Frontend](frontend/) — React, Vite, Tailwind CSS, and Mermaid.
- [Backend](backend/) — FastAPI routes, PDF parsing, retrieval, and report generation.
- [Deployment](docker-compose.yml) — nginx, API, worker, Postgres, Redis, Qdrant, and RustFS.
- [Editable README artwork](docs/assets/readme/assets.html) — the light and dark masthead share the frontend palette.

```bash
docker compose logs -f backend worker
docker compose stop
```

Compose publishes the UI and API on loopback. For host-side frontend development, run `npm ci` and `npm run dev` from `frontend/` with the Compose API running. For an HTTPS deployment, set `SESSION_COOKIE_SECURE=true` and configure `CORS_ORIGINS` if the frontend and API use different origins on the same site.

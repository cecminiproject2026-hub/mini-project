# AI-Powered Student Project Research & Innovation Platform

A full-stack starter implementation: React + Vite + Tailwind + Recharts frontend, Flask REST API, MySQL schema, Semantic Scholar/OpenAlex retrieval, Hugging Face public dataset discovery, sentence-transformer semantic ranking, transparent heuristic analysis, and printable report.

## Quick start
1. Copy `backend/.env.example` to `backend/.env` and configure MySQL.
2. Create a database and run `mysql -u root -p < database/schema.sql`.
3. Backend: `cd backend && python -m venv .venv && source .venv/bin/activate` (Windows: `.venv\\Scripts\\activate`), `pip install -r requirements.txt`, `python app.py`.
4. Frontend: `cd frontend && npm install && npm run dev`.
5. Open the Vite URL.

During development, Vite proxies `/api` requests to Flask at , avoiding browser cross-origin errors. For a separately hosted frontend, set `VITE_API_URL` in `frontend/.env` to the Flask API origin and configure `CORS_ORIGINS` in `backend/.env`.

## Notes
- Research records are fetched from public APIs; availability and abstracts vary.
- The Datasets tab finds public, ungated Hugging Face datasets and ranks them with the free `sentence-transformers/all-MiniLM-L12-v2` model. The model downloads on first use and then runs locally. Dataset licenses and download conditions vary; review each dataset card before using or redistributing data.
- Dataset search API: `GET /api/datasets/search?q=<topic>`.
- Novelty-search aid: `POST /api/novelty/search` with `{ "title": "...", "description": "...", "domain": "...", "technologies": ["..."] }` searches academic sources and an optional configured patent provider. Set `PATENT_PROVIDER_URL`, `PATENT_PROVIDER_NAME`, and optionally `PATENT_PROVIDER_API_KEY` in `backend/.env`; the provider must accept `GET` parameters `q` and `limit`, bearer-token authentication when configured, and return patent objects in a JSON `results`, `patents`, or `data` array. Provider records may use `title`, `abstract`, `owner`/`assignee`, `filing_date`, `status`, `url`, and `identifier`/`publication_number`. The response reports provider errors/rate limits, deduplicates close title matches against academic records, and explains lexical term-coverage scores. Provider coverage and field availability vary; this is a novelty-search aid, not a legal novelty, patentability, infringement, or freedom-to-operate opinion.
- Document ingestion accepts one PDF or HTML file (`POST /api/documents/upload`, multipart field `file`) or a public HTTP(S) URL (`POST /api/documents/ingest-url`, JSON `{ "url": "..." }`). Documents are limited to 10 MB and PDFs to 500 pages. `GET /api/documents/<id>` returns extraction status, metadata, full text, and page/section records; `GET /api/documents?q=<text>` searches extracted text. MySQL stores searchable documents and sections; in-memory demo mode is used when MySQL is unavailable.
- Claim verification accepts `{ "claim_text": "...", "category": "...", "maximum_evidence": 5 }` at `POST /api/claims/verify`; `GET /api/claims/verifications/<id>` retrieves the stored result. Evidence can be reviewed with `{ "decision": "accept"|"reject", "reason": "..." }` at `POST /api/evidence/<id>/review`, with history at `GET /api/evidence/<id>/reviews`. Verification searches only ingested or saved evidence, returns exact passages and source locations, and reports a transparent lexical-relevance estimate—not proof of factual entailment. Missing DOI/URL metadata remains null; unsupported means no matching stored passage was found, not that a claim is false.
- Project evaluation preserves the five `evaluation` fields and returns `score_confidence`, `score_explanation`, `supporting_evidence`, `missing_evidence`, and `methodology`. Optional `evaluation_evidence` on `POST /api/project/analyze` maps each metric to `[{ "evidence_id": 12, "stance": "supports" }]` items. A score requires accepted, verified evidence for both `supports` and `limits` from at least two distinct sources; otherwise its score and confidence are `null`. Returned scores are evidence-balance heuristics, not project-quality measurements.
- Similarity is semantic similarity, **not novelty**.
- Limitation/gap/score outputs are explicitly heuristic AI-assisted prototypes, not validated scientific measurements. Missing source facts are shown as unavailable.
- GitHub discovery is a live repository search and is best-effort.
- MySQL persistence is used when configured; the app can still run in demo/development mode without it.
- Every successful live analysis creates a versioned snapshot containing the exact project form, analysis output, source availability/results, and dataset-search status. Snapshot history supports restore, side-by-side comparison, archive/unarchive, deletion, and complete JSON export.
- Demo Showcase displays preset sample data and is explicitly marked as a demo. When the API and database are available, demo previews are saved as `demo` snapshots; if persistence is unavailable, the UI identifies the preview as unsaved.
- Snapshot API: `POST /api/project/snapshots` (save a demo), `GET /api/projects`, `GET /api/projects/<id>`, `GET /api/projects/<id>/snapshots`, `GET /api/projects/<id>/snapshots/compare?left=<snapshot-id>&right=<snapshot-id>`, `POST /api/projects/<id>/snapshots/<snapshot-id>/restore`, `POST /api/projects/<id>/snapshots/<snapshot-id>/archive`, `DELETE /api/projects/<id>/snapshots/<snapshot-id>`, and `GET /api/projects/<id>/snapshots/<snapshot-id>/export`.
- The snapshot table is created by `database/schema.sql`. Re-run the schema after updating an existing database.

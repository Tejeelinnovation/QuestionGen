# Question Generation System

A multi-tenant EdTech platform for schools, colleges, coaching institutes, teachers, and students to manage question banks, generate multilingual & proficiency-tiered question papers, deliver online or print assessments, auto-grade answers with layered deterministic + AI pipelines, analyze Previous Year Questions (PYQs), and ingest PDF study materials.

- **Backend**: Django 6.0.3 · Django REST Framework 3.15.2 · SimpleJWT · PostgreSQL (Neon / Local) · Redis (optional) · WhiteNoise · `drf-spectacular`
- **Frontend**: React 19.2 · TypeScript 6.0 · Vite 8.2 · Tailwind CSS v4.3 · KaTeX + `mhchem`
- **AI / Document Pipelines**: Gemini (`gemini-3.5-flash-lite` default + fallback chain) · Groq failover · PyMuPDF + MathJax SVG worker (Node.js) · `document_ai_worker` (Docling / EasyOCR / RapidLaTeXOCR / legacy Indic font AST engine)

---

## Key Capabilities & Features

- **Capability-based multi-tenant RBAC** (`16` atomic capabilities across Super Admin, School Admin, Teacher, Student, QBM, DEO, Validator, and Dual DEO+Validator profiles) with school-level feature policies (`question_bank_enabled`, `validation_workflow_enabled`, `pyq_analysis_enabled`, `upload_material_enabled`, `exam_security_enabled`).
- **Question Bank & Validation Workflow**: Full `Book → Chapter → Topic → Question` hierarchy supporting `9` question types (`MCQ`, `MSQ`, `ONE_WORD`, `FILL_IN_THE_BLANKS`, `MATCH_THE_FOLLOWING`, `DIAGRAM_BASED`, `COMPREHENSION_BASED`, `SHORT_ANSWER`, `LONG_ANSWER`), variants, multi-board catalogs, and `DRAFT → SUBMITTED → UNDER_VALIDATION → CORRECTION_REQUIRED → APPROVED / REJECTED` workflow with audit history.
- **AI & Seeded Paper Generation (`generation/`)**:
  - Pluggable factory (`GENERATION_SERVICE_BACKEND`: `seeded_bank`, `llm`, or `gemini`).
  - Gemini primary + Groq fallback with quota/cooldown tracking (`core.ai_quota`), token budgeting, duplicate detection, LaTeX repair + MathJax validation, and **15-language multilingual & bilingual generation** with automatic language-drift repair.
  - **Proficiency Tiers (1–10)** with calibrated difficulty/Bloom profiles, MCQ option shuffling, paraphrasing/inversion, and combinatorial set generation (up to 250 sets).
- **Papers, Random Versions, Tiered Delivery & Exports (`papers/`)**:
  - Immutable `PaperVersion` snapshots once `FINALIZED`.
  - Async PDF inspection, async question generation, and async disk-backed ZIP print-pack exports.
  - Untiered multi-version distribution (shuffled or AI-paraphrased) and tier-locked delivery (`PRINT` / `ONLINE`) grouped by `batch_id`.
  - High-fidelity **PDF exports** (PyMuPDF `Story` + Node.js MathJax SVG inline/display math, regional scripts, RTL, diagrams, SMILES chemical structures, cladograms, tables) and **DOCX exports** (`python-docx`).
- **Attempts, Proctoring, Layered Grading & Approval-Based Progression (`attempts/`)**:
  - Online exam sitting with countdown timer, offline sync hook, incremental auto-save, negative marking, and tab-switch/blur/fullscreen proctoring analytics.
  - **Layers 0–2 deterministic evaluator** (`evaluator.py`): blank, exact/fuzzy text, chemical equations, unit-converting numerical checks, MSQ/match partial credit, AST-sandboxed multi-point math equivalence, and regional digit transliteration.
  - **Layers 3–4 batched AI grader** (`ai_grader.py`): DB-backed async queue (`AutoGradingJob`), rubric-first scoring with server-side re-summing, injection shield, `QuestionRubricCache` & `AnswerGradeCache`, Gemini → Groq failover, confidence review flagging, and teacher override calibration examples.
  - **Unified Batch Results Hub**, formatted `.xlsx` gradebooks, official **Student Scorecard PDF**, and **approval-based per-subject tier progression** (`StudentSubjectTier`, `TierRequest`, `TierProgressionLog`).
- **PYQ Insights (`pyq/`)**: Zero-binary-storage upload (PDF/DOCX/TXT/images, up to 10 files × 25 MB), Drive-backed visual asset extraction, lexical + Gemini semantic clustering, textbook enrichment, published reports, and `.docx` summary-notes export.
- **Document Ingestion & Document AI Worker (`content_ingestion/`, `document_ai_worker/`)**: Automated PDF upload (≤100 MB, ≤250 pages), SHA-256 canonical deduplication & page fingerprinting, incremental question pool cache, Google Drive storage, GitHub Actions (`workflow_dispatch`) / Hugging Face Spaces worker execution, HMAC-SHA256 retrying webhooks, batch checkpointing/resumption, legacy Indic font AST normalization, and `TOC_V2_ENABLED` feature flag.
- **In-App Notifications & Admin Operations (`core/`)**: Polling notification center (disabled for Super Admin), AI model quota dashboard/overrides, structured request-ID logging, audit logs, OpenAPI docs (`/api/docs/`), and automated backup scripts (`scripts/`).

---

## Prerequisites

| Tool | Minimum version |
|------|----------------|
| Python | 3.11+ (3.13 used in local dev; 3.12 in CI) |
| pip | 23+ |
| PostgreSQL | 14+ (local or Neon) |
| Node.js | 18+ and npm (for `frontend/` and optional `papers/mathjax_worker/`) |

---

## Local Setup

### 1. Clone the repository

```bash
git clone <repo-url>
cd question-generation-system
```

### 2. Create and activate a Python virtual environment

```bash
python -m venv venv

# macOS / Linux
source venv/bin/activate

# Windows (PowerShell)
.\venv\Scripts\Activate.ps1
```

### 3. Install Python dependencies

```bash
pip install -r requirements.txt
```

### 4. Install optional MathJax SVG PDF worker dependencies

Used by `papers/services/math_renderer.py` for vector math rendering inside PDF exports (disable with `DISABLE_MATHJAX_SVG=1` if Node is unavailable):

```bash
npm --prefix papers/mathjax_worker install --omit=dev --no-audit --no-fund
```

### 5. Create a PostgreSQL database

```sql
CREATE USER qgs_user WITH PASSWORD 'qgs_password';
CREATE DATABASE question_generation_system OWNER qgs_user;
GRANT ALL PRIVILEGES ON DATABASE question_generation_system TO qgs_user;
```

### 6. Configure environment variables

```bash
cp .env.example .env
```

Minimum required variables in `.env`:

| Variable | Description |
|----------|-------------|
| `SECRET_KEY` | Django secret key (`python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`) |
| `DEBUG` | `True` for local dev, `False` in production |
| `ALLOWED_HOSTS` | Comma-separated hostnames (e.g. `localhost,127.0.0.1`) |
| `DATABASE_URL` | PostgreSQL DSN: `postgres://USER:PASSWORD@HOST:PORT/DB_NAME` |

Optional feature variables (see [`.env.example`](.env.example) and [`ARCHITECTURE.md`](ARCHITECTURE.md) for the full list):
- **AI Generation & Grading**: `GENERATION_SERVICE_BACKEND` (`seeded_bank` / `llm` / `gemini`), `GEMINI_API_KEY`, `GEMINI_MODEL_NAME` (`gemini-3.5-flash-lite`), `GROQ_API_KEY`, `GROQ_MODEL_NAME` (`openai/gpt-oss-120b`).
- **Cache**: `REDIS_URL` (falls back to `LocMemCache` when empty).
- **Document Ingestion & Drive**: `GOOGLE_DRIVE_FOLDER_ID`, `GOOGLE_DRIVE_USER_TOKEN_FILE`, `GOOGLE_DRIVE_USER_TOKEN_JSON`, `INGESTION_WEBHOOK_SECRET`, `GITHUB_DISPATCH_TOKEN`, `GITHUB_DISPATCH_REPO`, `DISPATCH_REF`, `BACKEND_BASE_URL`, `DOCUMENT_EXTRACTOR_BACKEND`, `DOCUMENT_AI_MICROSERVICE_URL`, `STORE_DIAGRAMS_LOCAL`, `LEGACY_REVIEW_REQUIRED`, `TOC_V2_ENABLED`.
- **Email / Password Reset**: `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`, `FRONTEND_URL` (defaults to console backend if SMTP credentials are unset).
- **Rate Limits**: `THROTTLE_ANON_RATE` (`120/minute`), `THROTTLE_USER_RATE` (`1200/minute`), `THROTTLE_AUTH_RATE` (`15/minute`), `THROTTLE_EXAM_SUBMIT_RATE` (`10/minute`).

### 7. Apply migrations and run the backend

```bash
python manage.py migrate
python manage.py runserver
```

Useful local URLs:
- API Root: `http://127.0.0.1:8000/`
- Liveness / Readiness: `http://127.0.0.1:8000/api/health/`, `http://127.0.0.1:8000/api/health/readiness/`, `http://127.0.0.1:8000/healthz/`, `http://127.0.0.1:8000/readyz/`
- OpenAPI Schema / Swagger / ReDoc: `http://127.0.0.1:8000/api/schema/`, `/api/docs/`, `/api/redoc/`
- Django Admin: `http://127.0.0.1:8000/admin/`

### 8. Run the frontend

```bash
cd frontend
npm install
# Optional: create frontend/.env with VITE_API_BASE_URL=http://127.0.0.1:8000
npm run dev
```

Visit `http://localhost:5173/`. Vite proxies `/api` and `/media` to `http://127.0.0.1:8000`.
To type-check and build for production:

```bash
npm run build   # runs tsc -b && vite build
npm run lint    # runs oxlint
```

See [`frontend/README.md`](frontend/README.md) for full frontend documentation.

---

## Settings Modules

| Module | Purpose | `DJANGO_SETTINGS_MODULE` value |
|--------|---------|-------------------------------|
| `base` | Shared settings (never used directly) | — |
| `dev` | Local development (`manage.py` default) | `question_generation_system.settings.dev` |
| `prod` | Production (`wsgi.py` / `asgi.py` default) | `question_generation_system.settings.prod` |

To verify production settings locally:

```bash
DJANGO_SETTINGS_MODULE=question_generation_system.settings.prod python manage.py check
```

> **Note**: The production settings module is `.prod`, not `.production`.

---

## Project Structure & Apps

| Path / App | Responsibility |
|------------|---------------|
| `question_generation_system/` | Django project config, split settings (`base`, `dev`, `prod`), root URLs, WSGI/ASGI |
| `core/` | `TimestampedModel`, `AuditLog`, `Notification` center, `AIModelDailyUsage`/`AIModelQuotaOverride` quota tracking, request-ID middleware, pagination, throttles, health checks, smoke test |
| `schools/` | `School` tenant boundary, `ClassSection`, `ClassSubjectTeacher`, Excel bulk import services, upload/PYQ/feature policies |
| `users/` | Custom `User`, `16` capabilities, JWT auth, demo ticket launch, `StudentSubjectTier`, `TierRequest`, `TierProgressionLog`, tier routing |
| `content/` | `Book`, `Chapter`, `Topic`, `Question`, `QuestionVariant`, `QuestionValidationHistory`, multi-board catalogs, filtering, validation workflow |
| `papers/` | `Paper`, `PaperVersion`, `Delivery`, async generation/inspection/export jobs, MathJax SVG worker, PDF/DOCX/ZIP exporters, random & tiered delivery, custom evaluation papers |
| `attempts/` | `Attempt`, `Answer`, `QuestionRubricCache`, `AnswerGradeCache`, `AutoGradingJob`, layered deterministic evaluator, batched AI grader, proctoring analytics, batch results hub, `.xlsx` gradebooks, scorecard PDF, approval-based progression |
| `generation/` | `QuestionGenerationService` contract, `SeededBankGenerationService`, `LLMQuestionGenerationService` (Gemini + Groq), token budget, duplicate detector, 15-language service, LaTeX validator, tier variant engine, `exam_orchestrator.py` |
| `content_ingestion/` | `CanonicalPdfDocument`, `PageFingerprint`, `PdfQuestionPoolItem`, `IngestionJob`, `ExtractedChapter`/`Page`/`Item`, `GeminiResultCache`, local/remote extractors, Google Drive client, HMAC webhooks |
| `pyq/` | `PastPaperDocument`, `PyqAnalysisReport`, zero-binary extraction, Drive visual assets, lexical + Gemini clustering, textbook enrichment, `.docx` export |
| `frontend/` | React 19 + TypeScript + Vite + Tailwind CSS v4 SPA (desktop, tablet, mobile views) |
| `document_ai_worker/` | Standalone FastAPI microservice & GitHub Actions CLI extractor (Docling, EasyOCR, RapidLaTeXOCR, legacy Indic font AST engine, Gemini client) |
| `eval/` | Golden PDF dataset manifest, regression harness (`eval/run.py`), thresholds, metrics changelog, 55 unit tests |
| `scripts/` | PostgreSQL backup/restore utilities (`backup_db.py`, `daily_backup.py`, `restore_db.py`, `setup_scheduler.ps1`, `db_env.py`) and Ollama test helper (`test_from_json.py`) |
| `benchmark_harness.py` | Crash-recoverable local Ollama SLM benchmarking script writing `benchmark_results/live_summary.md` |

---

## Management Commands & Seeding

### Bootstrap Super Admin

```bash
# Interactive
python manage.py create_super_admin --username admin --email admin@example.com

# Non-interactive
DJANGO_SUPERUSER_PASSWORD=<password> python manage.py create_super_admin \
    --username admin --email admin@example.com --no-input
```

### Demo & Content Seeding

| Command | Description |
|---------|-------------|
| `python manage.py seed_demo_content [--clear]` | Seeds NCERT Class 10 Math (*Real Numbers*): 1 book, 1 chapter, 5 topics, 42 questions (idempotent). |
| `python manage.py seed_demo_users [--clear] [--force]` | Seeds **Greenwood High School** (`10-A`, `9-A`, `8-A`) and **6 users** (`superadmin`, `schooladmin1`, `teacher1`, `student1`, `student2`, `qbm1`), password `password123`. Refuses to run when `DEBUG=False` unless `--force`. |
| `python manage.py seed_task8_demo [--clear]` | Seeds validation workflow demo: **Greenwood High School** (`validation_workflow_enabled=True`) with `deo1`, `validator1`, `dualuser1`, plus **Oakridge Academy** (`validation_workflow_enabled=False`) with `teacher_direct`, CBSE Class 10 Science book, and 6 questions (password `password123`). |
| `python manage.py seed_conclave_gujarat_demo [--clear]` | Seeds **Navchetan Vidya Sankul, Ahmedabad** (GSEB, QB+Validation+PYQ enabled) with 19 users (`prashant.mehta`, 4 teachers, DEO/Validator/Dual, global QBM `siddharth.dave`, 10 students), 4 flagship 100-mark papers, attempts, PYQ report, and audit logs (password `Conclave@2026`). |
| `python manage.py reset_and_seed_navchetan` | Wipes **Navchetan Vidya Sankul, Ahmedabad** and reseeds 5 teachers, 5 classes (`275` students), staff, multi-stage question bank, papers, deliveries, attempts, PYQ, and audit logs (password `Conclave@2026`). |
| `python manage.py seed_realistic_class_students` | Idempotently tops up every existing `ClassSection` to 52–68 students with weighted tiers 1–10 (password `password123`). |
| `python manage.py seed_bulk_data [--questions 1000] [--students 100] [--batch-size 500] [--clear]` | Generates bulk question/student load-test records. |
| `python manage.py seed_pyq_folder <root_dir> [--school-id ID] [--auto-analyze]` | Imports past paper files from a local folder into `pyq`. |

> **Demo launch personas (`users/demo_service.py`)**: One-click demo tickets (`/api/auth/demo-ticket/`, `/api/auth/demo-consume/`) map 7 personas at **Navchetan Vidya Sankul, Ahmedabad**: `teacher` (`neha.desai`), `student` (`aarav.patel`), `school_admin` (`prashant.mehta`), `qbm` (`siddharth.dave`), `deo` (`jignesh.parmar`), `validator` (`meenakshi.bhatt`), and `dual` (`komal.vyas`).

### Operations & Ingestion Commands

```bash
python manage.py system_smoke_test [--verbose] [--json] [--quiet]
python manage.py prune_audit_logs [--days 90] [--action ACTION] [--chunk-size 1000] [--dry-run]
python manage.py process_ingestion_job --job-id <id>
python manage.py run_ingestion_worker [--once] [--poll-interval SEC]
python manage.py authenticate_google_drive
python manage.py test_google_drive
```

---

## Core API Quick Reference

For the full endpoint matrix, see [`ARCHITECTURE.md`](ARCHITECTURE.md) or open `/api/docs/` on a running server.

```bash
# Obtain JWT tokens
curl -X POST http://127.0.0.1:8000/api/auth/login/ \
  -H "Content-Type: application/json" \
  -d '{"username":"teacher1","password":"password123"}'

# Current user profile & capabilities
curl http://127.0.0.1:8000/api/auth/me/ \
  -H "Authorization: Bearer <access_token>"

# Health & deep readiness
curl http://127.0.0.1:8000/api/health/
curl http://127.0.0.1:8000/api/health/readiness/

# Filter questions (combinable AND logic)
curl "http://127.0.0.1:8000/api/questions/?topic_id=1&difficulty=EASY&question_type=MCQ&marks=1" \
  -H "Authorization: Bearer <access_token>"
```

Main API prefixes:
- `/api/auth/` — login, logout, refresh, me, password change/reset, demo ticket/consume
- `/api/users/` — user management, capability grants/revokes, tiers, subject tiers, tier requests
- `/api/schools/` — schools, upload/PYQ/feature policies, classes, subject teachers, bulk Excel imports
- `/api/` (`content`) — boards, books, chapters, topics, questions, variants, validation queue/actions/history
- `/api/` (`papers`) — papers, async PDF inspect/generate/export jobs, random & tiered versions/delivery, print/PDF/DOCX exports, custom evaluation papers
- `/api/` (`attempts`) — grouped deliveries, batch results hub, exam overview, start/save/submit/proctoring, AI grading accept/rerun, manual grade, scorecard PDF, `.xlsx` gradebooks
- `/api/ingest/` — ingestion jobs, pages, items, HMAC worker webhooks, Gemini cache
- `/api/pyq/` — past paper upload/import/visuals, analysis reports, `.docx` notes export
- `/api/` (`core`) — health, readiness, audit logs, benchmark results, AI quota, notifications

---

## Testing

Under `test` in `sys.argv`, Django automatically uses SQLite `:memory:` and raises DRF throttle limits so the suite runs without external PostgreSQL or Redis.

```bash
# Full Django backend test suite (348 tests across 25 files)
python manage.py test

# Individual app suites
python manage.py test attempts content content_ingestion core generation papers pyq schools users

# Document AI evaluation unit tests (55 tests across 6 files)
python -m unittest discover -s eval -p "test_*.py"

# Golden samples regression harness
python -m eval.run --mode fast
python -m eval.run --mode full

# Frontend type-check, build, and lint
cd frontend && npm run build && npm run lint
```

---

## Deployment & Operations

- **Backend**: Render (`Procfile` runs Gunicorn with `--workers 1 --threads 4 --worker-class gthread --timeout 300`; `build.sh` installs Python deps, optional `papers/mathjax_worker` Node deps, `collectstatic`, and `migrate`). Production settings: `question_generation_system.settings.prod`.
- **Database**: Neon PostgreSQL (connection pooler auto-disables server-side cursors when `"-pooler"` is present in `DATABASE_URL`).
- **Frontend**: Vercel (`frontend/vercel.json` with SPA rewrites and immutable `/assets/*` caching; set `VITE_API_BASE_URL`).
- **Document AI Worker**: GitHub Actions (`.github/workflows/document_ai_extractor.yml`) or Hugging Face Spaces Docker container (`document_ai_worker/Dockerfile`).
- **Staging Setup**: See [`STAGING.md`](STAGING.md).
- **Automated Backups**: `scripts/daily_backup.py` and `scripts/setup_scheduler.ps1` (registers Windows Task Scheduler job `QuestionGen_Daily_Backup`).

> **Privacy Notice**: When using Google's free Gemini API tier, submitted prompts and outputs may be used by Google per their free-tier terms. Inform administrators and teachers before uploading student-identifiable or sensitive materials.

---

## Documentation Index

| File | Scope |
|------|-------|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | System map, 9 apps, 16 capabilities, API endpoint matrix, frontend routes, data flows |
| [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md) | Canonical tech stack, repo layout, naming conventions, milestone history |
| [`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md) | Tailwind v4 tokens, responsive layouts, components, motion, UX patterns, known drift |
| [`STAGING.md`](STAGING.md) | Independent Render + Neon staging branch setup |
| [`frontend/README.md`](frontend/README.md) | React/Vite/TS frontend guide |
| [`generation/README.md`](generation/README.md) | Question generation service contract, LLM/Groq routing, multilingual & tier engines |
| [`document_ai_worker/README.md`](document_ai_worker/README.md) | FastAPI & GitHub Actions PDF extraction worker |
| [`eval/README.md`](eval/README.md) | Evaluation harness, golden samples, CI workflow |
| [`eval/METRICS.md`](eval/METRICS.md) | Ingestion metric definitions, baselines, reconciliation |
| [`benchmark_results/live_summary.md`](benchmark_results/live_summary.md) | Auto-generated local Ollama SLM benchmark snapshot (35/35 runs) |

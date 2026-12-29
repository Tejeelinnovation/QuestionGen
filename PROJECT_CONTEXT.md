# PROJECT_CONTEXT.md
# Question Generation System — Project Context

> Canonical reference for tech stack, repository structure, app responsibilities,
> naming conventions, and milestone status. Keep updated as features ship.
> For a concise architecture map & endpoint table, see [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## Project Overview

Question Generation System is a multi-tenant school, college, and coaching platform that manages curated question banks, generates multilingual and proficiency-tiered question papers (from the seeded bank or LLM providers), delivers print and online assessments, evaluates student responses through a layered deterministic + batched AI grading pipeline, analyzes Previous Year Questions (PYQs), and ingests PDF study materials via a dedicated Document AI worker.

---

## Tech Stack

| Layer | Technology | Version (pinned in repo) |
|-------|-----------|--------------------------|
| Backend language | Python | 3.11+ (3.13 local dev / 3.12 CI) |
| Web framework | Django | 6.0.3 |
| REST API | Django REST Framework | 3.15.2 |
| OpenAPI docs | `drf-spectacular` | 0.30.0 |
| JWT auth | `djangorestframework-simplejwt` | 5.4.0 |
| CORS headers | `django-cors-headers` | 4.7.0 |
| Static files | WhiteNoise | 6.9.0 |
| WSGI server | Gunicorn | 23.0.0 |
| Database | PostgreSQL (Neon / Local) | 14+ (`psycopg2-binary 2.9.12`) |
| Cache | Redis (`django-redis 6.0.0`) / `LocMemCache` fallback | optional |
| Env management | `django-environ` | 0.13.0 |
| Document/Export libs | `pymupdf 1.28.2`, `python-docx 1.2.0`, `reportlab 5.0.1`, `openpyxl 3.1.5` | — |
| PDF Math Worker | Node.js ESM (`papers/mathjax_worker`, `mathjax-full ^3.2.2`) | Node 18+ |
| Frontend | React + TypeScript + Vite | React `19.2.8`, TS `~6.0.2`, Vite `8.2.2` |
| Frontend routing | `react-router-dom` | 7.18.3 |
| Frontend HTTP client | Axios | 1.20.0 |
| Frontend styling | Tailwind CSS (`@tailwindcss/vite`) | 4.3.3 |
| Frontend math rendering | `katex` + `mhchem` | 0.19.0 |
| Frontend linter | `oxlint` | 1.79.0 |
| AI providers | Google Gemini (`gemini-3.5-flash-lite` default + fallback chain) & Groq (`openai/gpt-oss-120b`) | REST |

---

## Repository Structure

```text
question-generation-system/
├── question_generation_system/   # Django project package
│   ├── settings/
│   │   ├── base.py               # Shared settings, DB/Redis, DRF, JWT, AI/ingestion env vars
│   │   ├── dev.py                # Dev overrides (manage.py default, CORS localhost:5173, SQL logs)
│   │   └── prod.py               # Production hardening (wsgi.py / asgi.py default)
│   ├── urls.py                   # Root URL routing incl. /api/docs/, /healthz/, /readyz/
│   ├── wsgi.py / asgi.py         # Both point to settings.prod
├── core/                         # TimestampedModel, AuditLog, Notification, AI quota, middleware, health
├── schools/                      # School, ClassSection, ClassSubjectTeacher, Excel bulk import, policies
├── users/                        # User, Capability (16), JWT auth, demo tickets, SubjectTier, TierRequest
├── content/                      # Book, Chapter, Topic, Question (9 types), Variant, validation workflow
├── papers/                       # Paper, PaperVersion, Delivery, async jobs, exports, tiered/random delivery
│   ├── mathjax_worker/           # Node.js MathJax SVG renderer for PDF exports
│   └── services/                 # async_generator, async_inspector, math_renderer, pack_export,
│                                 # pdf_harvester, random_versions, tiered_delivery, tiered_generation, job_utils
├── attempts/                     # Attempt, Answer, QuestionRubricCache, AnswerGradeCache, AutoGradingJob,
│                                 # evaluator, ai_grader, progression, proctoring, batch_roster, exports
├── generation/                   # Pluggable service boundary (seeded_bank, llm/gemini), language_service,
│                                 # latex_validator, tier_variant_engine, duplicate_detector, token_budget
├── content_ingestion/            # CanonicalPdfDocument, PageFingerprint, PdfQuestionPoolItem,
│                                 # IngestionJob, Extracted*, GeminiResultCache, Drive client, queue, webhooks
├── pyq/                          # PastPaperDocument, PyqAnalysisReport, visual extractor, analyzer, docx notes
├── document_ai_worker/           # Standalone FastAPI app + cli_extractor.py + engine/ (17 modules)
├── eval/                         # Golden PDF manifest, run.py harness, thresholds.json, METRICS.md, 6 test suites
├── scripts/                      # backup_db.py, daily_backup.py, restore_db.py, db_env.py,
│                                 # setup_scheduler.ps1, test_from_json.py
├── benchmark_harness.py          # Crash-recoverable local Ollama SLM benchmark runner
├── benchmark_results/            # progress_state.json + live_summary.md (generated)
├── .github/workflows/            # ci_eval.yml & document_ai_extractor.yml
├── frontend/                     # React 19 + TS + Vite + Tailwind v4 SPA
│   ├── api/send-email.js         # Vercel serverless email helper
│   ├── src/
│   │   ├── api/                  # 17 domain API clients + client.ts (Axios + refresh queue)
│   │   ├── auth/                 # AuthContext.tsx, RequireCapability.tsx
│   │   ├── context/              # NotificationContext.tsx, ToastContext.tsx
│   │   ├── constants/            # educationData.ts, features.ts, proficiencyTiers.ts
│   │   ├── hooks/                # 16 hooks (breakpoint, countdown, proctoring, offline sync, async jobs...)
│   │   ├── layouts/              # AppLayout + desktop/tablet/mobile layouts
│   │   ├── lib/                  # groupDeliveries.ts, motion.ts, utils.ts
│   │   ├── components/           # 79 components across 13 folders (ui/ has 27)
│   │   ├── pages/                # 116 page files incl. pages/mobile/ and pages/tablet/
│   │   ├── types/                # index.ts (16 capabilities), katex-mhchem.d.ts
│   │   ├── utils/                # academicText, dateUtils, errorUtils, examSections, latexSanitizer, etc.
│   │   ├── routes.tsx            # Lazy-loaded capability-guarded routes
│   │   └── index.css             # Tailwind v4 @theme tokens, utilities, print stylesheet
│   ├── package.json
│   ├── vite.config.ts
│   ├── vercel.json
│   └── .oxlintrc.json
├── build.sh                      # Render build script (pip + optional mathjax_worker + collectstatic + migrate)
├── Procfile                      # Gunicorn web command (1 worker, 4 gthreads, 300s timeout)
├── generate_architecture_pdf.py  # Generates PDF_Extraction_Architecture_Guide.html / PDF
├── requirements.txt
├── .env.example
└── *.md                          # Project documentation
```

---

## App Responsibilities

### `core`
Shared infrastructure: `TimestampedModel`, `AuditLog` + `log_action()`, `RequestCorrelationMiddleware` (`X-Request-ID`, `X-Response-Time-Ms`), `StandardPageNumberPagination`, throttles (`AuthRateThrottle`, `ExamSubmitRateThrottle`), polling `Notification` center (30-day retention, deduplicated, disabled for Super Admin), unified Gemini/Groq quota & cooldown models (`AIModelDailyUsage`, `AIModelQuotaOverride`, `ai_quota.py`), health/readiness probes, benchmark JSON reader, `prune_audit_logs` & `system_smoke_test` commands.

### `schools`
Multi-tenancy boundary: `School` (`SCHOOL`/`COLLEGE`/`COACHING`/`HYBRID`, capacity caps, `question_bank_enabled`, `validation_workflow_enabled`, `pyq_analysis_enabled`, `config` JSON storing `upload_material_enabled`, `exam_security_enabled`, `study_material_bulk_policy`, `pyq_access_policy`), `ClassSection`, `ClassSubjectTeacher`, Excel bulk importer (`schools/services/`), upload/PYQ/feature policy endpoints.

### `users`
Authentication, capabilities, and proficiency tiers:
- Custom `User` extending `AbstractUser` (`school`, `created_by`, `role`, `mobile_number`, `class_section`, `gr_number`, `roll_number`, `primary_subject`, `proficiency_tier` 1–10, tier streaks/locks).
- `16` fixed `CapabilityName` values and `UserCapability` grant records.
- SimpleJWT (`1h` access, `7d` refresh, rotation + blacklist on logout).
- One-click signed demo launch (`users/demo_service.py`, 60s TTL, nonce replay guard).
- Subject tier progression models (`StudentSubjectTier`, `TierProgressionLog`, `TierRequest`) and deterministic teacher routing (`users/tier_routing.py`).
- `6` management commands (`create_super_admin`, `seed_demo_users`, `seed_task8_demo`, `seed_conclave_gujarat_demo`, `reset_and_seed_navchetan`, `seed_realistic_class_students`).

### `content`
Question bank: `Book` (multi-board, unique `(title, subject, grade, board)`) → `Chapter` → `Topic` → `Question` (`9` types, `EASY`/`MEDIUM`/`HARD`, `BEGINNER`/`INTERMEDIATE`/`ADVANCED`, `GLOBAL`/`ORGANIZATION`/`TEACHER` bank source, `validation_status`, `revision`, M2M `topics`), `QuestionVariant` (difficulty synced with parent), and `QuestionValidationHistory`. Includes signal-invalidated cached curriculum endpoints, Postgres full-text search, and DEO→Validator workflow enforcement.

### `papers`
Question paper assembly, versioning, delivery & exports:
- `Paper`, `PaperVersion` (immutable `question_snapshot` once `FINALIZED`), `Delivery` (`PRINT`/`ONLINE`, `batch_id` grouping).
- Async DB-backed jobs: `PaperGenerationJob`, `PdfInspectionJob`, `PaperExportJob` (25-min temp ZIP TTL).
- `services/random_versions.py` (untiered shuffled / AI-paraphrased sets), `services/tiered_generation.py` & `services/tiered_delivery.py` (tier-locked sets & dispatch with opt-outs), `custom_eval_api.py` (teacher-authored custom evaluation papers with diagram upload).
- `pdf_export.py` (PyMuPDF `Story` + `papers/mathjax_worker` SVG vector math, inline vertical alignment, regional scripts, RTL, bilingual headers), `docx_export.py` (`python-docx` with RTL XML & case-study boxes), `publishing.py` (student paper & teacher answer key compiler).

### `attempts`
Student sitting, proctoring, evaluation & reporting:
- `Attempt`, `Answer` (separate `negative_deduction` field, `grading_source`, AI metadata/rubric breakdown, `teacher_overridden`), `QuestionRubricCache`, `AnswerGradeCache`, `AutoGradingJob`.
- `evaluator.py`: Layers 0–2 deterministic grader (0.25-mark snapping, regional digit transliteration, chemical equations, unit conversions, MSQ/Match partial credit, AST-sandboxed multi-point math equivalence).
- `ai_grader.py`: Layers 3–4 batched rubric-first AI grader (Gemini → Groq failover, injection shield, confidence `<0.75` review flag, teacher override calibration, language-aware feedback incl. `hinglish`/`gujlish`, stuck-job recovery).
- `progression.py`: Approval-based per-subject tier progression (EWMA rolling average, peer calibration, never auto-changes tier).
- `proctoring.py`: Integrity analytics (`tab_switch`, `window_blur`, `fullscreen_exit`, speed anomaly).
- `batch_roster.py` / `batch_views.py`: Unified batch Results Hub + multi-sheet `.xlsx` export.
- `gradebook_export.py`: Single-delivery formatted `.xlsx`.
- `scorecard_pdf.py`: Official Student Scorecard PDF reusing `ExamPaperPdfService`.
- `exam_sections.py`: Shared section & instruction payload builder.

### `generation`
Pure service boundary (no models/views/URLs):
- `interfaces.py`: `QuestionDraft` (incl. `diagram`, bilingual `*_en` companion fields, `language_meta`) and `QuestionGenerationService` ABC.
- `factory.py`: `get_generation_service()` supporting `seeded_bank`, `llm`, and `gemini`.
- `services/seeded_bank.py`, `services/llm_generation.py`, `services/language_service.py` (15 languages), `services/latex_validator.py`, `services/tier_variant_engine.py` (tiers 1–10, MCQ shuffle, paraphrase/inversion, combinatorial `VariantPaperBuilder`).
- `token_budget.py`, `duplicate_detector.py`, `exam_orchestrator.py`.

### `content_ingestion`
Automated PDF ingestion pipeline:
- Canonical deduplication (`CanonicalPdfDocument`, `PageFingerprint`), global incremental pooling (`PdfQuestionPoolItem`), jobs & extracted hierarchy (`IngestionJob`, `ExtractedChapter`, `ExtractedPage`, `ExtractedItem`), `GeminiResultCache`.
- Extractors (`factory.py`, `digital_parser.py`, `gemini_flash.py`, `remote_client.py`).
- Queue worker (`queue.py`, `MAX_CONCURRENT_DISPATCHES=2`, 45-min stale timeout), Google Drive OAuth2 (`storage/drive_client.py`), `chunker.py`, `toc_detector.py` (`TOC_V2_ENABLED` default `False`), HMAC-SHA256 webhook handler.

### `pyq`
Previous Year Questions analysis: zero-binary `PastPaperDocument`, Drive-hosted visual assets (`visual_extractor.py`, max 10/paper), multi-format `pdf_extractor.py` (PDF/DOCX/TXT/images with `combine_images`), lexical + Gemini semantic clustering & textbook enrichment (`analyzer.py`), `llm_client.py` (model fallback + cooldown), `PyqAnalysisReport` with class-level publish gate, and `.docx` summary notes (`notes_export.py`).

---

## Capability System (16 Fixed Capabilities)

| Capability | Default / Typical Assignment |
|---|---|
| `CREATE_SCHOOL` | Super Admin |
| `CREATE_SCHOOL_ADMIN` | Super Admin |
| `CREATE_TEACHER` | School Admin *(excluded from Super Admin defaults)* |
| `CREATE_STUDENT` | Super Admin, School Admin, Teacher |
| `GENERATE_SELECT_QUESTIONS` | Super Admin, QBM; optional for Teacher/DEO/Validator if `school.question_bank_enabled` |
| `CREATE_PAPER` | Super Admin, Teacher |
| `ASSIGN_TEST` | Super Admin, Teacher |
| `ATTEMPT_TEST` | Super Admin, Student |
| `VIEW_OWN_RESULT` | Super Admin, Student |
| `VIEW_SCHOOL_WIDE_CONTROLS` | Super Admin, School Admin |
| `INGEST_GLOBAL_QUESTIONS` | Super Admin, QBM |
| `DATA_ENTRY_OPERATOR` | Super Admin, QBM, DEO, Dual |
| `VALIDATOR` | Super Admin, QBM, Validator, Dual |
| `UPLOAD_STUDY_MATERIAL` | Super Admin; bulk-managed via `/api/schools/{id}/upload-policy/` |
| `VIEW_PYQ_INSIGHTS` | Super Admin; policy-managed via `/api/schools/{id}/pyq-policy/` |
| `MANAGE_PYQ_PAPERS` | Super Admin; policy-managed via `/api/schools/{id}/pyq-policy/` |

> Authorization **always** checks `has_capability()` / `hasCapability()`. `User.role` exists for stored profile metadata and `User.role_label` is display-only.

### Proficiency Tiers (`users/tiers.py`)
`1` Starter · `2` Explorer · `3` Learner · `4` Steady · `5` Focused · `6` Capable · `7` Skilled · `8` Bright · `9` Scholar · `10` Excellent.

---

## Naming Conventions

| Thing | Convention | Example |
|-------|-----------|---------|
| Django apps | `snake_case` | `content_ingestion`, `attempts`, `pyq` |
| Models | `PascalCase`, singular | `PaperVersion`, `StudentSubjectTier`, `AutoGradingJob` |
| Model fields | `snake_case` | `negative_deduction`, `validation_status` |
| API paths | `kebab-case` | `/api/users/tier-requests/`, `/api/pyq/reports/` |
| Serializers / Views | `<Model>Serializer` / `<Model>View(Set)` | `QuestionSerializer`, `SchoolViewSet` |
| Settings modules | `base`, `dev`, `prod` | `question_generation_system.settings.prod` |
| Env variables | `UPPER_SNAKE_CASE` | `DATABASE_URL`, `GEMINI_MODEL_NAME` |
| Audit actions | `<domain>.<verb>` | `user.created`, `paper.created`, `attempt.submitted` |
| Capabilities | `UPPER_SNAKE_CASE` | `CREATE_PAPER`, `ATTEMPT_TEST`, `VIEW_PYQ_INSIGHTS` |

---

## Milestone History (Built So Far)

- **P0 — Skeleton & Environment**: Django project, split settings (`base`/`dev`/`prod`), PostgreSQL, env config, `.gitignore`, docs.
- **P1 — Auth, Capabilities & Frontend Shell**: `schools`, `users`, `core`, SimpleJWT, React 19 + Vite + Tailwind v4 SPA, Axios refresh queue, `sessionStorage` auth tokens, capability-guarded routing.
- **P2 — Content / Question Bank & Generation Boundary**: `Book → Chapter → Topic → Question`, filtering, `seed_demo_content`, `generation` contract + `seeded_bank`.
- **P3 — Papers, Versions & Delivery**: `Paper`, immutable `PaperVersion`, `Delivery`, print/online workflows, teacher builder UI.
- **P4 — Attempts, Results & Grading UI**: `Attempt`, `Answer`, start/save/submit/result, roster & manual grading UI.
- **Task 8 — QBM / DEO / Validator Workflow**: `school.validation_workflow_enabled`, `QuestionValidationHistory`, `DATA_ENTRY_OPERATOR` / `VALIDATOR` capabilities, DEO & Validator workspaces, Approved Question Bank gate.
- **Document Ingestion & Eval Harness (Oct 2026)**: `content_ingestion`, `document_ai_worker` (FastAPI + GitHub Actions CLI), Docling/EasyOCR/RapidLaTeXOCR, legacy Indic font AST engine, canonical dedup/page fingerprints, HMAC webhooks with resumption, `eval/` golden harness & CI workflow (`ci_eval.yml`).
- **PYQ Insights, Schools Bulk Import & AI Quota (Nov–Dec 2026)**: `pyq` app (zero-binary upload, Drive visuals, clustering, DOCX notes), Excel bulk import, `core.ai_quota` (Gemini + Groq rotation & telemetry).
- **Dec 2026 Enhancements**:
  - **Dec 16–18**: Groq-backed parallel tier generation, disk-backed async print-pack ZIP exports, college/coaching tracks, canonical PDF sync & incremental question pooling.
  - **Dec 21**: LaTeX sanitization/validation & Node.js MathJax SVG rendering for PDF exports (`papers/mathjax_worker`).
  - **Dec 22**: Approval-based per-subject tier progression (`StudentSubjectTier`, `TierRequest`), custom evaluation paper APIs, in-app notification center, standardized custom selects & toasts.
  - **Dec 23**: Layered precision evaluator v2 (`attempts/evaluator.py`), batched async AI grading pipeline (`attempts/ai_grader.py`, `QuestionRubricCache`, `AnswerGradeCache`, `AutoGradingJob`), grading recovery hardening.
  - **Dec 26**: Untiered random versions (shuffled + AI-paraphrased), unified Batch Results Hub (`batch_roster.py`), student rosters & opt-outs in tier coverage, print mode in tiered delivery, per-school feature policy controls, paginated grouped deliveries.
  - **Dec 28–29**: Full 15-language multilingual & bilingual pipeline (`language_service.py`, generation drift repair, bilingual PDF/DOCX/attempt/result rendering, language-aware grading), shared exam section metadata & navigation UI, inline MathJax SVG vertical alignment fix & simplified scorecard header (`cb7e25c`).

---

## Deployment Status

- **Frontend — Vercel**: Configured via `frontend/vercel.json` (SPA rewrite, immutable `/assets/*` caching, HTML revalidation). Requires `VITE_API_BASE_URL`.
- **Backend — Render**: `Procfile` (`gunicorn` 1 worker, 4 `gthread` threads, 300s timeout) + `build.sh` (installs Python deps, optional `papers/mathjax_worker` Node deps, `collectstatic`, `migrate`). Uses `question_generation_system.settings.prod` and WhiteNoise static serving.
- **Database — Neon PostgreSQL**: Auto-disables server-side cursors when `"-pooler"` is in `DATABASE_URL`.
- **Worker — GitHub Actions / HF Spaces**: `.github/workflows/document_ai_extractor.yml` (`ubuntu-latest`, Python 3.12, model caching, 60-min timeout) and `document_ai_worker/Dockerfile` (Python 3.11-slim, port 7860).
- **CI — GitHub Actions**: `.github/workflows/ci_eval.yml` runs on `push`/`pull_request` to `staging` and `main` (46/55 eval unit tests + `eval.run --mode fast`).
- **Staging**: Documented in [`STAGING.md`](STAGING.md).
- **Backups**: Windows Task Scheduler (`scripts/setup_scheduler.ps1` → `scripts/daily_backup.py`).

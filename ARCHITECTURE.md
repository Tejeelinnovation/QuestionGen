# ARCHITECTURE.md
# Question Generation System — Technical Architecture Reference

> **Read this file first.** This is the quick-reference map of the entire system.
> For deeper context, see [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md) (repo conventions & history), [`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md) (frontend UI), [`generation/README.md`](generation/README.md) (AI generation), and [`document_ai_worker/README.md`](document_ai_worker/README.md) (PDF extraction worker).

---

## High-Level Architecture

```text
┌────────────────────────────────────────────────────────────────┐
│                      FRONTEND (Vercel)                         │
│        React 19.2 + TypeScript 6 + Vite 8 + Tailwind v4        │
│   KaTeX/mhchem · Desktop / Tablet / Mobile responsive views    │
│                 Axios (JWT Bearer in sessionStorage)           │
└───────────────────────────────┬────────────────────────────────┘
                                │ HTTPS REST API
┌───────────────────────────────▼────────────────────────────────┐
│                    BACKEND (Render / Gunicorn)                 │
│     Django 6.0.3 + DRF 3.15 + SimpleJWT + drf-spectacular      │
│                                                                │
│  core  ·  schools  ·  users  ·  content  ·  papers  ·  attempts │
│  generation  ·  content_ingestion  ·  pyq                      │
│                                                                │
│  Node.js MathJax SVG Worker (papers/mathjax_worker/render.mjs) │
└──┬────────────────────┬────────────────────┬───────────────────┘
   │                    │                    │
   ▼                    ▼                    ▼
PostgreSQL (Neon)   Redis (optional)     External Services
+ LocMem fallback   cache backend        • Gemini API (primary) + Groq (failover)
                                         • Google Drive (diagrams, PYQ visuals, PDFs)
                                         • GitHub Actions / HF Spaces (document_ai_worker)
                                         • SMTP / Vercel email bridge (password reset)
```

---

## Backend App Map (9 Local Apps)

| App | Models | Key Responsibility |
|-----|--------|--------------------|
| `core` | `TimestampedModel` *(abstract)*, `AuditLog`, `AIModelDailyUsage`, `AIModelQuotaOverride`, `Notification` | Request-ID middleware, audit logging, polling notification center, unified Gemini/Groq quota & cooldown tracking, pagination, throttles, health/readiness probes, smoke test |
| `schools` | `School`, `ClassSection`, `ClassSubjectTeacher` | Multi-tenancy boundary (`SCHOOL`/`COLLEGE`/`COACHING`/`HYBRID`), school policy toggles (`question_bank_enabled`, `validation_workflow_enabled`, `pyq_analysis_enabled`, `upload_material_enabled`, `exam_security_enabled`), Excel bulk import |
| `users` | `User`, `Capability`, `UserCapability`, `TierProgressionLog`, `StudentSubjectTier`, `TierRequest` | Auth, JWT rotation/blacklisting, `16` capabilities, explicit role field + computed `role_label`, demo ticket launch, proficiency tiers 1–10, subject tracks, teacher routing, approval-based tier requests |
| `content` | `Book`, `Chapter`, `Topic`, `Question`, `QuestionValidationHistory`, `QuestionVariant` | Multi-board question bank (`9` question types), full-text search, cached browse endpoints, DEO→Validator workflow (`DRAFT → SUBMITTED → UNDER_VALIDATION → CORRECTION_REQUIRED → APPROVED / REJECTED`) |
| `papers` | `Paper`, `PaperVersion`, `Delivery`, `PaperGenerationJob`, `PdfInspectionJob`, `PaperExportJob` | Paper assembly, immutable finalized snapshots, async generation/inspection/ZIP export jobs, random versions (shuffle / AI-paraphrase), tiered delivery, custom evaluation papers, MathJax SVG PDF & DOCX exports |
| `attempts` | `Attempt`, `Answer`, `QuestionRubricCache`, `AnswerGradeCache`, `AutoGradingJob` | Student sittings, negative marking, proctoring analytics, layered deterministic evaluator (Layers 0–2), batched async AI grader (Layers 3–4), batch results hub, `.xlsx` gradebooks, scorecard PDF, approval-based progression |
| `generation` | *(no DB models)* | Service boundary (`seeded_bank`, `llm`/`gemini`), Gemini→Groq routing, token budget, duplicate detector, 15-language multilingual & bilingual pipeline, LaTeX validator, tier variant engine, `exam_orchestrator.py` |
| `content_ingestion` | `CanonicalPdfDocument`, `PageFingerprint`, `PdfQuestionPoolItem`, `IngestionJob`, `ExtractedChapter`, `ExtractedPage`, `ExtractedItem`, `GeminiResultCache` | PDF ingestion (≤100 MB, ≤250p), SHA-256 canonical dedup & page fingerprinting, incremental question pooling, Google Drive OAuth2 storage, local/remote extractors, HMAC webhooks, Gemini DB cache |
| `pyq` | `PastPaperDocument`, `PyqAnalysisReport` | Zero-binary PYQ upload & import, Drive visual asset cropping (max 10/paper), lexical + Gemini semantic clustering, textbook enrichment, report publishing gates, `.docx` summary-notes export |

---

## Authorization Model

Access control uses **atomic capabilities** checked via `user.has_capability("CAP_NAME")` (backend) and `hasCapability("CAP_NAME")` (frontend). Note that `users.User` stores an optional `role` string for UI/profile context and `role_label` is computed for display only — **never** use `role_label` for authorization decisions.

### The 16 Capabilities (`users.models.CapabilityName`)

| Capability | Typical Holders |
|---|---|
| `CREATE_SCHOOL` | Super Admin |
| `CREATE_SCHOOL_ADMIN` | Super Admin |
| `CREATE_TEACHER` | School Admin *(intentionally omitted from Super Admin defaults)* |
| `CREATE_STUDENT` | Super Admin, School Admin, Teacher |
| `GENERATE_SELECT_QUESTIONS` | Super Admin, QBM; optional for Teacher/DEO/Validator when `school.question_bank_enabled=True` |
| `CREATE_PAPER` | Super Admin, Teacher |
| `ASSIGN_TEST` | Super Admin, Teacher |
| `ATTEMPT_TEST` | Super Admin, Student |
| `VIEW_OWN_RESULT` | Super Admin, Student |
| `VIEW_SCHOOL_WIDE_CONTROLS` | Super Admin, School Admin |
| `INGEST_GLOBAL_QUESTIONS` | Super Admin, QBM |
| `DATA_ENTRY_OPERATOR` | Super Admin, QBM, DEO, Dual DEO+Validator |
| `VALIDATOR` | Super Admin, QBM, Validator, Dual DEO+Validator |
| `UPLOAD_STUDY_MATERIAL` | Super Admin; school-policy managed for Teachers/Students/Admins |
| `VIEW_PYQ_INSIGHTS` | Super Admin; school-policy managed (`/api/schools/{id}/pyq-policy/`) for Teachers/Students |
| `MANAGE_PYQ_PAPERS` | Super Admin; school-policy managed (`/api/schools/{id}/pyq-policy/`) for Teachers |

> **Note**: `VIEW_PYQ_INSIGHTS` and `MANAGE_PYQ_PAPERS` are intentionally absent from `UserViewSet.ROLE_ALLOWED_CAPABILITIES` for non-Super-Admin roles; manage them via `/api/schools/{id}/pyq-policy/`. Also, `Super Admin` defaults grant 15 of the 16 capabilities (excluding `CREATE_TEACHER`).

---

## API Endpoint Map

Interactive OpenAPI docs are served at `/api/docs/` and `/api/redoc/` (schema at `/api/schema/`).

### Health, Core & Notifications (`core/`)
| Method | Path | Notes |
|---|---|---|
| GET | `/`, `/healthz/`, `/readyz/` | API root and platform liveness/readiness probes |
| GET | `/api/health/` | Liveness (`?deep=true` for readiness) |
| GET | `/api/health/readiness/` | Deep probe (DB latency, cache, disk, generation/AI config) |
| GET | `/api/audit-logs/` | Super Admin; filters: `category`, `action`, `search` |
| GET | `/api/benchmark-results/` | Super Admin (`CREATE_SCHOOL`); reads `benchmark_results/progress_state.json` |
| GET, PATCH | `/api/ai-quota/` | Super Admin; Gemini/Groq usage, overrides, `reset_cooldowns`, `reset_today` |
| GET | `/api/notifications/` | `?tab=all\|unread&limit=30` (Super Admins receive none) |
| GET | `/api/notifications/unread-count/` | Unread badge count |
| POST | `/api/notifications/{id}/read/` | Mark single notification read |
| POST | `/api/notifications/mark-all-read/` | Mark all read |
| POST | `/api/notifications/auto-read/` | Route/target-based auto-read |

### Auth & Users (`users/`)
| Method | Path | Notes |
|---|---|---|
| POST | `/api/auth/login/`, `/api/auth/logout/`, `/api/auth/token/refresh/` | JWT issuance, blacklist logout, rotation |
| GET, PATCH | `/api/auth/me/` | Current profile + capabilities |
| POST | `/api/auth/change-password/` | Authenticated password change (`min_length=8` in serializer) |
| POST | `/api/auth/password-reset/request/`, `/api/auth/password-reset/confirm/` | SMTP or Vercel email bridge fallback |
| POST | `/api/auth/demo-ticket/`, `/api/auth/demo-consume/` | Signed 60s single-use demo persona launch |
| GET, POST | `/api/users/` | Scoped user list/create (standalone `school_admin` blocked) |
| GET | `/api/users/stats/` | Scoped user counts |
| GET, PATCH | `/api/users/{id}/` | Retrieve/update user within scope |
| POST | `/api/users/{id}/permissions/` | Grant capability (`CREATE_SCHOOL_ADMIN`) |
| DELETE | `/api/users/{id}/permissions/{capability}/` | Revoke capability (`CREATE_SCHOOL_ADMIN`) |
| GET | `/api/users/tiers/` | Tier definitions (1–10) & metadata |
| POST | `/api/users/bulk-tier/`, `/api/users/{id}/toggle-tier-lock/` | Bulk tier update & lock toggle |
| GET | `/api/users/my-subject-tiers/` | Student's per-subject tier tracks |
| POST | `/api/users/subject-tiers/assign/` | Assign/update subject tier |
| GET | `/api/users/{id}/progression-history/` | `TierProgressionLog` history |
| GET, POST | `/api/users/tier-requests/` | List/create `TierRequest` (teacher-scoped on GET) |
| GET | `/api/users/tier-requests/eligible-subjects/` | Student eligible subjects |
| GET | `/api/users/tier-requests/{id}/` | Request detail |
| POST | `/api/users/tier-requests/{id}/{decide,allow-exam,attach-delivery,cancel}/` | Request workflow actions |

### Schools, Classes & Bulk Import (`schools/`)
| Method | Path | Notes |
|---|---|---|
| GET, POST, PATCH, DELETE | `/api/schools/`, `/api/schools/{id}/` | Tenant CRUD (create requires atomic `admin` payload) |
| GET, POST | `/api/schools/{id}/upload-policy/` | Bulk `UPLOAD_STUDY_MATERIAL` policy (Super Admin) |
| GET, POST | `/api/schools/{id}/pyq-policy/` | PYQ audience policy (`NONE`/`TEACHERS`/`STUDENTS`/`BOTH`) |
| GET, POST | `/api/schools/{id}/feature-policy/` | `upload_material_enabled`, `exam_security_enabled` |
| GET, POST, PATCH, DELETE | `/api/schools/classes/`, `/api/schools/classes/{id}/` | `ClassSection` CRUD |
| GET, POST, DELETE | `/api/schools/classes/{id}/subject-teachers/` | `ClassSubjectTeacher` assignments |
| GET | `/api/schools/classes/{id}/students/` | Roster for a class section |
| GET | `/api/schools/classes/my-assignments/` | Teacher's assigned classes/subjects |
| GET | `/api/schools/import/template/?type=student\|teacher` | Download Excel template |
| GET | `/api/schools/import/capacity/?school_id=` | Remaining student/teacher seat capacity |
| POST | `/api/schools/import/students/`, `/api/schools/import/teachers/` | Multipart `.xlsx` bulk import |

### Content & Validation Workflow (`content/`)
| Method | Path | Notes |
|---|---|---|
| GET | `/api/boards/`, `/api/books/?board=`, `/api/chapters/?book_id=`, `/api/topics/?chapter_id=` | Signal-invalidated cached curriculum tree (600s) |
| GET | `/api/questions/` | Combinable filters, FTS with `icontains` fallback, optional pagination |
| GET | `/api/questions/stats/` | Question bank stats (cached 120s) |
| GET | `/api/questions/validation-queue/` | Filterable queue (`?status=ALL` supported) |
| POST | `/api/questions/ingest/` | Create/submit question (DEO / QBM) |
| GET, PATCH, DELETE | `/api/questions/{id}/` | Detail/edit (validator content edits blocked with 403) |
| POST | `/api/questions/{id}/variants/` | Create question variant |
| POST | `/api/questions/{id}/validate/` | `APPROVE` / `SEND_FOR_CORRECTION` / `REJECT` |
| PATCH | `/api/questions/{id}/validator-metadata/` | Validator edits metadata only (cascades difficulty to variants) |
| POST | `/api/questions/{id}/resubmit/` | DEO edit & resubmit (`revision++`) |
| GET | `/api/questions/{id}/validation-history/` | Chronological `QuestionValidationHistory` |

### Papers, Versioning, Delivery & Exports (`papers/`)
| Method | Path | Notes |
|---|---|---|
| GET, POST, PATCH, DELETE | `/api/papers/`, `/api/papers/{id}/` | Paper shell CRUD |
| GET | `/api/papers/{id}/language-report/` | Language & bilingual coverage report |
| POST | `/api/papers/{id}/select-questions/` | Preview/generate candidates via `generation` service |
| POST | `/api/papers/inspect-pdf/`, `/api/papers/inspect-pdf-async/` | Sync or RAM-safe async PDF inspection |
| GET / POST | `/api/papers/inspect-jobs/{job_id}/`, `.../cancel/` | Poll/cancel `PdfInspectionJob` |
| GET | `/api/papers/diagram-asset/{figure_id}/` | Serve diagram asset |
| POST | `/api/papers/custom-diagram-upload/` | Upload diagram (≤10 MB, PNG/JPG/WebP/SVG) |
| GET | `/api/papers/all-tier-questions/` | Browse bank + school version questions across tiers 1–10 |
| POST | `/api/papers/custom-evaluation-paper/` | Create custom eval paper + delivery + optional `TierRequest` link |
| POST | `/api/papers/{id}/generate-async/`, `.../generate-tiered-async/` | Start async single or tiered generation |
| GET / POST | `/api/papers/{id}/generation-jobs/{job_id}/`, `.../cancel/` | Poll/cancel `PaperGenerationJob` |
| GET, POST | `/api/papers/{id}/versions/`, `/api/papers/{id}/versions/{vid}/` | Create/inspect `PaperVersion` |
| POST | `/api/papers/{id}/versions/{vid}/finalize/`, `/api/papers/{id}/finalize-all/` | Lock snapshot(s) |
| POST | `/api/papers/{id}/versions/{vid}/clone/` | Clone alternate version |
| POST | `/api/papers/{id}/versions/{vid}/deliver/` | Deliver `PRINT` or `ONLINE` |
| GET | `/api/papers/{id}/versions/{vid}/print/`, `.../answer-key/` | Structured paper & answer key JSON |
| GET | `/api/papers/{id}/versions/{vid}/export-pdf/`, `.../export-docx/` | MathJax SVG PDF & Word DOCX downloads |
| GET | `/api/papers/{id}/tier-coverage/` | Tier coverage, rosters & opt-outs |
| POST | `/api/papers/{id}/deliver-tiered/` | Tier-locked random dispatch (`batch_id`) |
| POST | `/api/papers/{id}/create-random-versions/`, `.../deliver-random-versions/` | Untiered shuffled / AI-paraphrased sets |
| GET | `/api/papers/{id}/export-tiered-zip/` | Sync ZIP export |
| POST / GET | `/api/papers/{id}/export-pack-async/`, `.../export-jobs/{job_id}/`, `.../cancel/`, `.../download/` | Async disk-backed ZIP print-pack |
| GET | `/api/papers/{id}/delivery-summary/` | Paper delivery summary |
| GET | `/api/deliveries/`, `/api/deliveries/{id}/` | Scoped deliveries (`my_attempt` for students) |

### Attempts, Batch Results & Grading (`attempts/`)
| Method | Path | Notes |
|---|---|---|
| GET | `/api/deliveries/grouped/` | Paginated grouped deliveries (batches) |
| GET | `/api/deliveries/batch/{batch_id}/results/`, `.../export-gradebook/` | Unified Batch Results Hub & multi-sheet `.xlsx` |
| GET | `/api/deliveries/{id}/exam-overview/` | Shared section & instruction metadata |
| GET | `/api/deliveries/{id}/start/` | Start or resume online attempt |
| GET | `/api/deliveries/{id}/results/`, `.../export-gradebook/`, `.../proctoring-report/` | Single-delivery roster, `.xlsx`, integrity analytics |
| POST | `/api/deliveries/{id}/batch-evaluate/` | Trigger batch AI evaluation across delivery |
| PATCH | `/api/attempts/{id}/answers/{qid}/` | Incremental auto-save |
| POST | `/api/attempts/{id}/submit/` | Submit + Layers 0–2 deterministic grade + enqueue AI grader |
| POST | `/api/attempts/{id}/proctoring-warning/` | Log proctoring violation |
| GET | `/api/attempts/{id}/result/` | Student/teacher result view (self-heals stuck AI jobs) |
| GET | `/api/attempts/{id}/download-scorecard/` | Official Student Scorecard PDF |
| POST | `/api/attempts/{id}/answers/{qid}/grade/` | Manual grade / override (clears negative deduction, records calibration example) |
| POST | `/api/attempts/{id}/accept-ai-grades/`, `.../rerun-ai-grade/` | Accept or re-queue AI grading |

### Document Ingestion (`content_ingestion/`)
| Method | Path | Notes |
|---|---|---|
| GET, POST | `/api/ingest/jobs/` | List / upload PDF (≤100 MB, ≤250p) |
| POST | `/api/ingest/jobs/enqueue-all/` | Enqueue pending jobs |
| GET, DELETE | `/api/ingest/jobs/{id}/` | Job status, progress, completed pages |
| POST | `/api/ingest/jobs/{id}/{reset,enqueue,process-chunk}/` | Reset, dispatch, or local chunk execution |
| GET | `/api/ingest/jobs/{id}/source-pdf/` | Stream source PDF (signed token or uploader) |
| POST | `/api/ingest/jobs/{id}/webhook/` | HMAC-SHA256 signed callback (`GET_RESUME_STATE`, `PROGRESS`, `BATCH_PAGES`, `FAILED`, completion) |
| GET | `/api/ingest/jobs/{id}/pages/`, `.../export-json/` | Extracted pages & full JSON export |
| GET | `/api/ingest/items/` | Extracted learning items |
| GET, POST | `/api/ingest/cache/gemini/` | DB-persisted Gemini cache *(currently unauthenticated — see Security Notes)* |

### PYQ Insights (`pyq/`)
| Method | Path | Notes |
|---|---|---|
| GET | `/api/pyq/papers/`, `/api/pyq/papers/{id}/` | List / detail / delete past papers |
| POST | `/api/pyq/papers/upload-batch/` | Zero-storage upload (≤10 files × 25 MB, `combine_images`, `is_global`) |
| POST | `/api/pyq/papers/import-version/` | Import finalized `PaperVersion` |
| DELETE | `/api/pyq/papers/{id}/visuals/{asset_id}/` | Delete Drive visual asset & sync reports |
| GET | `/api/pyq/reports/`, `/api/pyq/reports/{id}/` | List / detail / update / delete reports |
| POST | `/api/pyq/reports/analyze/` | Run lexical + Gemini clustering & textbook enrichment |
| GET | `/api/pyq/reports/{id}/export-docx/` | Export A4 `.docx` summary notes |

---

## Frontend Route Map (`frontend/src/routes.tsx`)

All routes are lazy-loaded via `React.lazy`. Each major page has desktop, tablet (`pages/tablet/`), and mobile (`pages/mobile/`) counterparts selected via `useBreakpoint()`.

| Route | Guard | Purpose |
|---|---|---|
| `/login`, `/reset-password`, `/demo/launch` | Public | Auth & signed demo ticket consumer |
| `/` | Authenticated | Capability-based redirect to role dashboard |
| `/dashboard/super-admin` | `CREATE_SCHOOL` | Schools, policies, users, audit logs, AI quota |
| `/superadmin/benchmark-results`, `/benchmark-results` | `CREATE_SCHOOL` | SLM benchmarks *(nav link gated by `SHOW_SLM_BENCHMARKS_UI=false`)* |
| `/dashboard/school-admin` | `VIEW_SCHOOL_WIDE_CONTROLS` | School staff, classes, bulk imports, PYQ policy |
| `/dashboard/teacher` | `CREATE_PAPER` | Papers, deliveries, my class, results |
| `/dashboard/student` | `ATTEMPT_TEST` | Assigned exams, results, proficiency tracks |
| `/dashboard/qbm` | `INGEST_GLOBAL_QUESTIONS \| DATA_ENTRY_OPERATOR \| VALIDATOR` | Question bank management hub |
| `/qbm/my-submissions` | `DATA_ENTRY_OPERATOR` | DEO submissions & resubmissions |
| `/qbm/validation-queue` | `VALIDATOR` | Validator review queue |
| `/papers/new`, `/papers/:id`, `/papers/:id/configure`, `/papers/:id/review` | `CREATE_PAPER` | Paper creation, PDF/bank config & question review |
| `/papers/:id/versions/:versionId`, `.../print` | `CREATE_PAPER` | Snapshot viewer, finalize/clone, print/PDF/DOCX |
| `/papers/:id/versions/:versionId/deliver`, `/papers/:id/deliver-tiered` | `ASSIGN_TEST` | Online/print & tier-locked delivery |
| `/deliveries/:id/attempt` | `ATTEMPT_TEST` | Online exam sitting (countdown, auto-save, proctoring) |
| `/deliveries/batch/:batchId/results`, `/deliveries/:id/results` | `ASSIGN_TEST \| CREATE_PAPER \| VIEW_SCHOOL_WIDE_CONTROLS` | Unified batch & single results rosters |
| `/attempts/:id/grade` | `ASSIGN_TEST \| CREATE_PAPER \| VIEW_SCHOOL_WIDE_CONTROLS` | Manual/AI-assisted grading & navigation |
| `/attempts/:id/result` | `VIEW_OWN_RESULT \| ASSIGN_TEST \| CREATE_PAPER \| VIEW_SCHOOL_WIDE_CONTROLS` | Result breakdown & scorecard download |
| `/dataset-ingestion` | `UPLOAD_STUDY_MATERIAL \| CREATE_SCHOOL` (+ policy guard) | PDF ingestion console |
| `/pyq-insights` | `VIEW_PYQ_INSIGHTS \| MANAGE_PYQ_PAPERS \| CREATE_SCHOOL` | Past paper analysis & reports |
| `/my-levels` | `ATTEMPT_TEST` | Student subject tier tracks & requests |
| `/tier-requests`, `/papers/custom-eval` | Teacher-only + `CREATE_PAPER \| ASSIGN_TEST` | Review tier requests & build custom eval papers |
| `/profile` | Authenticated | Profile, password, capabilities, sign-out |

---

## Core Data Flows

### 1. Layered Answer Evaluation & AI Grading
```text
POST /api/attempts/{id}/submit/
  ├─► Layer 0: Blank / unanswered check
  ├─► Layer 1: Rule engine (MCQ/T-F/MSQ/Match/NUMERICAL unit-conv/chemical eq/fuzzy text)
  ├─► Layer 2: AST-sandboxed multi-point math equivalence (regional digits supported)
  └─► Unresolved descriptive answers → enqueue AutoGradingJob (DB-backed worker)
        ├─► Check AnswerGradeCache (question_hash, response_hash)
        ├─► Layers 3–4: Batched rubric-first AI grader (Gemini → Groq failover, injection shield)
        ├─► Confidence < 0.75 → AI_NEEDS_REVIEW
        └─► Teacher override → clears negative_deduction + records calibration example
```

### 2. Document Ingestion & Worker Flow
```text
Upload PDF (≤100 MB, ≤250p) → POST /api/ingest/jobs/
  ├─► SHA-256 check → CanonicalPdfDocument / PageFingerprint reuse
  ├─► Queue guard: MAX_CONCURRENT_DISPATCHES=2 (excess jobs stay PENDING)
  ├─► Dispatch: GitHub Actions (workflow_dispatch on DISPATCH_REF; 422 fallback to repository_dispatch)
  │             OR HF Spaces Docker (DOCUMENT_AI_MICROSERVICE_URL)
  └─► Worker (document_ai_worker/cli_extractor.py)
        ├─► GET_RESUME_STATE → extracts only missing pages
        ├─► Docling / TextbookPipeline / HandwritingPipeline + legacy Indic AST font engine
        ├─► Uploads diagrams to Google Drive (parallel threads)
        └─► Streams BATCH_PAGES (chunks of 15) & final HMAC-SHA256 webhook (8 retries, ~165s wait)
```

### 3. Approval-Based Subject Tier Progression
```text
Attempt evaluated (single-subject paper)
  └─► attempts.progression.evaluate_student_progression()
        ├─► Updates streaks & EWMA rolling average on StudentSubjectTier (never auto-changes tier!)
        ├─► Flags eligible_for_upgrade / eligible_for_downgrade / support_flag
        └─► Student submits TierRequest → routed to subject teacher → optional custom eval paper → teacher decision
```

---

## Key Design Rules & Security Notes

1. **Capability-first authz** — always call `has_capability()` / `hasCapability()`, never branch on `role_label`.
2. **Immutable finalized snapshots** — once `PaperVersion.status == FINALIZED`, never mutate `question_snapshot`.
3. **Approved question gate** — when `School.validation_workflow_enabled=True`, only `APPROVED` questions enter paper selection.
4. **Generation service boundary** — keep LLM/bank generation logic inside `generation/`; resolve via `generation.factory.get_generation_service()`.
5. **Scoped querysets & audit logging** — enforce tenant scoping and log state changes with `core.audit.log_action()`.
6. **Super Admins never receive notifications** — enforced in `core/notifications.py` and `NotificationContext.tsx`.
7. **Known gaps to keep in mind**:
   - `POST/GET /api/ingest/cache/gemini/` currently has `authentication_classes=[]` and `permission_classes=[]`.
   - `frontend/api/send-email.js` contains hardcoded fallback credentials; rely on env vars in production and remove hardcoded fallbacks.
   - `document_ai_worker/cli_extractor.py` imports `re` inside `download_file()` rather than module scope, which affects the Gemini rescue block when triggered.
   - `document_ai_worker/engine/document_classifier.py` defaults `GEMINI_MODEL` to `gemini-2.0-flash`, while `gemini_client.py` defaults to `gemini-3.8-flash` and `settings/base.py` defaults `GEMINI_MODEL_NAME` to `gemini-3.5-flash-lite`.

---

## Environment Variables Reference

```env
# Django core
SECRET_KEY=
DEBUG=False
ALLOWED_HOSTS=yourdomain.com
DATABASE_URL=postgres://...
CONN_MAX_AGE=60
CONN_HEALTH_CHECKS=True
DB_CONNECT_TIMEOUT=10
REDIS_URL=
CACHE_TIMEOUT=300
LOG_LEVEL=INFO
FRONTEND_URL=https://question-gen-alpha.vercel.app
CORS_ALLOWED_ORIGINS=https://question-gen-alpha.vercel.app

# Throttling
THROTTLE_ANON_RATE=120/minute
THROTTLE_USER_RATE=1200/minute
THROTTLE_AUTH_RATE=15/minute
THROTTLE_EXAM_SUBMIT_RATE=10/minute

# Generation & AI providers
GENERATION_SERVICE_BACKEND=seeded_bank
GEMINI_API_KEY=
GEMINI_MODEL_NAME=gemini-3.5-flash-lite
GROQ_API_KEY=
GROQ_MODEL_NAME=openai/gpt-oss-120b
DISABLE_MATHJAX_SVG=0

# Email (password reset; console backend used if unset)
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
DEFAULT_FROM_EMAIL=noreply@questiongen.local

# Document Ingestion, Drive & Worker
DOCUMENT_EXTRACTOR_BACKEND=auto
DOCUMENT_AI_MICROSERVICE_URL=
GOOGLE_DRIVE_FOLDER_ID=
GOOGLE_DRIVE_USER_TOKEN_FILE=google_drive_token.json
GOOGLE_DRIVE_USER_TOKEN_JSON=
STORE_DIAGRAMS_LOCAL=False
GITHUB_DISPATCH_TOKEN=
GITHUB_DISPATCH_REPO=queraai/QuestionGen
DISPATCH_REF=main
BACKEND_BASE_URL=https://your-backend.onrender.com
INGESTION_WEBHOOK_SECRET=
MAX_CONCURRENT_DISPATCHES=2
LEGACY_REVIEW_REQUIRED=True
TOC_V2_ENABLED=False

# Frontend (frontend/.env)
VITE_API_BASE_URL=https://your-backend.onrender.com
```

---

## Test Suites Summary

| Area | Files | Tests | Command |
|---|---:|---:|---|
| `attempts` | 7 | 71 | `python manage.py test attempts` |
| `content` | 2 | 16 | `python manage.py test content` |
| `content_ingestion` | 1 | 42 | `python manage.py test content_ingestion` |
| `core` | 2 | 22 | `python manage.py test core` |
| `generation` | 3 | 54 | `python manage.py test generation` |
| `papers` | 5 | 72 | `python manage.py test papers` |
| `pyq` | 1 | 10 | `python manage.py test pyq` |
| `schools` | 2 | 17 | `python manage.py test schools` |
| `users` | 2 | 44 | `python manage.py test users` |
| **Django Total** | **25** | **348** | `python manage.py test` |
| `eval` unit tests | 6 | 55 | `python -m unittest discover -s eval -p "test_*.py"` *(46 run in CI)* |
| Golden harness | 3 active PDFs | — | `python -m eval.run --mode fast` |

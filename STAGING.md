# STAGING.md — Setting Up the Staging Environment

> Do NOT repoint the production Render service. This guide creates a **second, independent**
> Render web service and a separate Neon database branch for staging.

---

## Free-Tier Limits (reference)

| Service | Free Tier |
|---------|-----------|
| Render Web Service | 750 instance-hours/month (shared across all free services on the account) |
| Render Database | No free PostgreSQL — use Neon |
| Neon | 1 project, up to 10 branches, 0.5 GB storage, 190 compute-hours/month |
| GitHub Actions | 2,000 min/month for private repos (unlimited for public repos) |

> Keep staging set to sleep when idle (Render default) so production and staging do not exhaust the shared 750 instance-hour pool.

---

## Step 1 — Create the Neon Staging Branch

1. Go to https://console.neon.tech → select your project → **Branches**.
2. Click **+ Create Branch**:
   - **Branch name**: `staging`
   - **Branch from**: `main`
3. Copy the **connection string** for the `staging` branch (`postgresql://user:password@ep-xxx.aws.neon.tech/neondb?sslmode=require`).

---

## Step 2 — Create the Second Render Service

1. Go to https://dashboard.render.com → **New → Web Service**.
2. Connect your GitHub repo (`queraai/QuestionGen`).
3. Configure:
   - **Name**: `questiongen-staging`
   - **Branch**: `staging`
   - **Runtime**: Python 3
   - **Build Command**: `./build.sh` *(installs `requirements.txt`, optional `papers/mathjax_worker` Node deps, runs `collectstatic`, and applies `migrate`)*
   - **Start Command**: `gunicorn question_generation_system.wsgi:application --workers 1 --threads 4 --worker-class gthread --timeout 300 --bind 0.0.0.0:$PORT` *(matches `Procfile`)*
   - **Instance Type**: Free
4. Click **Create Web Service**.

---

## Step 3 — Set Environment Variables on the Staging Service

In Render → `questiongen-staging` → **Environment**, configure:

| Variable | Value |
|----------|-------|
| `DATABASE_URL` | Neon **staging** branch connection string from Step 1 |
| `SECRET_KEY` | Unique secret (`python -c "import secrets; print(secrets.token_hex(50))"`) |
| `DJANGO_SETTINGS_MODULE` | `question_generation_system.settings.prod` *(NOT `.production`)* |
| `DEBUG` | `False` |
| `ALLOWED_HOSTS` | `questiongen-staging.onrender.com` *(also auto-appends `RENDER_EXTERNAL_HOSTNAME` and `.onrender.com` in `settings.prod`)* |
| `FRONTEND_URL` | Staging Vercel URL (e.g. `https://question-gen-staging.vercel.app`) |
| `CORS_ALLOWED_ORIGINS` | Staging Vercel URL (all `https://*.vercel.app` origins are also allowed by regex in `settings.prod`) |
| `BACKEND_BASE_URL` | `https://questiongen-staging.onrender.com` |
| `DISPATCH_REF` | `staging` |
| `GITHUB_DISPATCH_TOKEN` | GitHub PAT with `workflow` scope |
| `GITHUB_DISPATCH_REPO` | `queraai/QuestionGen` |
| `INGESTION_WEBHOOK_SECRET` | Unique random secret (`python -c "import secrets; print(secrets.token_hex(32))"`) |
| `GENERATION_SERVICE_BACKEND` | `llm` (or `seeded_bank` for bank-only) |
| `GEMINI_API_KEY` | Same or dedicated Gemini API key |
| `GEMINI_MODEL_NAME` | `gemini-3.5-flash-lite` (default) |
| `GROQ_API_KEY` | Optional Groq failover key |
| `GROQ_MODEL_NAME` | `openai/gpt-oss-120b` (default) |
| `GOOGLE_DRIVE_FOLDER_ID` | Separate **staging** Drive folder ID |
| `GOOGLE_DRIVE_USER_TOKEN_JSON` | OAuth2 personal Drive token JSON (or file path via `GOOGLE_DRIVE_USER_TOKEN_FILE`) |
| `REDIS_URL` | Optional Redis DSN (falls back to `LocMemCache` if omitted) |
| `TOC_V2_ENABLED` | `False` (default) |
| `LEGACY_REVIEW_REQUIRED` | `True` (default) |

> **Note on `INGESTION_WEBHOOK_SECRET`**: GitHub Actions reads `secrets.INGESTION_WEBHOOK_SECRET` from repository secrets. If staging uses a different secret than production, either share the repo secret or configure a GitHub Environment secret for `staging`.

---

## Step 4 — Verify Migrations & Health

`build.sh` runs `python manage.py migrate` automatically on deploy. To run manually from the Render shell:

```bash
python manage.py migrate --database=default
python manage.py system_smoke_test --verbose
```

Check health endpoints:

```bash
curl https://questiongen-staging.onrender.com/api/health/
curl https://questiongen-staging.onrender.com/api/health/readiness/
```

---

## Step 5 — How the Staging Dispatch Flow Works

```text
Staging Render service            GitHub Actions                  Staging Render service
(DISPATCH_REF=staging)     →     workflow_dispatch               (BACKEND_BASE_URL=staging)
                                   ref: staging           →      POST /api/ingest/jobs/<id>/webhook/
                                   ↓ checks out
                                   staging branch
                                   ↓ runs cli_extractor.py
```

1. Staging Django calls `RemoteAiMicroserviceExtractor.dispatch_extraction()` in `content_ingestion/extractors/remote_client.py`.
2. It posts to `POST /repos/queraai/QuestionGen/actions/workflows/document_ai_extractor.yml/dispatches` with `{"ref": "staging", "inputs": {"job_id": ..., "pdf_url": ..., "callback_url": "https://questiongen-staging.onrender.com/api/ingest/jobs/<id>/webhook/", "document_kind": ...}}` (falls back to `repository_dispatch` on HTTP 422).
3. GitHub Actions checks out `staging` and runs `document_ai_worker/cli_extractor.py`.
4. The worker signs payloads with HMAC-SHA256 (`X-Ingestion-Timestamp` + `X-Ingestion-Signature`) and posts progress, page batches (`BATCH_PAGES`), and completion callbacks back to `/api/ingest/jobs/<id>/webhook/`.

---

## Step 6 — Verify End-to-End

1. Upload a PDF via `/dataset-ingestion` on the staging frontend (or `POST /api/ingest/jobs/`).
2. Confirm a `document_ai_extractor.yml` run starts on the `staging` branch in GitHub Actions.
3. Confirm the `IngestionJob` status progresses to `COMPLETED` and extracted pages appear at `/api/ingest/jobs/<id>/pages/`.
4. Run `GET /api/health/readiness/` to verify DB, cache, disk space, and AI configuration.

---

## Useful Commands

```bash
# Generate a new random INGESTION_WEBHOOK_SECRET
python -c "import secrets; print(secrets.token_hex(32))"

# Generate a new SECRET_KEY
python -c "import secrets; print(secrets.token_hex(50))"

# Validate production settings locally
DJANGO_SETTINGS_MODULE=question_generation_system.settings.prod python manage.py check
```

---

## Notes

- No extra paid services or separate GitHub Actions account are required.
- Running `seed_demo_users` on staging requires `--force` because `DEBUG=False`.
- Remember to keep production and staging `GOOGLE_DRIVE_FOLDER_ID` and Neon branches strictly separated.

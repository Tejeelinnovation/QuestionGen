# Document AI Worker (`document_ai_worker/`)

Standalone PDF extraction microservice and GitHub Actions CLI worker for academic textbooks, single chapters, newspapers, worksheets, and handwritten notes. Runs either as an ephemeral **GitHub Actions** job (`cli_extractor.py`), a Docker container on **Hugging Face Spaces (16 GB RAM Free Tier)** (`app.py`), or locally.

---

## Architecture & Engine Modules (`engine/`, 17 files)

| Module | Responsibility |
|---|---|
| `docling_pipeline.py` | IBM Docling (`DocLayNet`) layout/table extraction with multi-process chunking and high-DPI figure clipping fallback |
| `textbook_pipeline.py` | Rule-based pedagogical extractor (Activity, Solved Example, Exercise, Definition, Summary, Caption), column clustering, caption pairing |
| `handwriting_pipeline.py` | Gemini Vision handwriting OCR with EasyOCR/Tesseract fallback (supports Urdu/Arabic RTL, Hindi, Sanskrit, English) |
| `marker_pipeline.py` | Optional `marker_single` CLI wrapper (Surya + Texify) |
| `latex_ocr_engine.py` | RapidLaTeXOCR (ONNX Runtime CPU) + `sanitize_latex()` |
| `document_classifier.py` | Multilingual evidence-based classifier (`NEWSPAPER`, `MAGAZINE`, `WORKSHEET_OR_EXAM`, `FULL_BOOK`, `SINGLE_CHAPTER`, `NOTES`/`HANDWRITTEN_NOTES`, `UNKNOWN`); teacher metadata overrides; Gemini fallback when confidence `<0.60` |
| `page_router.py` | Fast PyMuPDF per-page probe (`digital_text`/`scanned_printed`/`handwriting`/`image_only`/`blank`/`mixed`), script & legacy-font detection |
| `toc_extractor.py` | Multi-stage TOC extractor: PDF bookmarks → Gemini → multilingual regex with Devanagari/Gujarati numeral normalization and offset calibration (behind `TOC_V2_ENABLED=0`) |
| `ast_font_engine.py` | AST syllable grammar engine for KrutiDev/DevLys/Walkman-Chanakya/Shree-Lipi/Shivaji/Akruti legacy fonts |
| `legacy_font_converter.py` | Deterministic glyph remapper for 8-bit Indian legacy fonts |
| `text_cleaner.py` | Drop-cap merge, hyphenated line-break join, leaked glyph stripping, short-fragment filtering, glued-word detection |
| `layout_analyzer.py` | Top-left PDF-point bbox normalization, column clustering, newspaper article grouping, `dhash` image dedup, caption pairing |
| `gemini_client.py` | Singleton `GeminiClient` (default `gemini-3.8-flash`), `ListModels` startup validation, memory+disk+Neon API cache, `temp=0.0`, `0.5s` rate limit, per-job `GEMINI_CALL_CAP=20` |
| `drive_uploader.py` | Thread-safe (`threading.local`) Google Drive uploader (`drive.file` scope) |
| `storage.py` | Pluggable `StorageBackend` ABC + `GoogleDriveStorageBackend` |
| `schema.py` | Pydantic v2 schemas (`ExtractionRequest`, `ExtractionResponse`, `ChapterSchema`, `ArticleSchema`, `SectionSchema`) |

Also includes `resources/hindi_wordlist.txt`, `cli_extractor.py` (batch/resume/webhook runner), `app.py` (FastAPI server), `Dockerfile` (`python:3.11-slim`, non-root `appuser`, port `7860`), and `requirements.txt`.

---

## FastAPI Endpoints (`app.py`)

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | Service status and engine metadata |
| `GET` | `/health` | `{"status": "healthy"}` |
| `POST` | `/extract` | JSON `ExtractionRequest` (`job_id`, `title`, `document_kind`, `pdf_url`, `callback_url`, `max_pages`); optional async HMAC-SHA256 webhook callback |
| `POST` | `/extract-upload` | Multipart upload (`file`, `job_id`, `document_kind="AUTO"`, optional `max_pages`) |

Interactive Swagger docs are served at `/docs`.

---

## Execution Modes

### 1. GitHub Actions Runner (Primary Async Mode)
Triggered by Django via `.github/workflows/document_ai_extractor.yml` (`workflow_dispatch` on `DISPATCH_REF`, with `repository_dispatch` fallback on HTTP 422):
- Runs `PYTHONPATH=.:document_ai_worker python document_ai_worker/cli_extractor.py` on `ubuntu-latest` (Python 3.12, CPU PyTorch, Tesseract 7 languages, cached Docling/HuggingFace/EasyOCR/RapidLaTeXOCR models, 60-min timeout).
- **Guards**: ≤100 MB, `%PDF-` magic bytes, ≤250 pages, `MAX_JOB_SECONDS=1800`.
- **Resumption**: Sends initial `PROGRESS` POST to receive `stored_pages`, extracts only missing pages via a PyMuPDF subset PDF, and remaps `page_number` back (`partial_pages: true`).
- **Batching & Retries**: Streams `BATCH_PAGES` in chunks of `15` (when `>10` pages). Signs callbacks with HMAC-SHA256 (`X-Ingestion-Timestamp`, `X-Ingestion-Signature: sha256=...`, `X-Idempotency-Key`) and retries up to `8` times (`[5, 10, 15, 20, 25, 30, 30, 30]s` ≈ 165s wait for Render cold starts).
- **Parallel Drive Uploads**: Filters tiny `<400B` icons and uploads diagrams across up to `12` threads, stripping base64 `image_data` from webhook payloads.

### 2. Hugging Face Spaces (Docker, 16 GB RAM Free Tier)
1. Create a Docker Blank Space (CPU Basic, 2 vCPU / 16 GB RAM).
2. Upload `Dockerfile`, `requirements.txt`, `app.py`, `resources/`, and the entire `engine/` folder.
3. Once running, set `DOCUMENT_AI_MICROSERVICE_URL=https://<username>-<space>.hf.space` in Django/Render.

### 3. Local Development

```bash
cd document_ai_worker
pip install -r requirements.txt
uvicorn app:app --reload --port 7860
```

---

## Environment Variables

- **Gemini & Cache**: `GEMINI_API_KEY`, `GEMINI_MODEL` (`gemini-3.8-flash` in `gemini_client.py`), `GEMINI_CALL_CAP` (`20`), `BACKEND_BASE_URL` (remote Neon Gemini cache API), `TEMP`
- **Webhooks & Drive**: `INGESTION_WEBHOOK_SECRET`, `DRIVE_TOKEN_JSON`, `DRIVE_FOLDER_ID`
- **Pipeline Tuning**: `USE_DOCLING` (`1`), `DOCLING_FORCE_FULL_PAGE_OCR`, `DOCLING_MAX_WORKERS`, `TESSERACT_LANGS`, `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `ORT_INTRA_OP_NUM_THREADS`
- **Feature Flags**: `LEGACY_REVIEW_REQUIRED` (`true`), `TOC_V2_ENABLED` (`0`)

---

## Known Notes

- `engine/document_classifier.py` currently defaults `GEMINI_MODEL` to `"gemini-2.0-flash"`, while `engine/gemini_client.py` defaults to `"gemini-3.8-flash"` (and Django `settings/base.py` defaults `GEMINI_MODEL_NAME` to `"gemini-3.5-flash-lite"`).
- `cli_extractor.py` imports `re` inside `download_file()` rather than at module scope, which will raise `NameError` inside the Gemini quality-gate rescue block if triggered.
- On Google's free Gemini API tier, submitted prompts and outputs may be used by Google per their free-tier terms.

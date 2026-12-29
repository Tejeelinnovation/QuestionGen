# Evaluation Harness Documentation (`eval/`)

Golden sample dataset, regression checking harness, metrics changelog, and unit test suites for the Document Ingestion & Extraction pipeline.

---

## 1. Directory Structure

```text
eval/
├── golden/
│   ├── MANIFEST.json             # Sample metadata, SHA-256 checksums, candidate local paths
│   ├── newspaper_36p/            # Active: Times of India 36p broadsheet (sample.pdf + expected.json)
│   ├── single_chapter/           # Active: NCERT Class 11 Sociology Ch. 1 (sample.pdf + expected.json)
│   ├── hindi_gujarati_book/      # Active: NCERT Class 11 Hindi Antara Ch. 1 (sample.pdf + expected.json)
│   ├── clean_textbook/           # Placeholder (expected.json + README.md; awaiting PDF)
│   ├── worksheet/                # Placeholder (expected.json + README.md; awaiting PDF)
│   ├── scanned_book/             # Placeholder (expected.json + README.md; awaiting PDF)
│   ├── handwritten_sheet/        # Placeholder (expected.json + README.md; awaiting PDF)
│   └── magazine/                 # Placeholder (expected.json + README.md; awaiting PDF)
├── synthetic/
│   └── synthetic_textbook_with_toc.pdf
├── generate_synthetic_book.py    # Synthetic textbook PDF generator
├── METRICS.md                    # Metric definitions, baseline reconciliation & changelog
├── run.py                        # Evaluation runner & threshold regression guard
├── thresholds.json               # Regression tolerance configuration
├── test_harness.py               # 22 tests: classifier, metrics, confusion matrix, guard
├── test_text_cleaner.py          #  9 tests: drop-caps, line joins, fragments, glued words
├── test_legacy_font_lines.py     #  7 tests: legacy Indic font mapping & nuktas
├── test_gemini_hardening.py      #  6 tests: startup checks, call cap, DB cache persistence
├── test_gemini_retry.py          #  6 tests: rate limits, backoff, fallback handling
└── test_toc_v2.py                #  5 tests: multilingual TOC regex & offset calibration
```

> `eval/results/` is created automatically on non-`--no-save` runs and is not committed when empty.

---

## 2. Managing Golden Sample PDFs

Large PDF binaries are ignored by Git. Refer to `eval/golden/MANIFEST.json` for expected filenames, SHA-256 checksums, and candidate local paths. Place each PDF at `eval/golden/<sample_name>/sample.pdf` (currently `newspaper_36p`, `single_chapter`, and `hindi_gujarati_book` have `sample.pdf` present).

---

## 3. Running the Evaluation Harness

```bash
# Fast mode (default): structure/layout/bbox checks without raster diagram pixel rendering
python -m eval.run --mode fast

# Full mode: enables raster diagram rendering
python -m eval.run --mode full

# Single sample
python -m eval.run --sample newspaper_36p

# Skip saving results JSON & regression check
python -m eval.run --no-save
```

---

## 4. Running Unit Tests

```bash
# All 55 eval unit tests across 6 files
python -m unittest discover -s eval -p "test_*.py"

# Exact subset executed in CI (.github/workflows/ci_eval.yml — 46 tests)
python -m unittest eval.test_harness eval.test_legacy_font_lines eval.test_gemini_retry eval.test_toc_v2 eval.test_gemini_hardening

# Django ingestion app tests (42 tests)
python manage.py test content_ingestion
```

> **CI note**: `.github/workflows/ci_eval.yml` runs on `push`/`pull_request` to `staging` and `main` (Python 3.12, `ubuntu-latest`, Tesseract `hin`+`guj`). It currently omits `eval.test_text_cleaner` (9 tests).

---

## 5. Regression Thresholds (`eval/thresholds.json`)

| Metric | Max Allowed Regression |
|---|---|
| `max_doc_type_accuracy_drop` | `0.00` |
| `max_toc_precision_drop` | `0.05` |
| `max_toc_recall_drop` | `0.05` |
| `max_page_range_accuracy_drop` | `0.05` |
| `max_garbage_rate_increase` | `0.03` |
| `max_empty_page_count_increase` | `0` |
| `max_tiny_image_count_increase` | `5` |
| `max_needs_review_rate_increase` | `0.05` |
| `max_runtime_increase_pct` | `0.50` |

See [`METRICS.md`](METRICS.md) for mathematical definitions and standardized baselines.

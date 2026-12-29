# Evaluation Metrics & Baselines Changelog

This document maintains an auditable record of metric definitions, baseline evolutions, and reconciliation across the Document Ingestion & Extraction pipeline.

---

## 1. Reconciliation of Needs-Review Figures

A notable discrepancy was observed between early Phase 1.5 runs (13.9% needs-review on `newspaper_36p`) and later runs. Below is the causal reconciliation:

| Run Timestamp | Run Context | `newspaper_36p` Needs-Review | `hindi_gujarati_book` Needs-Review | Root Cause of Metric Value |
| :--- | :--- | :--- | :--- | :--- |
| **`20261005_150028`** | Phase 1.5 Initial Run | **13.9%** (5/36 pages) | **4.5%** (1/22 pages) | Naive empty check flagged 5 full-page newspaper display ads (`raw_text == ""`). |
| **`20261005_154008`** | Classifier Refactor Check | **50.0%** (18/36 pages) | **90.9%** (20/22 pages) | Classifier confidence dropped to 0.55 (`<0.60` threshold). In `hindi_gujarati_book`, 20 legacy-font pages were quarantined before remap was wired. |
| **`20261005_154418`** | Phase 2 Router Active | **2.8%** (1/36 pages) | **0.0%** (0/22 pages) | `PageRouter` classified display ads as `image_only` (exempt from empty penalty). Only Page 1 masthead was flagged. |
| **`20261005_164842`** | Phase 3+4 Text Cleaner | **5.6%** (2/36 pages) | **0.0%** (0/22 pages) | Quality gate added `quality_score < 0.70`. Page 22 (dense classifieds) scored 0.68 → Page 1 + Page 22 flagged (2/36). |
| **`20261005_170604`** | Strict Quarantine Trial | **5.6%** (2/36 pages) | **4.5%** (1/22 pages) | Page 18 split span `'Vf'` triggered unmapped-byte quarantine. |
| **`20261005_171034`** | Verified Span Merging | **5.6%** (2/36 pages) | **0.0%** (0/22 pages) | Adjacent legacy spans merged before remap; `Vf^;k` resolved to `टट्टियाँ`. All 20 Hindi pages remapped with 0 unmapped bytes. |

---

## 2. Metric Definition Changes

### Metric A: `garbage_rate`
- **v1.0 (Phase 1)**: Non-ASCII ratio — broken for legitimate Indic Unicode scripts (Devanagari/Gujarati scored 100% garbage).
- **v2.0 (Current)**: Script-aware invalid glyph ratio across Latin (`\u0020-\u007e`), Devanagari (`\u0900-\u097f`), Gujarati (`\u0a80-\u0aff`), and common typography marks:
  $$\text{garbage} = \frac{\text{count of unmapped / invalid glyphs or replacement chars}}{\text{total characters}}$$

### Metric B: `empty_page_count`
- **v1.0 (Phase 1)**: Any page with `len(raw_text.strip()) == 0`.
- **v2.0 (Current)**: Excludes pages classified as `image_only` or `blank`. Only counts empty pages expected to contain readable text (`digital_text`, `scanned_printed`, `mixed`).

### Metric C: `needs_review_rate`
- **v1.0 (Phase 1)**: Flagged pages with `raw_text == ""` or `garbage_rate > 0.20`.
- **v2.0 (Current)**: A page sets `needs_review = True` if any of the following hold:
  1. `page_quality_score < 0.70` (character density, line continuity, punctuation ratio, glued words).
  2. `page_decision.needs_review == True` (unsupported handwriting without Gemini key, corrupted legacy fonts without OCR/remap, or unmapped legacy bytes).
  3. `document_classification_confidence < 0.60`.
  $$\text{needs\_review\_rate} = \frac{\text{count of flagged pages}}{\text{total pages}}$$

### Metric D: `tiny_images`
- **v1.0 (Phase 1)**: Counted raw PDF object xrefs with bbox `< 60px`.
- **v2.0 (Current)**: Counts `SectionSchema` output items where `type == "DIAGRAM"` and rendered dimensions are `< 60px`.

---

## 3. Recomputed Baselines (Standardized v2.0 Definitions)

| Golden Sample | Doc Kind | Pages | Engine | Script-Aware Garbage | Empty Pages | Needs-Review Rate |
| :--- | :--- | ---: | :--- | ---: | ---: | :--- |
| **`newspaper_36p`** | `NEWSPAPER` | 36 | `TextbookPipeline` | 0.68% | 0 | 5.6% (p1 masthead, p22 classifieds) |
| **`hindi_gujarati_book`** | `SINGLE_CHAPTER` | 22 | `TextbookPipeline` (Legacy Remap) | 0.15% | 0 | 0.0% (all 20 legacy pages verified) |
| **`single_chapter`** | `SINGLE_CHAPTER` | 20* | `TextbookPipeline` | 0.00% | 0 | 0.0% (clean textbook) |

> \*`eval/golden/MANIFEST.json` records `single_chapter` (`kesy101.pdf`) as **20 pages** (`4,474,983` bytes). Earlier revisions of this table listed `23`; verify the actual page count when re-running `python -m eval.run --mode fast` to save a fresh `eval/results/<timestamp>.json`.

---

## 4. Regression Guard Thresholds

Configured in `eval/thresholds.json`:
- `max_doc_type_accuracy_drop`: `0.00`
- `max_toc_precision_drop`: `0.05`
- `max_toc_recall_drop`: `0.05`
- `max_page_range_accuracy_drop`: `0.05`
- `max_garbage_rate_increase`: `0.03`
- `max_empty_page_count_increase`: `0`
- `max_tiny_image_count_increase`: `5`
- `max_needs_review_rate_increase`: `0.05`
- `max_runtime_increase_pct`: `0.50`

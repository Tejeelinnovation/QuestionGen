# Generation Service (`generation/`)

The `generation` app is the pure service boundary for question retrieval, AI question generation, multilingual fidelity, LaTeX validation, duplicate detection, and proficiency-tier paper variant assembly. It has **no database models, views, URLs, or management commands** (except the standalone `exam_orchestrator.py` CLI script).

---

## Service Registry & Factory (`generation/factory.py`)

Resolution is driven by `settings.GENERATION_SERVICE_BACKEND` (default `"seeded_bank"`):

| Backend Key | Class | Behavior |
|---|---|---|
| `seeded_bank` | `SeededBankGenerationService` | Filters active `content.models.Question` rows via `content.filters.filter_questions()`, enforces `APPROVED` gate when enabled, and allocates quotas via `papers.selection.select_questions_for_quota()`. |
| `llm` / `gemini` | `LLMQuestionGenerationService` | Generates structured questions from source text/PDF chunks via Gemini (primary) with automatic Groq failover, quota telemetry, language-drift repair, deduplication, and LaTeX validation. |

```python
from generation.factory import get_generation_service

service = get_generation_service()  # uses settings.GENERATION_SERVICE_BACKEND
drafts = service.generate_questions(chapter_id=1, constraints={"difficulty": "EASY", "quantity": 5})
```

Register additional backends using `register_generation_service(name, cls)` or adding them to `_BACKENDS` in `generation/factory.py`.

---

## Modules Overview

| File | Responsibility |
|---|---|
| `interfaces.py` | `QuestionDraft` dataclass (parity with `content.models.Question`, plus `diagram`, bilingual companion fields `question_text_en` / `options_en` / `correct_answer_en`, `language_meta`, `to_dict()`, `from_question()`) and abstract `QuestionGenerationService`. |
| `factory.py` | Backend registry (`seeded_bank`, `llm`, `gemini`) and `get_generation_service()`. |
| `services/seeded_bank.py` | `SeededBankGenerationService` wrapping the persisted question bank. |
| `services/llm_generation.py` | `SYSTEM_GENERATION_PROMPT` and `LLMQuestionGenerationService` (page chunking, sectional batching, source translation, Gemini → Groq failover, language-drift repair, inter-batch & DB deduplication, shortfall backfill, JSON/LaTeX repair, post-parse MathJax validation). |
| `services/language_service.py` | Zero-dependency registry of **15 supported languages** (`en`, `gu`, `hi`, `sa`, `mr`, `ur`, `ar`, `fa`, `bn`, `ta`, `te`, `kn`, `ml`, `pa`, `or`; RTL flags for `ur`/`ar`/`fa`), script/marker disambiguation, bilingual headers, `detect_answer_language()` (incl. `hinglish`/`gujlish`), `validate_question_language()`, `compute_translation_stats()`. |
| `services/latex_validator.py` | Deterministic `sanitize_latex_text()`, `validate_latex_syntax()`, `safe_truncate_latex()`, and `validate_question_latex(use_mathjax=True)` (calls `papers.services.math_renderer.validate_text_math_blocks`). |
| `services/tier_variant_engine.py` | `TIER_CALIBRATION_PROFILES` for tiers `1–10` (`EASY`/`BEGINNER` 1–3, `MEDIUM`/`INTERMEDIATE` 4–7, `HARD`/`ADVANCED` 8–10), `shuffle_mcq_options()`, `ParaphraseAndInversionService` (batched Groq/Gemini paraphrasing, selective Q↔A inversion, sibling calibration), and combinatorial `VariantPaperBuilder` (1–250 unique sets). |
| `token_budget.py` | `ModelProfile`, `TokenBudgetReport`, `TokenBudgetManager` with LaTeX/non-ASCII-aware token estimation, sliding-window chunking (handles Hindi danda `।`), and tiered item pruning (`FORMULA`/`DEFINITION`/`SOLVED_EXAMPLE` preserved first). |
| `duplicate_detector.py` | `DuplicateMatch` and `DuplicateQuestionDetector` (default threshold `0.80`): normalized hash, stemming, Jaccard/overlap/`SequenceMatcher`, bigram & MCQ option similarity. |
| `exam_orchestrator.py` | Standalone CLI script for end-to-end PDF harvest → 100-mark generation → finalized `Paper`/`PaperVersion` persistence (`python generation/exam_orchestrator.py --target <preset>`). |

---

## LLM Provider Routing & Resilience

`LLMQuestionGenerationService` reads provider configuration from `settings` (with `os.getenv("GEMINI_API_KEY")` fallback) and delegates model chains, cooldowns, and daily usage telemetry to `core.ai_quota`:

- **Primary**: Gemini `v1beta/models/{model}:generateContent` (`GEMINI_MODEL_NAME`, default `gemini-3.5-flash-lite`, `temperature=0.2`, `response_mime_type=application/json`). Automatically fails over across ready fallback models (`gemini-3.5-flash-lite`, `gemini-3.5-flash`, `gemini-3.1-flash-lite`, `gemini-3-flash-preview`, `gemini-3.6-flash`, `gemini-3.8-flash`) on HTTP `429`/`503`/timeouts.
- **Secondary / Failover**: Groq (`GROQ_API_KEY`, default `openai/gpt-oss-120b`; fallback pool `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`), used automatically during Gemini outages or for paraphrasing via `call_paraphrase_provider()`.
- **LaTeX & JSON Repair**: `_sanitize_json_latex_backslashes()`, `_clean_latex_string()`, and 5-step `_robust_latex_json_repair()` prevent `\text`/`\frac`/`\rightarrow`/`\beta`/`\neq` control-character corruption. Post-parse issues are recorded in draft metadata (`math_validation_issues`, `needs_math_review`).
- **Cancellation**: Respects `papers.services.job_utils` cooperative cancellation (`sleep_with_cancel`).

---

## Running Tests

```bash
python manage.py test generation
```

Test suites (`54` tests across 3 files):
- `generation/tests.py` (`40` tests)
- `generation/tests_language_service.py` (`9` tests)
- `generation/tests_bilingual_generation.py` (`5` tests)

---

## Adding a New Backend

1. Implement a subclass of `QuestionGenerationService` returning `list[QuestionDraft]` (e.g. `generation/services/custom_backend.py`).
2. Register it in `_BACKENDS` in `generation/factory.py` (or call `register_generation_service()`).
3. Set `GENERATION_SERVICE_BACKEND=<your_key>` in `.env`.

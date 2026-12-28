"""
Fast In-Memory PDF Harvester Service.

Extracts text, chapter headings, and embedded figures from teacher-uploaded PDFs in 1-3 seconds.
Generates lightweight base64 thumbnails for frontend preview and handles selective
upload to Google Drive subfolder 'paper_creation_diagrams/'.
"""

from __future__ import annotations

import base64
import gc
import io
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

import pymupdf  # PyMuPDF
from django.core.cache import cache
from PIL import Image, ImageStat

from content_ingestion.storage.drive_client import GoogleDriveClient
from document_ai_worker.engine.legacy_font_converter import (
    convert_page_spans_to_unicode,
    is_legacy_font,
)
from document_ai_worker.engine.text_cleaner import (
    detect_caesar_shift,
    unshift_ncert_text,
)

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 3600  # 1 hour inspection cache


class PdfInspectionService:
    """
    Handles fast inspection of teacher-uploaded PDFs:
    - In-memory text extraction
    - High-speed embedded image harvesting with size filtering
    - Nearby text caption detection
    - Selective Google Drive upload for chosen exam diagrams
    """

    MIN_IMAGE_WIDTH = 120
    MIN_IMAGE_HEIGHT = 120
    THUMBNAIL_MAX_SIZE = (320, 240)

    # In-memory fast cache to serve proxy diagram requests without disk latency
    _high_res_cache: Dict[str, bytes] = {}
    _inspection_cache: Dict[str, Dict[str, Any]] = {}

    # Concurrency control: limits active in-memory PDF parsing to 1 document at a time
    # on low-memory servers (e.g. 512MB RAM free tier), queueing simultaneous teacher uploads
    # without crashing or running out of memory.
    _inspection_semaphore = threading.Semaphore(1)
    _upload_locks: Dict[str, threading.Lock] = {}
    _upload_locks_guard = threading.Lock()

    @classmethod
    def _get_upload_lock(cls, inspection_id: str) -> threading.Lock:
        with cls._upload_locks_guard:
            if inspection_id not in cls._upload_locks:
                cls._upload_locks[inspection_id] = threading.Lock()
            return cls._upload_locks[inspection_id]

    @classmethod
    def _is_valid_diagram_image(cls, image_bytes: bytes, width: int, height: int) -> bool:
        """
        Filters out solid black rectangles, blank page scans, uniform color tints,
        and low-variance background overlays.
        """
        try:
            with Image.open(io.BytesIO(image_bytes)) as pil_img:
                rgb_img = pil_img.convert("RGB")
                stat = ImageStat.Stat(rgb_img)

                # Channel variance / standard deviation
                max_std = max(stat.stddev) if stat.stddev else 0.0
                avg_mean = sum(stat.mean) / 3.0 if stat.mean else 128.0

                # 1. Flat/Solid Color Box: standard deviation < 7 means no visual content
                if max_std < 7.0:
                    return False

                # 2. Solid Black / Dark Box: low brightness (< 25) with low variance
                if avg_mean < 25.0 and max_std < 20.0:
                    return False

                # 3. Solid White / Blank Box: very high brightness (> 248) with low variance
                if avg_mean > 248.0 and max_std < 12.0:
                    return False

                # 4. Full-page background scans (e.g. 2480x3508 page masks with little contrast)
                if (width >= 1600 or height >= 2000) and max_std < 25.0:
                    return False

                return True
        except Exception as e:
            logger.debug(f"Image validation exception: {e}")
            return True

    @classmethod
    def _shrink_mupdf_store(cls) -> None:
        """Release MuPDF's internal decoded image/glyph store so 512 MB RAM stays flat."""
        try:
            pymupdf.TOOLS.store_shrink(100)
        except Exception:
            pass
        gc.collect()

    @classmethod
    def _get_gemini_api_key(cls) -> str:
        try:
            from django.conf import settings
            django_key = getattr(settings, "GEMINI_API_KEY", "") if settings.configured else ""
        except Exception:
            django_key = ""
        return (django_key or os.environ.get("GEMINI_API_KEY", "")).strip()

    @classmethod
    def _render_page_jpeg_b64(cls, page: pymupdf.Page, max_dim_px: int = 1200, quality: int = 82) -> str:
        """Render a single PDF page to a bounded JPEG base64 string and immediately release pixmap RAM."""
        max_dim = max(float(page.rect.width), float(page.rect.height), 1.0)
        scale = min(1.5, float(max_dim_px) / max_dim)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale))
        try:
            try:
                raw_bytes = pix.tobytes("jpeg", jpg_quality=quality)
            except TypeError:
                raw_bytes = pix.tobytes("jpeg")
        finally:
            pix = None
        b64 = base64.b64encode(raw_bytes).decode("utf-8")
        del raw_bytes
        cls._shrink_mupdf_store()
        return b64

    @classmethod
    def _invoke_vision_gemini_json(
        cls,
        *,
        api_key: str,
        prompt: str,
        b64_jpeg: Optional[str] = None,
        b64_jpegs: Optional[List[str]] = None,
        timeout: int = 35,
        feature: str = "pdf_diagram_vision",
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> Optional[Any]:
        """Call Gemini Vision JSON endpoint across healthy fallback chain with 60s cooldown skipping."""
        import requests
        from core.ai_quota import (
            get_active_model_chain,
            record_gemini_call,
            record_model_switch,
            select_ready_models,
        )
        from papers.services.job_utils import JobCancelledError

        images = [img for img in (b64_jpegs if b64_jpegs is not None else [b64_jpeg]) if img]
        if not images:
            return None

        full_chain = get_active_model_chain()[:5]
        models_to_try, all_cooled = select_ready_models(full_chain)
        if all_cooled:
            models_to_try = models_to_try[:2]

        parts: List[Dict[str, Any]] = [{"text": prompt}]
        for img_b64 in images:
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": img_b64}})

        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {"response_mime_type": "application/json", "temperature": 0.1},
        }

        resp_json = None
        for idx_m, model in enumerate(models_to_try):
            if should_cancel and should_cancel():
                raise JobCancelledError("Cancelled by user.")
            if idx_m > 0 or (full_chain and model != full_chain[0]):
                prev_m = models_to_try[idx_m - 1] if idx_m > 0 else full_chain[0]
                record_model_switch(
                    prev_m,
                    model,
                    reason="PDF Vision fallback / cooldown",
                    feature=feature,
                )
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            try:
                res = requests.post(url, json=payload, timeout=timeout)
                if res.status_code == 200:
                    resp_json = res.json()
                    record_gemini_call(
                        model,
                        status="OK",
                        feature=feature,
                        usage_metadata=resp_json.get("usageMetadata") if isinstance(resp_json, dict) else None,
                    )
                    break
                cooldown_s = 600.0 if res.status_code == 404 else (60.0 if res.status_code in (429, 503) else None)
                record_gemini_call(
                    model,
                    status=(
                        "RATE_LIMITED"
                        if res.status_code in (429, 503)
                        else ("NOT_FOUND" if res.status_code == 404 else "ERROR")
                    ),
                    feature=feature,
                    error_message=f"HTTP {res.status_code}",
                    cooldown_seconds=cooldown_s,
                )
            except Exception as net_err:
                record_gemini_call(
                    model,
                    status="ERROR",
                    feature=feature,
                    error_message=str(net_err)[:200],
                    cooldown_seconds=30.0,
                )
                logger.debug(f"Vision model {model} error: {net_err}")

        if not isinstance(resp_json, dict):
            return None
        candidates = resp_json.get("candidates") or []
        if not candidates:
            return None
        cand_parts = (candidates[0].get("content") or {}).get("parts") or []
        raw_text = "".join(p.get("text", "") for p in cand_parts if isinstance(p, dict)).strip()
        if not raw_text:
            return None

        try:
            from generation.services.llm_generation import LLMQuestionGenerationService
            parsed = LLMQuestionGenerationService._robust_latex_json_repair(raw_text)
            if parsed is not None:
                return parsed
        except Exception:
            pass
        try:
            return json.loads(raw_text)
        except Exception:
            return None

    @classmethod
    def _crop_vision_boxes_from_page(
        cls,
        page: pymupdf.Page,
        items: List[Any],
        page_num: int,
        inspection_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Crop normalized [ymin, xmin, ymax, xmax] bounding boxes from a PDF page to disk."""
        results: List[Dict[str, Any]] = []
        for idx, item in enumerate(items or []):
            if not isinstance(item, dict):
                continue
            try:
                box = item.get("box_2d")
                if not box:
                    continue

                flat_coords: List[Any] = []
                def _flatten_box(val: Any) -> None:
                    if isinstance(val, (list, tuple)):
                        for v in val:
                            _flatten_box(v)
                    else:
                        flat_coords.append(val)
                _flatten_box(box)

                if len(flat_coords) != 4:
                    continue

                ymin, xmin, ymax, xmax = [float(c) for c in flat_coords]
                if ymax <= ymin + 15 or xmax <= xmin + 15:
                    continue

                pad_y = 5.0
                pad_x = 5.0
                clip_rect = (
                    pymupdf.Rect(
                        max(0.0, (xmin * page.rect.width / 1000.0) - pad_x),
                        max(0.0, (ymin * page.rect.height / 1000.0) - pad_y),
                        min(page.rect.width, (xmax * page.rect.width / 1000.0) + pad_x),
                        min(page.rect.height, (ymax * page.rect.height / 1000.0) + pad_y),
                    )
                    & page.rect
                )
                if clip_rect.width < 50 or clip_rect.height < 40:
                    continue

                crop_max_dim = max(clip_rect.width, clip_rect.height)
                crop_scale = min(1.66, 1200.0 / max(crop_max_dim, 1.0))
                cropped_pix = page.get_pixmap(clip=clip_rect, matrix=pymupdf.Matrix(crop_scale, crop_scale))
                cropped_bytes = cropped_pix.tobytes("png")
                c_width = cropped_pix.width
                c_height = cropped_pix.height
                cropped_pix = None

                if not cls._is_valid_diagram_image(cropped_bytes, c_width, c_height):
                    continue

                fig_id = f"fig_p{page_num}_vdiag_{idx + 1}"
                caption = cls.clean_academic_caption(str(item.get("caption") or f"Figure {page_num}.{idx + 1}"))
                thumb_b64 = cls._generate_thumbnail_base64(cropped_bytes)

                if inspection_id:
                    cls._save_figure_to_disk(inspection_id, fig_id, cropped_bytes)

                results.append({
                    "figure_id": fig_id,
                    "page_number": page_num,
                    "width": c_width,
                    "height": c_height,
                    "caption": caption,
                    "diagram_type": str(item.get("diagram_type", "DIAGRAM")),
                    "thumbnail_b64": thumb_b64,
                    "image_bytes": None if inspection_id else cropped_bytes,
                })
                del cropped_bytes
                cls._shrink_mupdf_store()
            except Exception as item_err:
                logger.debug(f"Error parsing vision item {idx} on page {page_num}: {item_err}")
                continue
        return results

    @classmethod
    def _detect_diagrams_with_vision(cls, page: pymupdf.Page, page_num: int, inspection_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Uses Gemini Vision to semantically detect genuine educational figures on a digital page."""
        api_key = cls._get_gemini_api_key()
        if not api_key:
            return []
        try:
            b64_img = cls._render_page_jpeg_b64(page, max_dim_px=1024, quality=80)
            prompt = (
                "Analyze this educational/textbook page. Identify all genuine educational/pedagogical diagrams, scientific figures, "
                "circuit diagrams, apparatus, chemical structures, biological illustrations, mathematical curves/graphs, "
                "flowcharts, and coordinate geometry figures.\n"
                "CRITICAL FILTERING RULES:\n"
                "1. Strictly EXCLUDE promotional banners, website URLs, download links, social handles.\n"
                "2. Strictly EXCLUDE publisher logos, watermarks, barcodes, QR codes, ISBN blocks, decorative bars, and Table of Contents.\n"
                "3. For each genuine figure, return JSON object with 'caption', 'diagram_type', and 'box_2d' ([ymin, xmin, ymax, xmax] 0..1000).\n"
                "Return ONLY a JSON array of objects, or [] if none."
            )
            items = cls._invoke_vision_gemini_json(
                api_key=api_key,
                prompt=prompt,
                b64_jpeg=b64_img,
                timeout=18,
                feature="pdf_diagram_vision",
            )
            del b64_img
            if not isinstance(items, list):
                return []
            return cls._crop_vision_boxes_from_page(page, items, page_num, inspection_id)
        except Exception as v_err:
            logger.warning(f"Vision diagram extraction exception on page {page_num}: {v_err}")
            return []

    @classmethod
    def _ocr_and_detect_diagrams_with_gemini(
        cls,
        page: pymupdf.Page,
        page_num: int,
        inspection_id: Optional[str] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> Tuple[str, List[Dict[str, Any]], bool]:
        """
        Combined single-call Gemini Vision OCR + diagram bounding-box detection for
        handwritten notes and scanned PDF pages. Returns (text, diagrams, succeeded_bool).
        """
        api_key = cls._get_gemini_api_key()
        if not api_key:
            return "", [], False

        try:
            b64_img = cls._render_page_jpeg_b64(page, max_dim_px=1280, quality=82)
            prompt = (
                "You are reading a scanned/handwritten educational notebook or textbook page.\n"
                "Return ONLY a valid JSON object with two keys:\n"
                "1. \"text\": Complete, accurate transcription of ALL handwritten/printed text, headings, "
                "definitions, questions, derivations, and mathematical/chemical equations on this page "
                "(preserve native Hindi/Urdu/Sanskrit/English script and write formulas in LaTeX $...$).\n"
                "2. \"diagrams\": Array of ONLY genuine hand-drawn or printed educational diagrams, graphs, "
                "circuits, apparatus, biological sketches, or geometric figures on this page (exclude plain text, "
                "watermarks, page numbers, and decorative lines). Each item must have: "
                "{\"caption\": string, \"diagram_type\": string, \"box_2d\": [ymin, xmin, ymax, xmax]} "
                "with coordinates 0..1000.\n"
                "JSON SCHEMA: {\"text\": \"...\", \"diagrams\": [...]}"
            )
            parsed = cls._invoke_vision_gemini_json(
                api_key=api_key,
                prompt=prompt,
                b64_jpeg=b64_img,
                timeout=45,
                feature="pdf_diagram_vision",
                should_cancel=should_cancel,
            )
            del b64_img

            if not isinstance(parsed, dict):
                return "", [], False

            ocr_text = str(parsed.get("text") or "").strip()
            raw_diagrams = parsed.get("diagrams") if isinstance(parsed.get("diagrams"), list) else []
            cropped_figs = cls._crop_vision_boxes_from_page(page, raw_diagrams, page_num, inspection_id)
            return ocr_text, cropped_figs, True
        except Exception as exc:
            from papers.services.job_utils import JobCancelledError
            if isinstance(exc, JobCancelledError):
                raise
            logger.warning(f"Combined OCR+Diagram Vision error on page {page_num}: {exc}")
            return "", [], False

    @classmethod
    def _ocr_batch_with_gemini(
        cls,
        doc: pymupdf.Document,
        page_nums: List[int],
        inspection_id: Optional[str] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> Dict[int, Tuple[str, List[Dict[str, Any]], bool]]:
        """
        Universal multi-page Vision OCR + diagram detector (up to 3 pages per call).
        Preserves exact 1280px per-page quality while cutting Vision calls ~3x, and
        automatically falls back to single-page OCR for any missing page in the batch.
        """
        from papers.services.job_utils import JobCancelledError

        results: Dict[int, Tuple[str, List[Dict[str, Any]], bool]] = {}
        clean_nums = [int(p) for p in page_nums if 1 <= int(p) <= len(doc)]
        if not clean_nums:
            return results

        if len(clean_nums) == 1:
            p_num = clean_nums[0]
            page = doc[p_num - 1]
            results[p_num] = cls._ocr_and_detect_diagrams_with_gemini(
                page, p_num, inspection_id, should_cancel=should_cancel
            )
            cls._shrink_mupdf_store()
            return results

        api_key = cls._get_gemini_api_key()
        if not api_key:
            return {p: ("", [], False) for p in clean_nums}

        b64_list: List[str] = []
        try:
            for p_num in clean_nums:
                if should_cancel and should_cancel():
                    raise JobCancelledError("Cancelled by user.")
                page = doc[p_num - 1]
                b64_list.append(cls._render_page_jpeg_b64(page, max_dim_px=1280, quality=82))
                cls._shrink_mupdf_store()

            page_list_str = ", ".join(str(p) for p in clean_nums)
            prompt = (
                f"You are reading {len(clean_nums)} scanned/handwritten educational notebook or textbook pages.\n"
                f"The attached images correspond strictly in order to page numbers: [{page_list_str}].\n"
                "Return ONLY a valid JSON object with a single key \"pages\" containing one entry per page:\n"
                "{\n"
                "  \"pages\": [\n"
                "    {\n"
                "      \"page_number\": <integer from the list above>,\n"
                "      \"text\": \"<Complete, accurate transcription of ALL handwritten/printed text, headings, definitions, questions, derivations, and mathematical/chemical equations on THAT page (preserve native Hindi/Urdu/Sanskrit/English script and formulas in LaTeX $...$)>\",\n"
                "      \"diagrams\": [{\"caption\": string, \"diagram_type\": string, \"box_2d\": [ymin, xmin, ymax, xmax]}]\n"
                "    }\n"
                "  ]\n"
                "}\n"
                "CRITICAL: Keep content strictly mapped to each page's image and exclude watermarks/page numbers from diagrams."
            )
            parsed = cls._invoke_vision_gemini_json(
                api_key=api_key,
                prompt=prompt,
                b64_jpegs=b64_list,
                timeout=65,
                feature="pdf_diagram_vision",
                should_cancel=should_cancel,
            )
        except JobCancelledError:
            raise
        except Exception as exc:
            logger.warning(f"Batch Vision OCR exception on pages {clean_nums}: {exc}")
            parsed = None
        finally:
            b64_list.clear()

        raw_pages: List[Dict[str, Any]] = []
        if isinstance(parsed, dict) and isinstance(parsed.get("pages"), list):
            raw_pages = [p for p in parsed["pages"] if isinstance(p, dict)]
        elif isinstance(parsed, list):
            raw_pages = [p for p in parsed if isinstance(p, dict)]

        matched_by_page: Dict[int, Dict[str, Any]] = {}
        expected_set = set(clean_nums)
        unkeyed_items: List[Dict[str, Any]] = []
        for item in raw_pages:
            raw_pnum = item.get("page_number") or item.get("page")
            try:
                p_int = int(raw_pnum)
            except (TypeError, ValueError):
                unkeyed_items.append(item)
                continue
            if p_int in expected_set and p_int not in matched_by_page:
                matched_by_page[p_int] = item

        if not matched_by_page and len(raw_pages) == len(clean_nums):
            for p_num, item in zip(clean_nums, raw_pages):
                matched_by_page[p_num] = item
        elif unkeyed_items and len(matched_by_page) + len(unkeyed_items) == len(clean_nums):
            missing_nums = [p for p in clean_nums if p not in matched_by_page]
            for p_num, item in zip(missing_nums, unkeyed_items):
                matched_by_page[p_num] = item

        for p_num in clean_nums:
            item = matched_by_page.get(p_num)
            if isinstance(item, dict):
                ocr_text = str(item.get("text") or "").strip()
                raw_diagrams = item.get("diagrams") if isinstance(item.get("diagrams"), list) else []
                page = doc[p_num - 1]
                cropped_figs = cls._crop_vision_boxes_from_page(page, raw_diagrams, p_num, inspection_id)
                cls._shrink_mupdf_store()
                results[p_num] = (ocr_text, cropped_figs, True)
            else:
                # Safe single-page fallback only for any page missing from the batch response
                if should_cancel and should_cancel():
                    raise JobCancelledError("Cancelled by user.")
                page = doc[p_num - 1]
                results[p_num] = cls._ocr_and_detect_diagrams_with_gemini(
                    page, p_num, inspection_id, should_cancel=should_cancel
                )
                cls._shrink_mupdf_store()

        return results

    @classmethod
    def _detect_subject_and_title(cls, extracted_text: str, filename: str) -> tuple[str, str]:
        """
        Deduces academic subject and clean paper/chapter title from textbook PDF text and filename.
        Replaces raw system filenames (e.g. 'khat101.pdf') with genuine curriculum names.
        """
        clean_fn = re.sub(r"\.[^/.]+$", "", filename).replace("_", " ").replace("-", " ").strip()
        text_lower = (extracted_text or "")[:4000].lower()

        # 1. Academic Subject Detection
        subject = ""
        # Science & sub-disciplines
        if any(k in text_lower for k in [
            "chemical", "photosynthesis", "respiration", "अभिक्रिया", "रासायनिक",
            "अम्ल", "क्षारक", "धातु", "कोशिका", "विद्युत", "acid", "organism",
            "biology", "physics", "chemistry", "जीव विज्ञान", "भौतिकी", "रसायन"
        ]):
            if any(k in text_lower for k in ["chemical", "रासायनिक", "अभिक्रिया", "अम्ल", "क्षारक", "acid", "compound", "यौगिक"]):
                subject = "Chemistry"
            elif any(k in text_lower for k in ["cell", "कोशिका", "biology", "photosynthesis", "जीव", "tissue", "ऊतक", "dna", "reproduction"]):
                subject = "Biology"
            elif any(k in text_lower for k in ["current", "विद्युत", "physics", "force", "बल", "गति", "optics", "प्रकाश", "lens", "लेंस", "ohm"]):
                subject = "Physics"
            else:
                subject = "Science"
        elif any(k in text_lower for k in [
            "theorem", "triangle", "quadratic", "polynomial", "त्रिभुज", "बहुपद",
            "समीकरण", "प्रमेय", "क्षेत्रमिति", "algebra", "trigonometry", "mathematics",
            "गणित", "वास्तविक संख्याएं", "समांतर श्रेढ़ी", "निर्देशांक"
        ]):
            subject = "Mathematics"
        elif any(k in text_lower for k in [
            "प्रेमचंद", "कबीर", "सूरदास", "व्याकरण", "कविता", "कहानी", "गद्य", "पद्य",
            "मुहावरे", "लेखक", "दोहे", "संवाद", "निबंध", "हिंदी"
        ]):
            subject = "Hindi"
        elif any(k in text_lower for k in [
            "constitution", "democracy", "revolution", "संविधान", "लोकतंत्र",
            "इतिहास", "भूगोल", "अर्थशास्त्र", "history", "geography", "civics", "economics"
        ]):
            subject = "Social Science"
        elif any(k in text_lower for k in ["poetry", "stanza", "comprehension", "grammar", "prose", "shakespeare"]):
            subject = "English"

        # NCERT standard curriculum code prefixes (if subject not yet found)
        if not subject:
            fn_l = filename.lower()
            if fn_l.startswith(("khat", "jhat", "hhat", "khed", "jhed")):
                subject = "Hindi"
            elif fn_l.startswith(("jesc", "hesc", "kesc")):
                subject = "Science"
            elif fn_l.startswith(("jemh", "hemh", "kemh")):
                subject = "Mathematics"
            elif fn_l.startswith(("kepy", "hepy")):
                subject = "Physics"
            elif fn_l.startswith(("kech", "hech")):
                subject = "Chemistry"
            elif fn_l.startswith(("kebo", "hebo")):
                subject = "Biology"
            elif fn_l.startswith(("jess", "hess")):
                subject = "Social Science"

        # 2. Exam Paper Title: Simple and clean (e.g. 'Chemistry Exam Paper')
        if subject:
            title = f'{subject} Exam Paper'
        elif clean_fn and not re.match(r'^[a-z]{2,5}\d{1,5}$', clean_fn, re.I):
            title = f'{clean_fn} Exam Paper'
        else:
            title = 'Exam Paper'

        return subject, title

    @classmethod
    def _get_inspection_scratch_dir(cls, inspection_id: str) -> str:
        base = os.path.join(tempfile.gettempdir(), "qgs_inspections", inspection_id)
        os.makedirs(base, exist_ok=True)
        return base

    @classmethod
    def _save_figure_to_disk(cls, inspection_id: str, fig_id: str, img_bytes: bytes) -> str:
        from django.conf import settings
        # 1. Save to ephemeral scratch directory on disk (Free tier safe)
        scratch_dir = cls._get_inspection_scratch_dir(inspection_id)
        scratch_path = os.path.join(scratch_dir, f"{fig_id}.png")
        try:
            with open(scratch_path, "wb") as f:
                f.write(img_bytes)
        except Exception as e:
            logger.warning(f"Failed to write diagram {fig_id} to scratch: {e}")

        # 2. Also cache directly into media/diagrams for immediate static serving
        try:
            media_dir = os.path.join(settings.MEDIA_ROOT, "diagrams")
            os.makedirs(media_dir, exist_ok=True)
            media_path = os.path.join(media_dir, f"{fig_id}.png")
            with open(media_path, "wb") as mf:
                mf.write(img_bytes)
        except Exception:
            pass

        return scratch_path

    @classmethod
    def _extract_local_figures_from_page(
        cls,
        doc: pymupdf.Document,
        page: pymupdf.Page,
        page_num: int,
        page_text: str,
        inspection_id: str,
        detected_figures: List[Dict[str, Any]],
        max_composite_figures: int = 150,
    ) -> None:
        """
        Extract embedded raster images and caption-anchored vector diagrams
        from a single PDF page cleanly on disk with minimal RAM usage.
        """
        image_list = page.get_images(full=True)
        for img_idx, img_info in enumerate(image_list):
            xref = img_info[0]
            img_w = img_info[2] if len(img_info) > 2 else 0
            img_h = img_info[3] if len(img_info) > 3 else 0

            if (img_w >= 1600 or img_h >= 1600) or (
                0 < img_w < cls.MIN_IMAGE_WIDTH or 0 < img_h < cls.MIN_IMAGE_HEIGHT
            ):
                continue

            if img_w > 0 and img_h > 0:
                aspect = img_w / max(img_h, 1)
                if aspect > 4.5 or aspect < 0.22:
                    continue

            pix = None
            try:
                pix = pymupdf.Pixmap(doc, xref)
                if pix.n >= 5 or pix.colorspace != pymupdf.csRGB:
                    try:
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    except Exception:
                        pass

                width = pix.width
                height = pix.height
                if (
                    width < cls.MIN_IMAGE_WIDTH
                    or height < cls.MIN_IMAGE_HEIGHT
                    or width >= 1600
                    or height >= 1600
                ):
                    continue

                aspect = width / max(height, 1)
                if aspect > 4.5 or aspect < 0.22:
                    continue

                img_bytes = pix.tobytes("png")
                if not img_bytes or not cls._is_valid_diagram_image(img_bytes, width, height):
                    continue

                fig_id = f"fig_p{page_num}_{img_idx + 1}_{xref}"
                caption = cls._detect_caption(page_text, page_num, img_idx + 1)
                thumb_b64 = cls._generate_thumbnail_base64(img_bytes)
                cls._save_figure_to_disk(inspection_id, fig_id, img_bytes)

                detected_figures.append(
                    {
                        "figure_id": fig_id,
                        "page_number": page_num,
                        "width": width,
                        "height": height,
                        "caption": caption,
                        "thumbnail_b64": thumb_b64,
                        "mime_type": "image/png",
                    }
                )
                del img_bytes
                cls._shrink_mupdf_store()
            except Exception as img_err:
                logger.debug(f"Could not extract image xref {xref} on page {page_num}: {img_err}")
                continue
            finally:
                pix = None

        # Composite vector diagram extraction via caption anchors
        if len(detected_figures) < max_composite_figures:
            try:
                caption_regex = re.compile(
                    r"^\s*(?:Fig(?:ure)?\.?|Problem|Structure|Scheme|Reaction|चित्र|आकृति|सारणी|उदाहरण|प्रश्न|تصویر|شکل|خاکہ|جدول|باکس|Diagram)\s*([0-9۰-۹०-९]+(?:[\.\-][0-9۰-۹०-९]+)*)",
                    re.IGNORECASE,
                )
                blocks = page.get_text("blocks")
                has_caption_match = any(
                    caption_regex.match(b[4].strip()) for b in blocks if len(b) > 4
                )
                if has_caption_match:
                    raw_drawings = page.get_drawings()
                    if len(raw_drawings) <= 300:
                        elements = [d["rect"] for d in raw_drawings]
                        del raw_drawings
                        for img in page.get_images():
                            elements.extend(page.get_image_rects(img[0]))
                        if len(elements) > 150:
                            elements = elements[:150]
                        valid_elements = [
                            r for r in elements if 20 < r.width < 580 and 10 < r.height < 650
                        ]
                        for b in blocks:
                            block_text = b[4].strip()
                            m = caption_regex.match(block_text)
                            if not m:
                                continue
                            fig_num_tag = m.group(1).replace(".", "_")
                            fig_id = f"fig_p{page_num}_comp_{fig_num_tag}"
                            if fig_id in {f["figure_id"] for f in detected_figures}:
                                continue
                            cap_box = pymupdf.Rect(b[:4])
                            cap_text = cls.clean_academic_caption(block_text)
                            above = [r for r in valid_elements if r.y1 <= cap_box.y0 + 10 and r.y0 >= cap_box.y0 - 450]
                            below = [r for r in valid_elements if r.y0 >= cap_box.y1 - 10 and r.y1 <= cap_box.y1 + 450]
                            cand_rect = None
                            if len(above) >= 2:
                                cand_rect = above[0]
                                for r in above[1:]:
                                    cand_rect = cand_rect | r
                            elif len(below) >= 2:
                                cand_rect = below[0]
                                for r in below[1:]:
                                    cand_rect = cand_rect | r
                            if cand_rect and 70 <= cand_rect.width <= 550 and 50 <= cand_rect.height <= 600:
                                clip_rect = (
                                    pymupdf.Rect(
                                        cand_rect.x0 - 6,
                                        cand_rect.y0 - 6,
                                        cand_rect.x1 + 6,
                                        cand_rect.y1 + 6,
                                    )
                                    & page.rect
                                )
                                comp_pix = page.get_pixmap(clip=clip_rect, dpi=110)
                                comp_bytes = comp_pix.tobytes("png")
                                c_w = comp_pix.width
                                c_h = comp_pix.height
                                comp_pix = None
                                if cls._is_valid_diagram_image(comp_bytes, c_w, c_h):
                                    thumb_b64 = cls._generate_thumbnail_base64(comp_bytes)
                                    cls._save_figure_to_disk(inspection_id, fig_id, comp_bytes)
                                    detected_figures.append(
                                        {
                                            "figure_id": fig_id,
                                            "page_number": page_num,
                                            "width": c_w,
                                            "height": c_h,
                                            "caption": cap_text,
                                            "thumbnail_b64": thumb_b64,
                                            "mime_type": "image/png",
                                        }
                                    )
                                    del comp_bytes
                                    cls._shrink_mupdf_store()
                    else:
                        del raw_drawings
            except Exception as comp_err:
                logger.debug(f"Composite diagram detection error on page {page_num}: {comp_err}")

    @classmethod
    def inspect_pdf(
        cls,
        file_bytes: Optional[bytes] = None,
        filename: str = "",
        *,
        file_path: Optional[str] = None,
        full_scan: bool = False,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        paced_vision: bool = False,
        pace_delay_sec: float = 4.2,
        should_cancel: Optional[Callable[[], bool]] = None,
        precomputed_pages: Optional[Dict[int, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        RAM-safe streaming PDF inspector supporting both fast digital textbooks and
        full 100+ page handwritten/scanned PDFs with combined Gemini Vision OCR + diagram cropping.
        """
        if file_bytes is None and not file_path:
            raise ValueError("Provide either file_bytes or file_path to inspect_pdf().")

        with cls._inspection_semaphore:
            # Periodic cleanup of inspection scratch folders older than 1 hour
            try:
                base_scratch = os.path.join(tempfile.gettempdir(), "qgs_inspections")
                if os.path.exists(base_scratch):
                    now_ts = time.time()
                    for sub in os.listdir(base_scratch):
                        sub_path = os.path.join(base_scratch, sub)
                        if os.path.isdir(sub_path) and (now_ts - os.path.getmtime(sub_path) > 3600):
                            shutil.rmtree(sub_path, ignore_errors=True)
            except Exception:
                pass

            cls._inspection_cache.clear()
            cls._high_res_cache.clear()

            inspection_id = f"insp_{uuid.uuid4().hex[:12]}"
            scratch_dir = cls._get_inspection_scratch_dir(inspection_id)
            doc = pymupdf.open(file_path) if file_path else pymupdf.open(stream=file_bytes, filetype="pdf")
            try:
                page_count = len(doc)
                page_text_by_num: Dict[int, str] = {}
                detected_figures: List[Dict[str, Any]] = []
                total_words = 0
                ocr_pages_count = 0
                vision_calls_made = 0
                last_vision_at = 0.0
                has_api_key = bool(cls._get_gemini_api_key())
                scan_started_at = time.monotonic()
                ocr_batch_size = 3
                pending_ocr_pages: List[Tuple[int, str]] = []

                from papers.services.job_utils import JobCancelledError, sleep_with_cancel

                def _emit_progress(cur_page: int, label_override: Optional[str] = None) -> None:
                    if not progress_callback:
                        return
                    try:
                        rem_pages = max(0, page_count - cur_page)
                        elapsed = max(0.0, time.monotonic() - scan_started_at)
                        # Only emit an ETA once real scanning/OCR work has been timed;
                        # avoids misleading 3-7s estimates on Page 1-2 before the first OCR batch runs.
                        has_pending_unflushed_ocr = vision_calls_made == 0 and (
                            ocr_pages_count > 0 or len(pending_ocr_pages) > 0
                        )
                        if (
                            rem_pages == 0
                            or has_pending_unflushed_ocr
                            or cur_page < min(3, page_count)
                            or elapsed < 2.5
                        ):
                            eta_val = 0
                        else:
                            avg_sec = elapsed / max(1, cur_page)
                            eta_val = max(1, int(round(rem_pages * avg_sec)))
                        progress_callback(
                            {
                                "processed_pages": cur_page,
                                "total_pages": page_count,
                                "figures_found": len(detected_figures),
                                "ocr_pages_count": ocr_pages_count,
                                "stage": label_override
                                or (
                                    f"Scanning Page {cur_page} of {page_count} "
                                    f"({'Batch OCR + Diagrams' if (ocr_pages_count > 0 or len(pending_ocr_pages) > 0) else 'Text & Diagrams'})..."
                                ),
                                "eta_seconds": eta_val,
                            }
                        )
                    except Exception:
                        pass

                def _flush_pending_ocr() -> None:
                    nonlocal total_words, ocr_pages_count, vision_calls_made, last_vision_at
                    if not pending_ocr_pages:
                        return
                    batch_snapshot = list(pending_ocr_pages)
                    pending_ocr_pages.clear()

                    if paced_vision and vision_calls_made > 0 and last_vision_at > 0:
                        gap = pace_delay_sec - (time.monotonic() - last_vision_at)
                        if gap > 0:
                            sleep_with_cancel(gap, should_cancel)

                    if should_cancel and should_cancel():
                        raise JobCancelledError("Cancelled by user.")
                    last_vision_at = time.monotonic()
                    vision_calls_made += 1

                    p_nums = [p_n for p_n, _ in batch_snapshot]
                    batch_out = cls._ocr_batch_with_gemini(
                        doc,
                        p_nums,
                        inspection_id=inspection_id,
                        should_cancel=should_cancel,
                    )

                    for p_n, raw_p_txt in batch_snapshot:
                        ocr_text, v_figs, ocr_ok = batch_out.get(p_n, ("", [], False))
                        if ocr_ok:
                            ocr_pages_count += 1
                            if ocr_text:
                                page_text_by_num[p_n] = f"--- [Page {p_n} OCR] ---\n{ocr_text}"
                                total_words += len(ocr_text.split())
                            elif raw_p_txt.strip():
                                page_text_by_num[p_n] = f"--- [Page {p_n}] ---\n{raw_p_txt.strip()}"
                                total_words += len(raw_p_txt.split())
                            for vf in v_figs:
                                detected_figures.append(
                                    {
                                        "figure_id": vf["figure_id"],
                                        "page_number": p_n,
                                        "width": vf["width"],
                                        "height": vf["height"],
                                        "caption": vf["caption"],
                                        "thumbnail_b64": vf["thumbnail_b64"],
                                        "mime_type": "image/png",
                                    }
                                )
                        else:
                            if raw_p_txt.strip():
                                page_text_by_num[p_n] = f"--- [Page {p_n}] ---\n{raw_p_txt.strip()}"
                                total_words += len(raw_p_txt.split())
                            cls._extract_local_figures_from_page(
                                doc,
                                doc[p_n - 1],
                                p_n,
                                raw_p_txt,
                                inspection_id,
                                detected_figures,
                                max_composite_figures=150 if full_scan else 30,
                            )

                    last_p = p_nums[-1]
                    range_lbl = f"{p_nums[0]}–{p_nums[-1]}" if len(p_nums) > 1 else str(last_p)
                    _emit_progress(
                        last_p,
                        label_override=f"Batch OCR Pages {range_lbl} of {page_count} ({len(detected_figures)} figures)...",
                    )

                for page_idx in range(page_count):
                    if should_cancel and should_cancel():
                        raise JobCancelledError("Cancelled by user.")
                    page = doc[page_idx]
                    page_num = page_idx + 1
                    try:
                        # Fast partial-diff reuse: skip OCR/Vision/cropping on unchanged pages
                        if precomputed_pages and page_num in precomputed_pages:
                            _flush_pending_ocr()
                            pre = precomputed_pages[page_num] or {}
                            pre_text = str(pre.get("raw_text") or "").strip()
                            if pre_text:
                                if re.match(r"^---\s*\[Page\s+\d+", pre_text, re.IGNORECASE):
                                    page_text_by_num[page_num] = pre_text
                                else:
                                    page_text_by_num[page_num] = f"--- [Page {page_num}] ---\n{pre_text}"
                                total_words += len(pre_text.split())
                            for pre_fig in pre.get("diagrams") or []:
                                if isinstance(pre_fig, dict):
                                    detected_figures.append(dict(pre_fig))
                            _emit_progress(page_num)
                            continue

                        # 1. Extract digital text (with legacy Indic font & NCERT Caesar unshift)
                        fonts = [f[3] for f in page.get_fonts()]
                        if any(is_legacy_font(f) for f in fonts):
                            try:
                                converted, _ = convert_page_spans_to_unicode(page)
                                page_text = (
                                    converted
                                    if converted and converted.strip()
                                    else (page.get_text("text") or "")
                                )
                            except Exception as e:
                                logger.warning(f"Error remapping legacy font on page {page_num}: {e}")
                                page_text = page.get_text("text") or ""
                        else:
                            page_text = page.get_text("text") or ""

                        if detect_caesar_shift(page_text):
                            try:
                                page_text = unshift_ncert_text(page_text)
                            except Exception as c_err:
                                logger.debug(f"Caesar unshift error on page {page_num}: {c_err}")

                        if any("\u0900" <= c <= "\u097f" for c in page_text):
                            from document_ai_worker.engine.legacy_font_converter import (
                                deduplicate_devanagari_marks,
                            )
                            page_text = deduplicate_devanagari_marks(page_text)

                        words = page_text.split()
                        is_scanned_page = len(words) < 20

                        if is_scanned_page:
                            ocr_budget_ok = full_scan or (ocr_pages_count + len(pending_ocr_pages) < 5)
                            if has_api_key and ocr_budget_ok:
                                pending_ocr_pages.append((page_num, page_text))
                                cap_now = ocr_batch_size if full_scan else min(ocr_batch_size, 5 - ocr_pages_count)
                                if len(pending_ocr_pages) >= max(1, cap_now) or page_idx == page_count - 1:
                                    _flush_pending_ocr()
                            else:
                                _flush_pending_ocr()
                                if page_text.strip():
                                    page_text_by_num[page_num] = f"--- [Page {page_num}] ---\n{page_text.strip()}"
                                    total_words += len(words)
                                cls._extract_local_figures_from_page(
                                    doc,
                                    page,
                                    page_num,
                                    page_text,
                                    inspection_id,
                                    detected_figures,
                                    max_composite_figures=150 if full_scan else 30,
                                )
                                _emit_progress(page_num)
                        else:
                            # Flush any preceding scanned batch before digital page
                            _flush_pending_ocr()

                            # Digital text page (0 Gemini calls for text!)
                            total_words += len(words)
                            page_text_by_num[page_num] = f"--- [Page {page_num}] ---\n{page_text.strip()}"

                            has_images = len(page.get_images()) > 0
                            has_caption = bool(
                                re.search(
                                    r"\b(?:fig|figure|diagram|chart|graph|problem|structure|scheme|reaction|चित्र|आकृति|सारणी|उदाहरण|प्रश्न|تصویر|شکل|خاکہ)\b",
                                    page_text,
                                    re.I,
                                )
                            )
                            has_drawings = False
                            if not (has_caption or has_images) and (full_scan or page_num <= 20):
                                try:
                                    d_list = page.get_drawings()
                                    has_drawings = 10 < len(d_list) <= 300
                                    del d_list
                                except Exception:
                                    has_drawings = False

                            vision_handled = False
                            is_diagram_candidate = has_caption or has_images or has_drawings
                            if is_diagram_candidate and has_api_key and (full_scan or vision_calls_made < 5):
                                if paced_vision and vision_calls_made > 0 and last_vision_at > 0:
                                    gap = pace_delay_sec - (time.monotonic() - last_vision_at)
                                    if gap > 0:
                                        sleep_with_cancel(gap, should_cancel)
                                if should_cancel and should_cancel():
                                    raise JobCancelledError("Cancelled by user.")
                                last_vision_at = time.monotonic()
                                vision_calls_made += 1
                                v_figs = cls._detect_diagrams_with_vision(page, page_num, inspection_id)
                                if v_figs:
                                    vision_handled = True
                                    for vf in v_figs:
                                        detected_figures.append(
                                            {
                                                "figure_id": vf["figure_id"],
                                                "page_number": page_num,
                                                "width": vf["width"],
                                                "height": vf["height"],
                                                "caption": vf["caption"],
                                                "thumbnail_b64": vf["thumbnail_b64"],
                                                "mime_type": "image/png",
                                            }
                                        )

                            if not vision_handled:
                                cls._extract_local_figures_from_page(
                                    doc,
                                    page,
                                    page_num,
                                    page_text,
                                    inspection_id,
                                    detected_figures,
                                    max_composite_figures=150 if full_scan else 30,
                                )
                            _emit_progress(page_num)
                    finally:
                        page = None
                        cls._shrink_mupdf_store()

                _flush_pending_ocr()
                full_text_parts = [
                    page_text_by_num[p_n] for p_n in sorted(page_text_by_num.keys()) if page_text_by_num[p_n]
                ]
                detected_figures.sort(key=lambda f: (int(f.get("page_number") or 0), str(f.get("figure_id") or "")))

                extracted_full_text = "\n\n".join(full_text_parts)
                detected_subject, detected_title = cls._detect_subject_and_title(
                    extracted_full_text, filename
                )
                from generation.services.language_service import analyze_text_languages

                language_report = analyze_text_languages(
                    extracted_full_text,
                    filename_hint=filename,
                    subject_hint=detected_subject,
                )

                summary_payload = {
                    "inspection_id": inspection_id,
                    "filename": filename,
                    "detected_title": detected_title,
                    "detected_subject": detected_subject,
                    "language_report": language_report,
                    "page_count": page_count,
                    "word_count": total_words,
                    "full_text": extracted_full_text,
                    "extracted_text": extracted_full_text,
                    "figure_count": len(detected_figures),
                    "figures": [
                        {
                            "figure_id": fig["figure_id"],
                            "page_number": fig["page_number"],
                            "width": fig["width"],
                            "height": fig["height"],
                            "caption": fig["caption"],
                            "thumbnail_b64": fig.get("thumbnail_b64", ""),
                            **({"image_url": fig["image_url"]} if fig.get("image_url") else {}),
                            **({"web_view_link": fig["web_view_link"]} if fig.get("web_view_link") else {}),
                            **({"drive_file_id": fig["drive_file_id"]} if fig.get("drive_file_id") else {}),
                        }
                        for fig in detected_figures
                    ],
                    "detected_figures": detected_figures,
                }

                cache_bundle = {
                    **summary_payload,
                    "high_res_images": {},
                    "scratch_dir": scratch_dir,
                }
                cls._inspection_cache[inspection_id] = cache_bundle
                cache.set(f"pdf_inspection_{inspection_id}", cache_bundle, timeout=CACHE_TTL_SECONDS)

                try:
                    with open(os.path.join(scratch_dir, "metadata.json"), "w", encoding="utf-8") as mf:
                        json.dump(summary_payload, mf)
                except Exception:
                    pass

                return summary_payload
            finally:
                try:
                    doc.close()
                except Exception:
                    pass
                cls._shrink_mupdf_store()

    @classmethod
    def register_cached_summary(cls, summary_payload: Dict[str, Any]) -> str:
        """Store a reused/precomputed summary payload in both RAM and Django cache."""
        insp_id = str(summary_payload.get("inspection_id") or "").strip()
        if not insp_id:
            insp_id = uuid.uuid4().hex
            summary_payload["inspection_id"] = insp_id
        cache_bundle = {
            **summary_payload,
            "high_res_images": {},
            "scratch_dir": "",
        }
        cls._inspection_cache[insp_id] = cache_bundle
        cache.set(f"pdf_inspection_{insp_id}", cache_bundle, timeout=CACHE_TTL_SECONDS)
        return insp_id

    @classmethod
    def get_figure_bytes(cls, figure_id: str, inspection_id: Optional[str] = None) -> Optional[bytes]:
        """
        Retrieves original diagram image bytes from disk (0 MB in persistent RAM).
        Checks local disk media/diagrams, inspection scratch disk, and RAM fallback.
        """
        from django.conf import settings

        # 1. Check persistent media/diagrams disk
        media_path = os.path.join(settings.MEDIA_ROOT, "diagrams", f"{figure_id}.png")
        if os.path.exists(media_path):
            try:
                with open(media_path, "rb") as f:
                    return f.read()
            except Exception:
                pass

        # 2. Check inspection scratch directory on disk
        if inspection_id:
            scratch_path = os.path.join(cls._get_inspection_scratch_dir(inspection_id), f"{figure_id}.png")
            if os.path.exists(scratch_path):
                try:
                    with open(scratch_path, "rb") as f:
                        return f.read()
                except Exception:
                    pass

        # 3. Check any existing inspection scratch folders
        base_scratch = os.path.join(tempfile.gettempdir(), "qgs_inspections")
        if os.path.exists(base_scratch):
            try:
                for sub in os.listdir(base_scratch):
                    cand = os.path.join(base_scratch, sub, f"{figure_id}.png")
                    if os.path.exists(cand):
                        with open(cand, "rb") as f:
                            return f.read()
            except Exception:
                pass

        # 4. In-memory fallback
        if figure_id in cls._high_res_cache:
            return cls._high_res_cache[figure_id]

        return None

    @classmethod
    def get_inspection_data(cls, inspection_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves cached inspection bundle by ID from RAM, Django cache, disk, or DB."""
        if inspection_id in cls._inspection_cache:
            return cls._inspection_cache[inspection_id]
        cached = cache.get(f"pdf_inspection_{inspection_id}")
        if cached:
            return cached

        meta_path = os.path.join(cls._get_inspection_scratch_dir(inspection_id), "metadata.json")
        if os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as mf:
                    return json.load(mf)
            except Exception:
                pass

        try:
            from papers.models import PdfInspectionJob
            job = PdfInspectionJob.objects.filter(
                result_payload__inspection_id=inspection_id
            ).first()
            if job and isinstance(job.result_payload, dict) and job.result_payload:
                return job.result_payload
        except Exception:
            pass
        return None

    @classmethod
    def upload_selected_figures_to_drive(
        cls,
        inspection_id: str,
        selected_figure_ids: List[str],
        paper_title: str,
    ) -> List[Dict[str, Any]]:
        """
        Uploads ONLY the figures chosen by the teacher to the dedicated Google Drive
        subfolder 'paper_creation_diagrams/'.
        Assigns our dedicated backend proxy URL for 100% reliable image loading in the browser.
        """
        cached_data = cls.get_inspection_data(inspection_id)
        if not cached_data:
            logger.warning(f"Inspection ID '{inspection_id}' not found in cache.")
            return []

        high_res_images = cached_data.get("high_res_images", {})
        detected_figures = {f["figure_id"]: f for f in cached_data.get("detected_figures", [])}

        drive_client = GoogleDriveClient()
        uploaded_diagrams: List[Dict[str, Any]] = []

        # Derive isolated folder per paper / PDF to keep Google Drive clean and organized
        pdf_filename = cached_data.get("filename", "")
        clean_title = "".join(c for c in paper_title if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")[:35]
        clean_pdf = ""
        if pdf_filename:
            base_pdf = os.path.splitext(os.path.basename(pdf_filename))[0]
            clean_pdf = "".join(c for c in base_pdf if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")[:35]

        folder_name = clean_title or clean_pdf or f"Paper_{inspection_id[:8]}"
        drive_folder_path = ["paper_creation_diagrams", folder_name]

        from django.conf import settings
        store_local = getattr(settings, "STORE_DIAGRAMS_LOCAL", settings.DEBUG)
        insp_lock = cls._get_upload_lock(inspection_id)

        def _process_single_fig(fig_id: str) -> Optional[Dict[str, Any]]:
            fig_meta = detected_figures.get(fig_id, {})
            existing_file_id = str(fig_meta.get("drive_file_id") or "")
            existing_web_link = str(fig_meta.get("web_view_link") or "")
            local_proxy_url = f"/api/papers/diagram-asset/{fig_id}/"
            clean_cap = cls.clean_academic_caption(fig_meta.get("caption", ""))

            # Already archived on Google Drive: reuse existing ID/link without re-uploading
            if existing_file_id or existing_web_link:
                return {
                    "figure_id": fig_id,
                    "title": clean_cap or f"Figure (Page {fig_meta.get('page_number', 1)})",
                    "page_number": fig_meta.get("page_number", 1),
                    "thumbnail_b64": fig_meta.get("thumbnail_b64", ""),
                    "drive_file_id": existing_file_id,
                    "image_url": fig_meta.get("image_url") or local_proxy_url,
                    "web_view_link": existing_web_link,
                }

            img_bytes = cls.get_figure_bytes(fig_id, inspection_id)
            if not img_bytes:
                return None

            dest_name = f"{folder_name}_{fig_id}.png"
            file_id = ""
            web_view_link = ""
            if drive_client.is_configured:
                try:
                    upload_result = drive_client.upload_bytes(
                        data=img_bytes,
                        destination_name=dest_name,
                        mime_type="image/png",
                        folder_path=drive_folder_path,
                    )
                    file_id = upload_result.get("file_id", "")
                    web_view_link = upload_result.get("web_view_link", "")
                except Exception as drive_err:
                    logger.warning(f"Google Drive upload error for {fig_id}: {drive_err}")

            if store_local:
                try:
                    disk_dir = os.path.join(settings.MEDIA_ROOT, "diagrams")
                    os.makedirs(disk_dir, exist_ok=True)
                    target_p = os.path.join(disk_dir, f"{fig_id}.png")
                    if not os.path.exists(target_p):
                        with open(target_p, "wb") as f_disk:
                            f_disk.write(img_bytes)
                except Exception as disk_err:
                    logger.debug(f"Failed to cache diagram {fig_id} on disk: {disk_err}")

            del img_bytes
            return {
                "figure_id": fig_id,
                "title": clean_cap or f"Figure (Page {fig_meta.get('page_number', 1)})",
                "page_number": fig_meta.get("page_number", 1),
                "thumbnail_b64": fig_meta.get("thumbnail_b64", ""),
                "drive_file_id": file_id,
                "image_url": local_proxy_url,
                "web_view_link": web_view_link,
            }

        with insp_lock:
            # Re-read latest cache under lock in case an earlier background upload just populated Drive IDs
            fresh_cached = cls.get_inspection_data(inspection_id) or cached_data
            detected_figures = {f["figure_id"]: f for f in fresh_cached.get("detected_figures", [])}

            results_by_id: Dict[str, Dict[str, Any]] = {}
            if len(selected_figure_ids) > 1 and drive_client.is_configured:
                from concurrent.futures import ThreadPoolExecutor

                with ThreadPoolExecutor(max_workers=min(4, len(selected_figure_ids))) as pool:
                    for fid, res in zip(selected_figure_ids, pool.map(_process_single_fig, selected_figure_ids)):
                        if res:
                            results_by_id[fid] = res
            else:
                for fid in selected_figure_ids:
                    res = _process_single_fig(fid)
                    if res:
                        results_by_id[fid] = res

            uploaded_diagrams = [results_by_id[fid] for fid in selected_figure_ids if fid in results_by_id]

            # Update cached inspection metadata so subsequent calls see permanent Drive IDs
            if results_by_id:
                for list_key in ("detected_figures", "figures"):
                    for fig_item in fresh_cached.get(list_key, []):
                        u = results_by_id.get(fig_item.get("figure_id"))
                        if u and (u.get("drive_file_id") or u.get("web_view_link")):
                            fig_item["drive_file_id"] = u.get("drive_file_id", "")
                            fig_item["web_view_link"] = u.get("web_view_link", "")
                            fig_item["image_url"] = u.get("image_url") or fig_item.get("image_url", "")
                cls._inspection_cache[inspection_id] = fresh_cached
                cache.set(f"pdf_inspection_{inspection_id}", fresh_cached, timeout=CACHE_TTL_SECONDS)

        gc.collect()
        return uploaded_diagrams

    @classmethod
    def upload_all_figures_to_drive(
        cls,
        inspection_id: str,
        paper_title: str = "",
    ) -> List[Dict[str, Any]]:
        """Upload ALL detected figures from an inspection to Google Drive so later teachers have all of them."""
        cached_data = cls.get_inspection_data(inspection_id)
        if not cached_data:
            return []
        all_fig_ids = [
            f["figure_id"]
            for f in (cached_data.get("detected_figures") or [])
            if isinstance(f, dict) and f.get("figure_id")
        ]
        if not all_fig_ids:
            return []
        return cls.upload_selected_figures_to_drive(
            inspection_id=inspection_id,
            selected_figure_ids=all_fig_ids,
            paper_title=paper_title or cached_data.get("detected_title") or cached_data.get("filename") or "",
        )

    @classmethod
    def _generate_thumbnail_base64(cls, image_bytes: bytes) -> str:
        """Compresses image to a lightweight JPEG thumbnail base64 string."""
        try:
            with Image.open(io.BytesIO(image_bytes)) as pil_img:
                if pil_img.mode in ("RGBA", "P"):
                    pil_img = pil_img.convert("RGB")
                pil_img.thumbnail(cls.THUMBNAIL_MAX_SIZE, Image.Resampling.LANCZOS)
                thumb_io = io.BytesIO()
                pil_img.save(thumb_io, format="JPEG", quality=80, optimize=True)
                return base64.b64encode(thumb_io.getvalue()).decode("utf-8")
        except Exception as e:
            logger.debug(f"Thumbnail generation fallback: {e}")
            return base64.b64encode(image_bytes[:5000]).decode("utf-8")

    @classmethod
    def _detect_caption(cls, page_text: str, page_num: int, fig_num: int) -> str:
        """
        Scans page text for standard academic figure captions like:
        'Fig. 2.1: Human Heart', 'Figure 4 - Structure of atom', 'Chart 1: Sales Distribution'
        """
        academic_prefixes = (
            "fig.", "figure", "diagram", "chart", "table", "illus",
            "चित्र", "आकृति", "सारणी",
            "تصویر", "شکل", "خاکہ", "جدول", "باکس"
        )
        lines = page_text.splitlines()
        for line in lines:
            trimmed = line.strip()
            trimmed_lower = trimmed.lower()
            if any(trimmed_lower.startswith(prefix) for prefix in academic_prefixes):
                if len(trimmed) < 120:
                    return cls.clean_academic_caption(trimmed)

        return f"Figure {page_num}.{fig_num} (Page {page_num})"

    @classmethod
    def clean_academic_caption(cls, raw: str) -> str:
        """
        Universally cleans diagram captions across all subjects (Chemistry, Physics, Biology,
        Math, History, Geography, Accounts, etc.) and all PDF sources (NCERT, state boards, teacher uploads).
        """
        if not raw or not str(raw).strip():
            return ""
        text = str(raw).strip()
        text = text.replace("\u00a0", " ").replace("\u200b", "")

        font_fixes = [
            (r"3DpHU\s*FKURPDWRJUDpK[\\\/]?", "Paper Chromatography"),
            (r"&KURPDWRJUDpK[\\\/]?", "Chromatography"),
            (r"FKURPDWRJUDpK[\\\/]?", "Chromatography"),
            (r"3DpHU", "Paper"),
            (r"pDpHU", "Paper"),
            (r"sKDpHs", "Phases"),
            (r"['\u2018\u2019]?LIIHUHQWLDO\s*H\[WUDFWLRQ", "Differential Extraction"),
            (r"['\u2018\u2019]?LIIHUHQWLDO", "Differential"),
            (r"H\[WUDFWLRQ", "Extraction"),
            (r"\(\[WUDFWLRQ\s+RI\s+FRP", "(Extraction of Compound)"),
            (r"\bCfd\.?\s*([0-9])", r"Fig. \1"),
            (r"\bCfd\b", "Fig."),
            (r"[\(\[]?\)?ractional\b", "Fractional"),
            (r"\b6IMmLE\b", "Simple"),
            (r"\b6imple\b", "Simple"),
            (r"\bMolyibj\b", "Problem"),
            (r"\bMroblem\b", "Problem"),
            (r"[\(\[]?\b(?:S|s)timation\b", "Estimation"),
            (r":ater\b", "Water"),
            (r"\b7he\b", "The"),
            (r"\bVAmOURp\b", "Vapours"),
            (r"\bSubptance\b", "Substance"),
            (r"\bPotappium\b", "Potassium"),
            (r"\bABpORBED\b", "Absorbed"),
            (r"\bANHYDROUp\b", "Anhydrous"),
            (r"\bSolutionp\b", "Solutions"),
            (r"\bpolutionp\b", "solutions"),
            (r"\bDIpTILLATION\b", "Distillation"),
            (r"\bFLApK\b", "Flask"),
            (r"\bFIRpT\b", "First"),
            (r"\bFRACTIONp\b", "Fractions"),
            (r"\bTOm\b", "Top"),
        ]
        for pattern, repl in font_fixes:
            text = re.sub(pattern, repl, text, flags=re.IGNORECASE)

        # Clean leading garbage or stray quotation marks
        text = re.sub(r"^[\s\'\"\`\-\:\;\(\[\{]+", "", text)
        text = re.sub(r"\s+", " ", text).strip()

        # Extract standard academic label and concise title across all subjects
        label_pattern = re.compile(
            r'^(?:(?P<lbl>Fig(?:ure)?\.?|Problem|Structure|Scheme|Reaction|Chart|Diagram|Map|Graph|Table|चित्र|आकृति|सारणी|उदाहरण|प्रश्न|تصویر|شکل)\s*(?P<num>[0-9A-Za-z]+(?:[\.\-][0-9A-Za-z]+)*)[\s:\.\-]*)?(?P<rest>.*)$',
            re.IGNORECASE,
        )
        m = label_pattern.match(text)
        if m:
            lbl = m.group("lbl") or ""
            num = m.group("num") or ""
            rest = (m.group("rest") or "").strip()

            if lbl.lower().startswith("fig"):
                lbl = "Fig."
            elif lbl.lower().startswith("prob"):
                lbl = "Problem"

            prefix = f"{lbl} {num}:".strip() if (lbl and num) else (f"{lbl} {num}".strip() if (lbl or num) else "")

            # Trim run-on textbook explanatory text
            stop_words_re = re.compile(
                r'^(.*?)(?:(?:\s*[:\-\u2013\(]\s*|\s+)(?:The\s+vapour|Water\s+and\s+carbon|On\s+complete\s+combustion|are\s+absorbed|formed\s+on\s+oxidation|formed\s+are|reach\s+the|is\s+collected|are\s+collected|showing\s+|which\s+is|used\s+for|in\s+two\s+different\s+phases|developed\s+chromatogram|extraction\s+of\s+comp|\(\s*extraction|\(\s*chromatography|chromatography\s+paper)).*$',
                re.IGNORECASE,
            )
            stop_match = stop_words_re.match(rest)
            title_body = stop_match.group(1).strip() if stop_match else rest

            title_body = re.sub(r"^[\s\'\"\`\-\:\;\(\[\{]+", "", title_body)
            title_body = re.sub(r"[\s\'\"\`\-\:\;\)\]\}]+$", "", title_body)

            if len(title_body) > 65:
                clauses = re.split(r'[,;\.\-\u2013]', title_body)
                title_body = clauses[0].strip()

            # Clean capitalization if English
            words = title_body.split()
            if words and not any(ord(c) > 127 for c in title_body):
                title_body = " ".join(
                    w.capitalize() if not w.isupper() and w.lower() not in ("of", "and", "in", "on", "for", "with", "to", "a", "an", "the") else w
                    for w in words
                )

            if prefix and title_body:
                return f"{prefix} {title_body}"
            elif prefix:
                return prefix
            elif title_body:
                return title_body

        return text[:70].strip()

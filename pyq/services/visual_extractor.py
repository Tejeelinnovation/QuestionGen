"""
Visual Asset Extractor (Diagrams, Figures, Graphs, Circuits & Tables) for PYQ Papers.

Design Principles:
- Zero local/server permanent disk storage: crops regions in memory and uploads
  PNG bytes directly to Google Drive (`PYQ-Visuals/<Board>_<Std>_<Subject>`).
- Reuses `document_ai_worker.engine.layout_analyzer` (`crop_bbox_from_page`,
  `compute_dhash`, `hamming_distance`, `normalize_bbox`) and `GoogleDriveClient`.
- Handles both digital PDFs (raster images + clustered vector drawings + tables)
  and scanned PDFs / mobile photos (via Gemini normalized [ymin, xmin, ymax, xmax]
  bounding boxes).
"""

from __future__ import annotations

import gc
import io
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

import pymupdf
from PIL import Image

from content_ingestion.storage.drive_client import GoogleDriveClient
from document_ai_worker.engine.layout_analyzer import (
    compute_dhash,
    crop_bbox_from_page,
    hamming_distance,
    normalize_bbox,
)

logger = logging.getLogger(__name__)

MAX_VISUALS_PER_PAPER = 10


def _rect_iou_or_overlap(b1: List[float], b2: List[float]) -> float:
    x_left = max(b1[0], b2[0])
    y_top = max(b1[1], b2[1])
    x_right = min(b1[2], b2[2])
    y_bottom = min(b1[3], b2[3])
    if x_right <= x_left or y_bottom <= y_top:
        return 0.0
    inter = (x_right - x_left) * (y_bottom - y_top)
    area1 = max(1.0, (b1[2] - b1[0]) * (b1[3] - b1[1]))
    area2 = max(1.0, (b2[2] - b2[0]) * (b2[3] - b2[1]))
    return inter / min(area1, area2)


def _is_meaningful_bbox(bbox: List[float], page_w: float, page_h: float) -> bool:
    w = bbox[2] - bbox[0]
    h = bbox[3] - bbox[1]
    if w < 45 or h < 36:
        return False
    # Ignore full-page scans / outer decorative page borders
    if w > page_w * 0.90 and h > page_h * 0.86:
        return False
    # Ignore narrow horizontal/vertical divider bars
    if (w > page_w * 0.65 and h < 18) or (h > page_h * 0.65 and w < 18):
        return False
    return True


def _cluster_vector_drawings(page: pymupdf.Page, page_w: float, page_h: float) -> List[List[float]]:
    """Group nearby vector paths (circuits, geometry figures, ray diagrams, graphs) into bboxes."""
    try:
        drawings = page.get_drawings()
    except Exception:
        return []
    if not drawings:
        return []

    raw_rects: List[List[float]] = []
    for d in drawings:
        r = d.get("rect")
        if not r:
            continue
        x0, y0, x1, y1 = float(r.x0), float(r.y0), float(r.x1), float(r.y1)
        w, h = x1 - x0, y1 - y0
        # Skip single full-page borders or hairline header/footer lines
        if w > page_w * 0.88 and h > page_h * 0.84:
            continue
        if w < 2 and h < 2:
            continue
        raw_rects.append([x0, y0, x1, y1])

    if not raw_rects:
        return []

    pad = 12.0
    clusters: List[List[float]] = []
    for rect in raw_rects:
        merged = False
        for cl in clusters:
            if not (
                rect[2] + pad < cl[0]
                or rect[0] - pad > cl[2]
                or rect[3] + pad < cl[1]
                or rect[1] - pad > cl[3]
            ):
                cl[0] = min(cl[0], rect[0])
                cl[1] = min(cl[1], rect[1])
                cl[2] = max(cl[2], rect[2])
                cl[3] = max(cl[3], rect[3])
                merged = True
                break
        if not merged:
            clusters.append(list(rect))

    # Second pass merge in case bridge segments connected clusters
    final_clusters: List[List[float]] = []
    for cl in clusters:
        merged = False
        for fc in final_clusters:
            if not (
                cl[2] + pad < fc[0]
                or cl[0] - pad > fc[2]
                or cl[3] + pad < fc[1]
                or cl[1] - pad > fc[3]
            ):
                fc[0] = min(fc[0], cl[0])
                fc[1] = min(fc[1], cl[1])
                fc[2] = max(fc[2], cl[2])
                fc[3] = max(fc[3], cl[3])
                merged = True
                break
        if not merged:
            final_clusters.append(cl)

    return [
        normalize_bbox([c[0] - 4, c[1] - 4, c[2] + 4, c[3] + 4], page_w, page_h)
        for c in final_clusters
        if _is_meaningful_bbox(c, page_w, page_h)
    ]


def _guess_question_context(page: pymupdf.Page, bbox: List[float]) -> Tuple[str, str]:
    """Find nearest question number and short caption near a visual bbox on a digital page."""
    try:
        blocks = [b for b in page.get_text("blocks") if b[6] == 0 and str(b[4]).strip()]
    except Exception:
        return "", ""

    best_q = ""
    best_caption = ""
    best_dist = 1e9
    cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0

    for b in blocks:
        bx0, by0, bx1, by1, txt = float(b[0]), float(b[1]), float(b[2]), float(b[3]), str(b[4]).strip()
        if by1 <= bbox[3] + 90 and by0 >= bbox[1] - 140:
            dist = abs(((by0 + by1) / 2.0) - cy) + 0.2 * abs(((bx0 + bx1) / 2.0) - cx)
            if dist < best_dist:
                m_q = re.search(r"(?:^|\n)\s*(?:Q\.?\s*|Question\s+)?(\d{1,3})\s*[\.\)\:]", txt, re.I)
                if m_q:
                    best_q = m_q.group(1)
                    best_dist = dist
                m_cap = re.search(r"(Fig\.?|Figure|Diagram|Graph|Table)\s*[\d\.\-:]*\s*[^\n]{0,80}", txt, re.I)
                if m_cap and not best_caption:
                    best_caption = " ".join(m_cap.group(0).split())[:140]

    return best_q, best_caption


def _detect_digital_page_candidates(page: pymupdf.Page) -> List[Dict[str, Any]]:
    """Detect embedded images, vector diagrams, and tables on a digital PDF page."""
    page_w = float(page.rect.width)
    page_h = float(page.rect.height)
    candidates: List[Dict[str, Any]] = []

    # 1. Tables
    try:
        tabs = page.find_tables()
        for tab in getattr(tabs, "tables", []) or []:
            if getattr(tab, "row_count", 0) < 2:
                continue
            nb = normalize_bbox(list(tab.bbox), page_w, page_h)
            if _is_meaningful_bbox(nb, page_w, page_h):
                q_no, cap = _guess_question_context(page, nb)
                candidates.append({"bbox": nb, "type": "table", "question_no": q_no, "caption": cap or "Reference table"})
    except Exception:
        pass

    # 2. Raster images
    try:
        for info in page.get_image_info(xrefs=True) or []:
            raw_b = info.get("bbox")
            if not raw_b:
                continue
            nb = normalize_bbox(list(raw_b), page_w, page_h)
            if _is_meaningful_bbox(nb, page_w, page_h):
                if not any(_rect_iou_or_overlap(nb, c["bbox"]) > 0.65 for c in candidates):
                    q_no, cap = _guess_question_context(page, nb)
                    candidates.append({"bbox": nb, "type": "diagram", "question_no": q_no, "caption": cap or "Question figure"})
    except Exception:
        pass

    # 3. Vector diagrams / circuits / geometric figures
    for vb in _cluster_vector_drawings(page, page_w, page_h):
        if not any(_rect_iou_or_overlap(vb, c["bbox"]) > 0.55 for c in candidates):
            q_no, cap = _guess_question_context(page, vb)
            candidates.append({"bbox": vb, "type": "diagram", "question_no": q_no, "caption": cap or "Diagram / figure"})

    return candidates


def _upload_crop_bytes(
    drive_client: Optional[GoogleDriveClient],
    png_bytes: bytes,
    *,
    filename: str,
    folder_segments: List[str],
) -> Tuple[str, str]:
    """Upload PNG bytes to Google Drive when configured; return (file_id, direct_url)."""
    if not png_bytes or drive_client is None:
        return "", ""
    try:
        res = drive_client.upload_bytes(
            png_bytes,
            destination_name=filename,
            mime_type="image/png",
            folder_path=folder_segments,
        )
        file_id = str(res.get("file_id") or "")
        direct_url = str(res.get("direct_url") or "")
        return file_id, direct_url
    except Exception as exc:
        logger.warning("PYQ visual Drive upload failed for %s: %s", filename, exc)
        return "", ""


def extract_and_upload_visuals(
    *,
    pdf_path: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
    board: str,
    standard: int,
    subject: str,
    exam_year: int,
    gemini_visuals: Optional[List[Dict[str, Any]]] = None,
    is_scanned: bool = False,
) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Detect, crop, deduplicate, and upload diagrams/graphs/circuits/tables to Google Drive.
    Returns (visual_assets_list, drive_configured_bool).
    """
    drive_client = GoogleDriveClient()
    drive_ok = drive_client.is_configured()
    safe_subj = re.sub(r"[^A-Za-z0-9_-]+", "_", subject or "General").strip("_") or "General"
    safe_board = re.sub(r"[^A-Za-z0-9_-]+", "_", board or "CBSE").strip("_") or "CBSE"
    folder_segments = ["PYQ-Visuals", f"{safe_board}_Class{standard}_{safe_subj}"]

    seen_dhashes: List[str] = []
    pending_crops: List[Dict[str, Any]] = []

    def _process_pil_crop(
        pil_img: Image.Image,
        *,
        page_num: int,
        vis_idx: int,
        vis_type: str,
        caption: str,
        question_no: str,
    ):
        if len(pending_crops) >= MAX_VISUALS_PER_PAPER:
            return
        if pil_img.width < 55 or pil_img.height < 45:
            return
        dh = compute_dhash(pil_img)
        if any(hamming_distance(dh, prev) <= 4 for prev in seen_dhashes):
            return
        seen_dhashes.append(dh)

        buf = io.BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        png_bytes = buf.getvalue()
        if len(png_bytes) < 900:
            return

        asset_id = f"p{page_num}_v{vis_idx}"
        fname = f"{safe_board}_{standard}_{safe_subj}_{exam_year}_{asset_id}_{vis_type}.png"
        pending_crops.append(
            {
                "asset_id": asset_id,
                "fname": fname,
                "png_bytes": png_bytes,
                "page": page_num,
                "type": vis_type or "diagram",
                "caption": (caption or "Diagram / Reference Visual")[:180],
                "question_no": str(question_no or "").strip(),
                "width": pil_img.width,
                "height": pil_img.height,
            }
        )

    # Case 1: Direct mobile camera photo (.jpg/.png/.webp)
    if image_bytes and gemini_visuals:
        try:
            with Image.open(io.BytesIO(image_bytes)) as src_img:
                rgb = src_img.convert("RGB")
                iw, ih = rgb.size
                for idx, item in enumerate(gemini_visuals[:MAX_VISUALS_PER_PAPER], 1):
                    bb = item.get("bbox_1000")
                    if not isinstance(bb, (list, tuple)) or len(bb) != 4:
                        continue
                    ymin, xmin, ymax, xmax = [float(v) for v in bb]
                    x0 = max(0, int((xmin / 1000.0) * iw) - 6)
                    y0 = max(0, int((ymin / 1000.0) * ih) - 6)
                    x1 = min(iw, int((xmax / 1000.0) * iw) + 6)
                    y1 = min(ih, int((ymax / 1000.0) * ih) + 6)
                    if x1 - x0 < 50 or y1 - y0 < 40:
                        continue
                    cropped = rgb.crop((x0, y0, x1, y1))
                    _process_pil_crop(
                        cropped,
                        page_num=1,
                        vis_idx=idx,
                        vis_type=str(item.get("type") or "diagram").lower(),
                        caption=str(item.get("caption") or ""),
                        question_no=str(item.get("question_no") or ""),
                    )
        except Exception as exc:
            logger.warning("Direct image visual crop failed: %s", exc)
        return assets, drive_ok

    # Case 2: PDF (either digital heuristic detection or Gemini 0-1000 bboxes on scanned PDFs)
    if pdf_path:
        doc = pymupdf.open(pdf_path)
        try:
            total_pages = min(len(doc), 40)
            by_page: Dict[int, List[Dict[str, Any]]] = {}
            if gemini_visuals:
                for gv in gemini_visuals:
                    if not isinstance(gv, dict):
                        continue
                    pno = int(gv.get("page") or 1)
                    if 1 <= pno <= total_pages:
                        by_page.setdefault(pno, []).append(gv)

            for page_idx in range(total_pages):
                if len(pending_crops) >= MAX_VISUALS_PER_PAPER:
                    break
                page_num = page_idx + 1
                page = doc[page_idx]
                pw, ph = float(page.rect.width), float(page.rect.height)

                page_candidates: List[Dict[str, Any]] = []
                if page_num in by_page:
                    for gv in by_page[page_num]:
                        bb = gv.get("bbox_1000")
                        if not isinstance(bb, (list, tuple)) or len(bb) != 4:
                            continue
                        ymin, xmin, ymax, xmax = [float(v) for v in bb]
                        pdf_bbox = normalize_bbox(
                            [
                                (xmin / 1000.0) * pw - 4,
                                (ymin / 1000.0) * ph - 4,
                                (xmax / 1000.0) * pw + 4,
                                (ymax / 1000.0) * ph + 4,
                            ],
                            pw,
                            ph,
                        )
                        if _is_meaningful_bbox(pdf_bbox, pw, ph):
                            page_candidates.append(
                                {
                                    "bbox": pdf_bbox,
                                    "type": str(gv.get("type") or "diagram").lower(),
                                    "caption": str(gv.get("caption") or ""),
                                    "question_no": str(gv.get("question_no") or ""),
                                }
                            )
                elif not is_scanned:
                    page_candidates = _detect_digital_page_candidates(page)

                for vis_idx, cand in enumerate(page_candidates, 1):
                    if len(pending_crops) >= MAX_VISUALS_PER_PAPER:
                        break
                    pix = None
                    try:
                        pix = crop_bbox_from_page(page, cand["bbox"], dpi=180)
                        pil_img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
                        _process_pil_crop(
                            pil_img,
                            page_num=page_num,
                            vis_idx=vis_idx,
                            vis_type=cand["type"],
                            caption=cand["caption"],
                            question_no=cand["question_no"],
                        )
                    except Exception as crop_exc:
                        logger.debug("Page %s visual crop error: %s", page_num, crop_exc)
                    finally:
                        pix = None
        finally:
            doc.close()
            gc.collect()

    def _upload_one(crop: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        file_id, url = _upload_crop_bytes(
            drive_client if drive_ok else None,
            crop["png_bytes"],
            filename=crop["fname"],
            folder_segments=folder_segments,
        )
        if not url and drive_ok:
            return None
        return {
            "asset_id": crop["asset_id"],
            "page": crop["page"],
            "type": crop["type"],
            "caption": crop["caption"],
            "question_no": crop["question_no"],
            "topic_name": "",
            "drive_file_id": file_id,
            "url": url,
            "width": crop["width"],
            "height": crop["height"],
        }

    assets: List[Dict[str, Any]] = []
    if pending_crops:
        if drive_ok and len(pending_crops) > 1:
            # Resolve/create target folder once on first upload before parallelizing remaining crops
            first_res = _upload_one(pending_crops[0])
            if first_res:
                assets.append(first_res)
            with ThreadPoolExecutor(max_workers=4) as pool:
                for res_item in pool.map(_upload_one, pending_crops[1:]):
                    if res_item:
                        assets.append(res_item)
        else:
            for crop in pending_crops:
                res_item = _upload_one(crop)
                if res_item:
                    assets.append(res_item)

    return assets, drive_ok


def link_visuals_to_questions(
    questions: List[Dict[str, Any]],
    visual_assets: List[Dict[str, Any]],
) -> None:
    """
    Match extracted visual assets to questions via `question_no` (with fallback
    matching) and populate `question["visual_refs"]` + `asset["topic_name"]`.
    """
    if not questions or not visual_assets:
        return

    q_by_no: Dict[str, Dict[str, Any]] = {}
    for q in questions:
        qno = re.sub(r"[^0-9A-Za-z]+", "", str(q.get("question_no") or "")).lower()
        if qno and qno not in q_by_no:
            q_by_no[qno] = q

    for asset in visual_assets:
        raw_qno = re.sub(r"[^0-9A-Za-z]+", "", str(asset.get("question_no") or "")).lower()
        target_q = q_by_no.get(raw_qno) if raw_qno else None
        if target_q is None and raw_qno:
            # Prefix match e.g. '14a' -> '14'
            digits = re.match(r"(\d+)", raw_qno)
            if digits:
                target_q = q_by_no.get(digits.group(1))
        if target_q is not None:
            refs = target_q.setdefault("visual_refs", [])
            if asset["asset_id"] not in refs:
                refs.append(asset["asset_id"])
            if not asset.get("topic_name"):
                asset["topic_name"] = str(target_q.get("topic_name") or "")

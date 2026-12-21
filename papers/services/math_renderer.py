r"""
papers/services/math_renderer.py

Permanent, low-RAM LaTeX -> standalone vector SVG renderer powered by `mathjax-full`.

Architecture:
- Lazy-starts a single persistent Node.js subprocess (`papers/mathjax_worker/render.mjs`)
  with stdin/stdout JSON line protocol (~25-35 MB RSS, zero Chromium/browser needed).
- Caches every rendered SVG by SHA-256 `(latex, display)` on disk inside the caller's
  `asset_dir` (so 50 sets × repeated formulas are rendered only once).
- Supports all textbook LaTeX environments via MathJax `AllPackages`:
  `bmatrix`, `pmatrix`, `vmatrix`, `Vmatrix`, `cases`, `aligned`, nested `\frac`/`\dfrac`,
  `\sqrt`, `\left`/`\right`, integrals, limits, summations, vectors, and `\ce{...}` (mhchem).
- Gracefully degrades (returns `None`) if Node or `mathjax-full` is unavailable or if an
  expression has invalid syntax, letting `pdf_export.py` fall back to Phase 1 HTML/Unicode.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_WORKER_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "mathjax_worker")
_WORKER_SCRIPT = os.path.join(_WORKER_DIR, "render.mjs")
_WORKER_MODULES = os.path.join(_WORKER_DIR, "node_modules", "mathjax-full")

# 1ex in standard math fonts ≈ 0.48 * font_size_pt; slight bump (0.52) matches body x-height.
_EX_TO_PT_RATIO = 0.52
# Maximum inline/display equation width for A4 portrait (595pt - 2 * 40pt margins - padding)
_DEFAULT_MAX_WIDTH_PT = 455.0


@dataclass(frozen=True)
class RenderedMathSvg:
    svg: str
    width_ex: float
    height_ex: float
    vertical_align_ex: float

    def metrics_pt(
        self,
        font_size_pt: float = 9.8,
        max_width_pt: float = _DEFAULT_MAX_WIDTH_PT,
    ) -> Tuple[float, float, float]:
        """Return `(width_pt, height_pt, vertical_align_pt)` scaled to fit A4 width."""
        scale = font_size_pt * _EX_TO_PT_RATIO
        w = max(4.0, self.width_ex * scale)
        h = max(4.0, self.height_ex * scale)
        va = self.vertical_align_ex * scale
        if w > max_width_pt and w > 0:
            shrink = max_width_pt / w
            w *= shrink
            h *= shrink
            va *= shrink
        return round(w, 2), round(h, 2), round(va, 2)


class _MathJaxWorkerClient:
    """Thread-safe singleton client managing the persistent `mathjax-full` Node worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._available_checked = False
        self._available = False
        # Tiny bounded in-memory cache of recent formulas (capped to avoid RAM growth on Render)
        self._mem_cache: Dict[str, Optional[RenderedMathSvg]] = {}
        self._mem_cache_max = 192

    def is_available(self) -> bool:
        if os.environ.get("DISABLE_MATHJAX_SVG", "").strip().lower() in ("1", "true", "yes"):
            return False
        if not self._available_checked:
            node_bin = shutil.which("node")
            self._available = bool(
                node_bin and os.path.isfile(_WORKER_SCRIPT) and os.path.isdir(_WORKER_MODULES)
            )
            self._available_checked = True
            if not self._available:
                logger.info(
                    "MathJax SVG worker unavailable (node=%s, script=%s, modules=%s); "
                    "using Phase 1 HTML/Unicode math fallback.",
                    bool(node_bin),
                    os.path.isfile(_WORKER_SCRIPT),
                    os.path.isdir(_WORKER_MODULES),
                )
        return self._available

    def _ensure_proc(self) -> Optional[subprocess.Popen[str]]:
        if not self.is_available():
            return None
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        node_bin = shutil.which("node")
        if not node_bin:
            return None
        try:
            self._proc = subprocess.Popen(
                [node_bin, "--max-old-space-size=96", _WORKER_SCRIPT],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
            return self._proc
        except Exception as exc:
            logger.warning("Failed to spawn MathJax worker: %s", exc)
            self._proc = None
            return None

    @staticmethod
    def _cache_key(latex: str, display: bool) -> str:
        raw = f"{'D' if display else 'I'}:{latex.strip()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _clean_svg_for_mupdf(svg_markup: str) -> str:
        """
        Ensure MathJax SVG renders cleanly in PyMuPDF Story:
        - Replace CSS `currentColor` with solid `#000000` (MuPDF SVG parser expects explicit color).
        - Ensure explicit `xmlns="http://www.w3.org/2000/svg"`.
        """
        s = svg_markup.replace("currentColor", "#000000")
        if 'xmlns="' not in s:
            s = s.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
        # Strip role/focusable attributes just in case
        s = re.sub(r'\s(?:role|focusable|aria-hidden)="[^"]*"', "", s)
        return s

    def render(self, latex: str, *, display: bool = False) -> Optional[RenderedMathSvg]:
        """Render a single LaTeX string to SVG (cached), returning `None` on failure."""
        clean = (latex or "").strip()
        if not clean:
            return None
        key = self._cache_key(clean, display)

        with self._lock:
            if key in self._mem_cache:
                return self._mem_cache[key]

            proc = self._ensure_proc()
            if proc is None or proc.stdin is None or proc.stdout is None:
                return None

            try:
                payload = json.dumps({"latex": clean, "display": display}, ensure_ascii=False)
                proc.stdin.write(payload + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
                if not line:
                    self._reset_proc()
                    return None
                data = json.loads(line)
            except Exception as exc:
                logger.warning("MathJax worker call failed: %s", exc)
                self._reset_proc()
                return None

            if not data.get("ok") or not data.get("svg"):
                logger.debug("MathJax rejected LaTeX %r: %s", clean[:120], data.get("error"))
                self._store_cache(key, None)
                return None

            rendered = RenderedMathSvg(
                svg=self._clean_svg_for_mupdf(data["svg"]),
                width_ex=float(data.get("width_ex") or 1.0),
                height_ex=float(data.get("height_ex") or 1.0),
                vertical_align_ex=float(data.get("vertical_align_ex") or 0.0),
            )
            self._store_cache(key, rendered)
            return rendered

    def validate(self, latex: str, *, display: bool = False) -> Tuple[bool, Optional[str]]:
        """Validate a LaTeX expression strictly with MathJax's TeX parser."""
        clean = (latex or "").strip()
        if not clean:
            return True, None
        if not self.is_available():
            return True, None

        with self._lock:
            proc = self._ensure_proc()
            if proc is None or proc.stdin is None or proc.stdout is None:
                return True, None
            try:
                payload = json.dumps({"latex": clean, "display": display}, ensure_ascii=False)
                proc.stdin.write(payload + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
                if not line:
                    self._reset_proc()
                    return True, None
                data = json.loads(line)
                if data.get("ok"):
                    return True, None
                return False, str(data.get("error") or "Invalid LaTeX syntax")
            except Exception as exc:
                self._reset_proc()
                return True, str(exc)

    def _store_cache(self, key: str, value: Optional[RenderedMathSvg]) -> None:
        if len(self._mem_cache) >= self._mem_cache_max:
            # Drop oldest inserted entry (dict preserves insertion order in Python 3.7+)
            oldest = next(iter(self._mem_cache))
            self._mem_cache.pop(oldest, None)
        self._mem_cache[key] = value

    def _reset_proc(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None

    def close(self) -> None:
        with self._lock:
            self._reset_proc()


_client = _MathJaxWorkerClient()
atexit.register(_client.close)


def is_mathjax_available() -> bool:
    return _client.is_available()


def render_latex_to_svg(latex: str, *, display: bool = False) -> Optional[RenderedMathSvg]:
    return _client.render(latex, display=display)


def render_latex_to_svg_file(
    latex: str,
    asset_dir: str,
    *,
    display: bool = False,
    font_size_pt: float = 9.8,
    max_width_pt: float = _DEFAULT_MAX_WIDTH_PT,
) -> Optional[Tuple[str, float, float, float]]:
    """
    Render `latex` to a SHA-256-named `.svg` file inside `asset_dir` (reusing if cached).
    Returns `(relative_filename, width_pt, height_pt, vertical_align_pt)` or `None`.
    """
    clean = (latex or "").strip()
    if not clean:
        return None
    rendered = _client.render(clean, display=display)
    if rendered is None:
        return None

    os.makedirs(asset_dir, exist_ok=True)
    digest = hashlib.sha256(f"{'D' if display else 'I'}:{clean}".encode("utf-8")).hexdigest()[:20]
    rel_name = f"math_{digest}.svg"
    full_path = os.path.join(asset_dir, rel_name)
    if not os.path.isfile(full_path):
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(rendered.svg)

    w_pt, h_pt, va_pt = rendered.metrics_pt(font_size_pt=font_size_pt, max_width_pt=max_width_pt)
    return rel_name, w_pt, h_pt, va_pt


def validate_latex_with_mathjax(latex: str, *, display: bool = False) -> Tuple[bool, Optional[str]]:
    return _client.validate(latex, display=display)


def validate_text_math_blocks(text: str) -> List[Dict[str, str]]:
    """
    Extract all `$...$`, `$$...$$`, `\\(...\\)`, and `\\[...\\]` blocks from `text`
    and validate each with MathJax. Returns a list of error dicts (empty if all valid).
    """
    if not text or not is_mathjax_available():
        return []
    errors: List[Dict[str, str]] = []
    pattern = re.compile(
        r"(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\$[^\$]+?\$|\\\([\s\S]*?\\\))"
    )
    for m in pattern.finditer(text):
        tok = m.group(1)
        display = tok.startswith("$$") or tok.startswith("\\[")
        if tok.startswith("$$") and tok.endswith("$$"):
            inner = tok[2:-2]
        elif tok.startswith(("\\[", "\\(")):
            inner = tok[2:-2]
        else:
            inner = tok[1:-1]
        ok, err = validate_latex_with_mathjax(inner, display=display)
        if not ok:
            errors.append({"latex": inner.strip(), "error": err or "Invalid syntax"})
    return errors


def close_mathjax_worker() -> None:
    _client.close()

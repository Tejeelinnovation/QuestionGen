import readline from "node:readline";
import { mathjax } from "mathjax-full/js/mathjax.js";
import { TeX } from "mathjax-full/js/input/tex.js";
import { SVG } from "mathjax-full/js/output/svg.js";
import { liteAdaptor } from "mathjax-full/js/adaptors/liteAdaptor.js";
import { RegisterHTMLHandler } from "mathjax-full/js/handlers/html.js";
import { AllPackages } from "mathjax-full/js/input/tex/AllPackages.js";

const adaptor = liteAdaptor();
RegisterHTMLHandler(adaptor);

const tex = new TeX({
  packages: AllPackages,
  formatError: (_jax, err) => {
    throw new Error(err.message || String(err));
  },
});

const svg = new SVG({
  fontCache: "none", // Standalone SVGs with inline paths for PyMuPDF Story
});

const doc = mathjax.document("", { InputJax: tex, OutputJax: svg });

// Convert a single TeX expression into standalone SVG + exact pt metrics
function renderOne(latex, display = false) {
  const node = doc.convert(String(latex || ""), { display: Boolean(display) });
  const svgNode = adaptor.firstChild(node);
  if (!svgNode) {
    throw new Error("MathJax produced empty SVG node");
  }
  const widthAttr = adaptor.getAttribute(svgNode, "width") || "1ex";
  const heightAttr = adaptor.getAttribute(svgNode, "height") || "1ex";
  const styleAttr = adaptor.getAttribute(svgNode, "style") || "";
  const svgMarkup = adaptor.outerHTML(svgNode);

  // Check if MathJax embedded a merror box despite formatError
  if (svgMarkup.includes('data-mml-node="merror"')) {
    throw new Error("MathJax returned merror node");
  }

  return {
    ok: true,
    svg: svgMarkup,
    width_ex: parseEx(widthAttr, 1.0),
    height_ex: parseEx(heightAttr, 1.0),
    vertical_align_ex: parseVerticalAlignEx(styleAttr),
  };
}

function parseEx(val, fallback) {
  const m = String(val || "").match(/(-?\d+(?:\.\d+)?)\s*ex/i);
  return m ? parseFloat(m[1]) : fallback;
}

function parseVerticalAlignEx(style) {
  const m = String(style || "").match(/vertical-align:\s*(-?\d+(?:\.\d+)?)\s*ex/i);
  return m ? parseFloat(m[1]) : 0.0;
}

const rl = readline.createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});

rl.on("line", (line) => {
  const trimmed = line.trim();
  if (!trimmed) return;
  let req;
  try {
    req = JSON.parse(trimmed);
  } catch (err) {
    process.stdout.write(JSON.stringify({ ok: false, error: `Invalid JSON: ${err.message}` }) + "\n");
    return;
  }

  if (req.op === "ping") {
    process.stdout.write(JSON.stringify({ ok: true, pong: true }) + "\n");
    return;
  }

  if (req.op === "batch" && Array.isArray(req.items)) {
    const results = req.items.map((item) => {
      try {
        return renderOne(item.latex, item.display);
      } catch (err) {
        return { ok: false, error: err.message || String(err) };
      }
    });
    process.stdout.write(JSON.stringify({ ok: true, results }) + "\n");
    return;
  }

  try {
    const res = renderOne(req.latex, req.display);
    process.stdout.write(JSON.stringify(res) + "\n");
  } catch (err) {
    process.stdout.write(JSON.stringify({ ok: false, error: err.message || String(err) }) + "\n");
  }
});

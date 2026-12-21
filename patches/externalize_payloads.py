#!/usr/bin/env python3
"""Move large embedded Briefly payloads into same-site assets."""

from __future__ import annotations

import base64
import hashlib
import gzip
import re
from pathlib import Path


PAYLOADS = {
    "embedded-briefly-vision-runtime.js": "briefly-vision-runtime.js",
    "embedded-briefly-vision-data.js": "briefly-vision-data.js",
    "embedded-focus-model": "focus-model.js",
    "embedded-safety-model": "safety-model.js",
}


def _externalize_data_uris(value: str, assets: Path) -> str:
    """Store curated preview pixels as local image files and keep paths in JSON."""
    extensions = {"jpeg": "jpg", "png": "png", "webp": "webp", "gif": "gif", "svg+xml": "svg"}
    pattern = re.compile(r"data:image/(jpeg|png|webp|gif|svg\+xml);base64,([A-Za-z0-9+/=_-]+)", re.I)

    def replace(match: re.Match[str]) -> str:
        mime = match.group(1).lower()
        raw = base64.b64decode(match.group(2), altchars=b"-_", validate=True)
        digest = hashlib.sha256(raw).hexdigest()[:20]
        filename = f"curated-preview-{digest}.{extensions[mime]}"
        target = assets / filename
        if not target.exists():
            target.write_bytes(raw)
        return "assets/" + filename

    return pattern.sub(replace, value)


def externalize_payloads(html: str, output_dir: Path) -> str:
    """Write payload assets and replace bulky inline blocks with local references."""
    assets = output_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    for element_id, filename in PAYLOADS.items():
        pattern = re.compile(
            r'<script\b(?=[^>]*\bid=["\']' + re.escape(element_id)
            + r'["\'])[^>]*>(.*?)</script\s*>',
            re.I | re.S,
        )
        match = pattern.search(html)
        if not match:
            raise ValueError(f"Missing embedded payload: {element_id}")
        packed = base64.b64decode(match.group(1).strip(), validate=True)
        data = gzip.decompress(packed)
        if element_id in {"embedded-focus-model", "embedded-safety-model"}:
            global_name = "__brieflyFocusModel" if "focus" in element_id else "__brieflySafetyModel"
            data = f"window.{global_name}=".encode() + data + b";\n"
        (assets / filename).write_bytes(data)
        html = html[: match.start()] + html[match.end() :]

    for element_id, global_name in (
        ("curated-data", "__brieflyCuratedData"),
        ("brief-keyword-taxonomy", "__brieflyKeywordTaxonomy"),
    ):
        pattern = re.compile(
            r'<script\b(?=[^>]*\bid=["\']' + re.escape(element_id)
            + r'["\'])[^>]*>(.*?)</script\s*>',
            re.I | re.S,
        )
        match = pattern.search(html)
        if not match:
            raise ValueError(f"Missing JSON payload: {element_id}")
        payload = match.group(1).strip()
        if element_id == "curated-data":
            payload = _externalize_data_uris(payload, assets)
        (assets / f"{element_id}.js").write_text(f"window.{global_name}={payload};\n", encoding="utf-8")
        html = html[: match.start()] + html[match.end() :]

    tag = (
        '<script src="assets/curated-data.js"></script>\n'
        '  <script src="assets/brief-keyword-taxonomy.js"></script>\n'
    )
    html = html.replace("<script>\n  'use strict';", tag + "<script>\n  'use strict';", 1)
    html = html.replace(
        "let curatedCatalog={bundles:{},images:{}};try{curatedCatalog=JSON.parse(document.getElementById('curated-data')?.textContent||'{}');}catch{}",
        "let curatedCatalog=window.__brieflyCuratedData||{bundles:{},images:{}};",
        1,
    )
    html = html.replace(
        "const keywordTaxonomy=(()=>{try{return JSON.parse(document.getElementById('brief-keyword-taxonomy')?.textContent||'{}');}catch{return {};}})();",
        "const keywordTaxonomy=window.__brieflyKeywordTaxonomy||{};",
        1,
    )

    guide = '''<details class="quick-guide" style="margin:0 0 18px;padding:14px 18px;background:#f8f6f1;border:1px solid #e8e2d8;border-radius:12px">
      <summary style="cursor:pointer;font-weight:650">A quick guide to better references</summary>
      <div style="max-width:760px;line-height:1.55;color:#555;margin-top:10px">
        <h2 style="font-size:1rem;margin:14px 0 4px">Start with a clear subject</h2>
        <p style="margin:0 0 10px">Enter a subject, a design medium, or both: “olive oil bottle label”, “editorial portrait photography”, or “wayfinding icons”. Add a few distinct phrases to compare directions. Briefly searches each phrase across its offline reference catalog and public image, icon, and video libraries. Refine broad searches with details such as material, audience, region, mood, or production method.</p>
        <h2 style="font-size:1rem;margin:14px 0 4px">Read the source details</h2>
        <p style="margin:0 0 10px">Every result is a research lead. Open its original source to check the full image, creator, license, and usage terms before sharing or publishing it. A preview or a license label does not grant permission to reuse someone else’s work. Use the source link to credit the creator or ask about permission.</p>
        <h2 style="font-size:1rem;margin:14px 0 4px">Build a useful board</h2>
        <p style="margin:0">Save promising results to a mood board, keep notes about what you want to explore, and export the board for your working files. Generated pattern studies are clearly marked as exercises; they are separate from sourced references. Your recent briefs and trusted designer settings stay in this browser.</p>
      </div>
    </details>'''
    html = html.replace(
        '<header class="hero"><div><h1>Find your references.</h1><p>Browse images, icons and videos from multiple design perspectives.</p></div><div class="summary" id="summary" aria-live="polite"></div></header>',
        '<header class="hero"><div><h1>Find your references.</h1><p>Browse images, icons and videos from multiple design perspectives.</p></div><div class="summary" id="summary" aria-live="polite"></div></header>\n    ' + guide,
        1,
    )

    html = html.replace(
        "async function localVisionScript(name){let url=name,temporary=false;const packed=byId('embedded-'+name);if(packed&&typeof DecompressionStream==='function'){try{const raw=atob(packed.textContent.trim()),bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));const file=await new Response(stream).blob();url=URL.createObjectURL(new Blob([file],{type:'text/javascript'}));temporary=true;}catch{url=name;}}return new Promise((resolve,reject)=>{const script=element('script');script.src=url;script.onload=()=>{if(temporary)URL.revokeObjectURL(url);resolve();};script.onerror=()=>{if(temporary)URL.revokeObjectURL(url);reject(Error('Image-check model file unavailable'));};document.head.append(script);});}",
        "function localVisionScript(name){return new Promise((resolve,reject)=>{const script=element('script');script.src='assets/'+name;script.onload=()=>resolve();script.onerror=()=>reject(Error('Image-check model file unavailable'));document.head.append(script);});}",
        1,
    )
    html = html.replace(
        "let focusModelPromise=null;\n  async function loadFocusModel(){if(!focusModelPromise)focusModelPromise=(async()=>{const tf=await loadVisionRuntime();await tf.ready();await localVisionScript('focus-model.js');const data=window.__brieflyFocusModel;delete window.__brieflyFocusModel;",
        1,
    )
    html = html.replace(
        "let safetyModelPromise=null;\n  async function loadSafetyModel(){if(!safetyModelPromise)safetyModelPromise=(async()=>{const tf=await loadVisionRuntime();await tf.ready();await localVisionScript('safety-model.js');const data=window.__brieflySafetyModel;delete window.__brieflySafetyModel;",
        1,
    )

    return html


def main() -> None:
    path = Path(__file__).resolve().parents[1] / "index.html"
    html = path.read_text(encoding="utf-8")
    html = externalize_payloads(html, path.parent)
    path.write_text(html, encoding="utf-8", newline="")
    copy = path.with_name("briefly-2.9.3.html")
    copy.write_text(html, encoding="utf-8", newline="")


if __name__ == "__main__":
    main()

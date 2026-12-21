#!/usr/bin/env python3
"""Acceptance verifier for the Briefly 2.9.3 static HTML deliverable.

Inspects the supplied source and built page, runs Node syntax and VM contract
checks, and executes live + connected + disconnected Playwright browser smoke
checks when ``--browser-smoke`` is passed. Skipped checks never count as passed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

MAX_PART1_BYTES = 6 * 1024
MAX_TOTAL_GROWTH_BYTES = 60 * 1024
RIGHTS_TEXT = "Reference only · © the photographer — open the original post to credit or ask for use."
TOOLTIP_TEXT = "Research reference. Photographers keep all rights."

# Valid 1x1 PNG (68 bytes) used by local test relay thumbnail & preview-proxy fixtures.
TINY_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
TINY_PNG_B64 = base64.b64encode(TINY_PNG_BYTES).decode("ascii")


def _check(name: str, ok: bool | None, detail: str, **extra: Any) -> dict[str, Any]:
    status = "skipped" if ok is None else ("pass" if ok else "fail")
    row: dict[str, Any] = {"name": name, "status": status, "detail": detail}
    if extra:
        row.update(extra)
    return row


def _extract_main_script(html: str) -> str | None:
    """Get the app script, preferring the contract's strict-mode entrypoint."""
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script\s*>", html, re.I | re.S)
    for script in scripts:
        if re.match(r"\s*'use strict'\s*;", script):
            return script
    return next((s for s in scripts if s.strip()), None)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _embedded_blocks(html: str) -> dict[str, list[str]]:
    """Return exact data-URI and JSON script payloads (including block text)."""
    data_uris = re.findall(
        r"data:[^\"'\s<>;,]+(?:;[^\"'\s<>;,]*)*;base64,[A-Za-z0-9+/=_-]+",
        html,
        re.I,
    )
    json_blocks = re.findall(
        r"<script\b(?=[^>]*\btype\s*=\s*['\"](?:application|text)/json['\"])[^>]*>.*?</script\s*>",
        html,
        re.I | re.S,
    )
    return {"data_uri_base64": data_uris, "json_script_blocks": json_blocks}


def _function_source(script: str, name: str) -> str | None:
    """Extract a top-level named function or const/let arrow/function body."""
    patterns = [
        re.compile(r"(?:async\s+)?function\s+" + re.escape(name) + r"\s*\("),
        re.compile(r"(?:const|let|var)\s+" + re.escape(name) + r"\s*=\s*(?:async\s*)?(?:function\b[^{}]*|(?:\([^)]*\)|[\w$]+)\s*=>)\s*\{"),
    ]
    match = next((p.search(script) for p in patterns if p.search(script)), None)
    if not match:
        return None
    start = match.start()
    brace = script.find("{", match.start(), match.end() + 1)
    if brace < 0:
        brace = script.find("{", match.end())
    if brace < 0:
        return None
    depth = 0
    quote: str | None = None
    escaped = False
    line_comment = block_comment = False
    i = brace
    while i < len(script):
        c = script[i]
        n = script[i + 1] if i + 1 < len(script) else ""
        if line_comment:
            if c in "\r\n":
                line_comment = False
        elif block_comment:
            if c == "*" and n == "/":
                block_comment = False
                i += 1
        elif quote:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == quote:
                quote = None
        elif c == "/" and n == "/":
            line_comment = True
            i += 1
        elif c == "/" and n == "*":
            block_comment = True
            i += 1
        elif c in "'\"`":
            quote = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return script[start : i + 1]
        i += 1
    return None


def _node(script: str, timeout: int = 30) -> tuple[bool, str]:
    node = shutil.which("node")
    if not node:
        return False, "Node.js is not installed or not on PATH."
    with tempfile.TemporaryDirectory(prefix="briefly-verify-") as temp_dir:
        path = Path(temp_dir) / "inline.js"
        path.write_text(script, encoding="utf-8", newline="")
        proc = subprocess.run([node, "--check", str(path)], capture_output=True, text=True, timeout=timeout)
        output = (proc.stdout + proc.stderr).strip()
        return proc.returncode == 0, output or f"node --check exited {proc.returncode}."


def _run_vm_contract(script: str) -> tuple[bool, str]:
    """Run isolated contract functions in Node's VM, without executing the app."""
    names = [
        "festivalIntent",
        "festivalTitleMatches",
        "briefQueries",
        "parseSocialPostUrl",
        "stripHashtags",
        "cleanSocialCaption",
        "isSocialAdOrLogin",
        "socialPostTitle",
        "socialSourcesAvailable",
        "socialBriefQueries",
    ]
    extracted = {name: _function_source(script, name) for name in names}
    missing = [name for name, value in extracted.items() if not value]
    if missing:
        return False, "Could not extract required functions: " + ", ".join(missing)
    reserved_match = re.search(r"const\s+IG_RESERVED_PATHS\s*=\s*new\s+Set\([^)]*\);", script)
    reserved_decl = reserved_match.group(0) if reserved_match else "const IG_RESERVED_PATHS=new Set(['explore','discover','accounts','stories','tags','tag','login','p','reel','tv']);"

    harness = (
        r'''
const holidayNames=['national day','independence day'];
const holidayCountries={kuwait:['kuwait','kuwaiti']};
const normalizedText=value=>String(value||'').toLowerCase().replace(/[^a-z0-9 ]/g,' ').replace(/\s+/g,' ').trim();
const titleText=image=>String(image.title||'').toLowerCase();
const wordEvidence=(text,term)=>new RegExp('\\b'+String(term).replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'\\b','i').test(text);
let wholeWebRelayState='unknown';
let desktopBridge=false;
const freeOnlineAvailable=()=>true;
const hasConnectedSources=()=>false;
global.window={location:{protocol:'https:'}};
global.navigator={onLine:true};
'''
        + reserved_decl
        + "\n"
        + "\n".join(extracted.values())
        + r'''
const assert = require('node:assert/strict');
// Part 1: festivalIntent & festivalTitleMatches
const intent = festivalIntent('Kuwait national day parade');
assert(intent && intent.country==='kuwait', 'Expected kuwait country');
const alias = festivalIntent('Kuwaiti national day');
assert(alias && alias.country==='kuwait', 'Expected kuwaiti alias normalized to kuwait');
assert(festivalTitleMatches({title:'Kuwait parade'}, {event:{country:'kuwait',name:'national day',aliases:['national day']}}));
assert(festivalTitleMatches({title:'Kuwait fireworks'}, {event:{country:'kuwait',name:'national day',aliases:['national day']}}));
assert(festivalTitleMatches({title:'Arabic Dance on Kuwait National Day 25-02-2016'}, {event:{country:'kuwait',name:'national day',aliases:['national day']}}));
assert(!festivalTitleMatches({title:'Wolf parade'}, {event:{country:'kuwait',name:'national day',aliases:['national day']}}));

// Part 2: URL validation & Instagram handle omission (Finding 3)
const ig = parseSocialPostUrl('https://www.instagram.com/p/ABC123/?igsh=x','Instagram');
assert(ig && ig.platform==='Instagram' && ig.url==='https://www.instagram.com/p/ABC123/' && ig.handle==='','Handleless IG post must omit handle, not assign @instagram');
const igUser = parseSocialPostUrl('https://www.instagram.com/kuwait_photo/p/ABC123/','Instagram');
assert(igUser && igUser.handle==='@kuwait_photo', 'User-prefixed IG post should keep real handle');
for (const u of [
  'https://instagram.com/coffee/',
  'https://instagram.com/explore/',
  'https://instagram.com/explore/p/ABC123/',
  'https://instagram.com/discover/reel/ABC123/',
  'https://instagram.com/accounts/p/ABC123/',
  'https://instagram.com/tags/p/ABC123/',
  'https://instagram.com/p/p/ABC123/',
  'https://instagram.com/accounts/login/',
  'https://instagram.com/stories/x/1',
  'https://instagram.com/tags/coffee'
]) assert.equal(parseSocialPostUrl(u,'Instagram'),null,'Should reject '+u);

const tt = parseSocialPostUrl('https://www.tiktok.com/@maker/video/123456?lang=en','TikTok');
assert(tt && tt.platform==='TikTok' && tt.handle==='@maker');
for (const u of [
  'https://tiktok.com/@maker',
  'https://tiktok.com/tag/coffee',
  'https://tiktok.com/@maker/photo/123',
  'https://tiktok.com/discover/kuwait'
]) assert.equal(parseSocialPostUrl(u,'TikTok'),null,'Should reject '+u);

// Part 2: Caption cleaning, title-only enforcement, and ad rejection (Finding 2)
assert.equal(cleanSocialCaption('  Coffee #wolf packaging\nlaunch  ').length <= 110,true);
assert(!cleanSocialCaption('<b>Coffee</b>').includes('<b>'));
assert.equal(socialPostTitle({title:'',pageTitle:'',snippet:'Kuwait national day parade'}),'','Titleless post must not fall back to snippet');
assert.equal(socialPostTitle({title:'#kuwait #parade',snippet:'Kuwait parade'}),'','Hashtag-only title must become empty');
assert.equal(socialPostTitle({title:'Kuwait parade',hasOwnTitle:false}),'','hasOwnTitle=false must be rejected');
assert.equal(isSocialAdOrLogin({title:'Kuwait parade',paid:true}),true,'paid flag must be rejected');
assert.equal(isSocialAdOrLogin({title:'Kuwait parade',snippet:'Sponsored post'}),true,'sponsored snippet must be rejected');
assert.equal(isSocialAdOrLogin({title:'Kuwait parade #ad'}),true,'#ad must be rejected');
assert.equal(isSocialAdOrLogin({title:'Kuwait national day parade celebration',snippet:'Great photo'}),false,'legit post must be allowed');

// Part 2: Relay state gating (Finding 1)
wholeWebRelayState='unknown';
assert.equal(socialSourcesAvailable(),true,'Online https with unknown relay can probe');
wholeWebRelayState='unavailable';
assert.equal(socialSourcesAvailable(),false,'Confirmed unavailable relay must gate socialSourcesAvailable() to false');
wholeWebRelayState='connected';
assert.equal(socialSourcesAvailable(),true,'Connected relay is available');

// Part 2: Site-restricted query ladder
const base = {q1:'coffee packaging one',q2:'coffee packaging two',q3:'coffee packaging three',subjectCore:'coffee packaging',subject:'coffee packaging',event:null};
const q = socialBriefQueries(base);
assert(Array.isArray(q) && q.length>0 && q.length<=6);
assert(q.every(x => typeof x.query==='string' && /^site:(instagram|tiktok)\.com\s/i.test(x.query)));
const e = socialBriefQueries({q1:'kuwait national day celebration',q2:'kuwait parade',q3:'kuwait national day fireworks',subjectCore:'kuwait national day',subject:'kuwait national day',event:{country:'kuwait',name:'National Day',aliases:[],query:'kuwait national day'}});
assert(e.some(x=>/site:instagram\.com kuwait parade/i.test(x.query)));
assert(e.some(x=>/site:tiktok\.com kuwait parade/i.test(x.query)));
assert(e.length<=12 && e.length>=6);
console.log('Node VM Part 1 and Part 2 contract checks passed.');
'''
    )
    node = shutil.which("node")
    if not node:
        return False, "Node.js is not installed or not on PATH."
    with tempfile.TemporaryDirectory(prefix="briefly-vm-") as temp_dir:
        path = Path(temp_dir) / "contract.cjs"
        path.write_text(harness, encoding="utf-8", newline="")
        proc = subprocess.run([node, str(path)], capture_output=True, text=True, timeout=30)
        output = (proc.stdout + proc.stderr).strip()
        return proc.returncode == 0, output or f"Node VM exited {proc.returncode}."


class _SmokeServer:
    """Local HTTP server serving index.html plus configurable relay/proxy endpoints."""

    def __init__(self, site_dir: Path, mode: str) -> None:
        self.site_dir = site_dir
        self.mode = mode  # 'connected', 'ordinary_404', 'http_401', 'http_429'
        self.requests_log: list[tuple[str, str, dict[str, Any]]] = []
        self.lock = threading.Lock()
        self.httpd: socketserver.TCPServer | None = None
        self.thread: threading.Thread | None = None
        self.port = 0

    def start(self) -> str:
        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, data: Any, headers: dict[str, str] | None = None) -> None:
                body = json.dumps(data).encode("utf-8")
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    for k, v in (headers or {}).items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def do_GET(self) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                qs = urllib.parse.parse_qs(parsed.query)
                with parent.lock:
                    parent.requests_log.append(("GET", path, {"query": parsed.query}))

                if path in ("/", "/index.html"):
                    raw = (parent.site_dir / "index.html").read_bytes()
                    try:
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(raw)))
                        self.end_headers()
                        self.wfile.write(raw)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    return

                if path.startswith("/thumb/ok") and path.endswith(".png"):
                    try:
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(TINY_PNG_BYTES)))
                        self.end_headers()
                        self.wfile.write(TINY_PNG_BYTES)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    return

                if path == "/thumb/hotlink-403.png":
                    self.send_response(403)
                    self.send_header("Content-Type", "text/plain")
                    self.end_headers()
                    self.wfile.write(b"Hotlink blocked")
                    return

                if path == "/thumb/stall.png":
                    # Stall longer than the 8s hotlink timer so recovery must trigger proxy fallback.
                    time.sleep(11.5)
                    try:
                        self.send_response(504)
                        self.end_headers()
                    except OSError:
                        pass
                    return

                if path == "/.netlify/functions/image-preview":
                    if parent.mode != "connected":
                        self.send_response(404)
                        self.end_headers()
                        return
                    target = (qs.get("url") or [""])[0]
                    if "stall.png" in target:
                        # Respond slowly (2.5s) to prove proxy has its own fresh 10s timer.
                        time.sleep(2.5)
                    self._send_json(200, {"status": 200, "contentType": "image/png", "base64": TINY_PNG_B64})
                    return

                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:
                    payload = {}
                path = urllib.parse.urlsplit(self.path).path
                with parent.lock:
                    parent.requests_log.append(("POST", path, payload))

                if parent.mode == "ordinary_404":
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain")
                    self.end_headers()
                    self.wfile.write(b"Not Found")
                    return

                if parent.mode == "http_401":
                    self._send_json(401, {"error": "Unauthorized"})
                    return

                if parent.mode == "http_429":
                    self._send_json(429, {"error": "Rate limited"}, {"Retry-After": "45"})
                    return

                base = f"http://127.0.0.1:{parent.port}"
                query = str(payload.get("query", "")).lower()
                kind = str(payload.get("kind", ""))

                if path == "/.netlify/functions/logo-search" and kind == "reference":
                    self._send_json(
                        200,
                        {
                            "kind": "reference",
                            "statuses": {"Bing Images": {"status": "ok", "found": 1}},
                            "results": [
                                {
                                    "url": "https://example.org/kuwait-national-day-celebration",
                                    "domain": "example.org",
                                    "title": "Kuwait national day celebration street lights",
                                    "preview": f"{base}/thumb/ok-ww.png",
                                    "original": f"{base}/thumb/ok-ww.png",
                                    "paid": False,
                                    "textOnly": False,
                                    "indexed": True,
                                    "engines": ["Bing Images"],
                                }
                            ]
                            if "kuwait" in query
                            else [],
                        },
                    )
                    return

                if path == "/api/web-search" and kind == "social":
                    # Simulate a partial failure on Instagram fireworks query to test Finding 6!
                    if "site:instagram.com" in query and "fireworks" in query:
                        self._send_json(500, {"error": "Transient upstream error"})
                        return

                    results: list[dict[str, Any]] = []
                    if "site:instagram.com" in query and "kuwait" in query:
                        results = [
                            {
                                "url": "https://www.instagram.com/p/KuwaitParade01/?igsh=test",
                                "title": "Kuwait National Day military parade flags along Gulf Road #kuwait",
                                "snippet": "Kuwait celebration",
                                "preview": f"{base}/thumb/hotlink-403.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.instagram.com/kuwait_lens/reel/KuwaitFire02/",
                                "title": "Kuwait fireworks night celebration over Kuwait Towers",
                                "snippet": "Fireworks show",
                                "preview": f"{base}/thumb/stall.png",
                                "engine": "Bing images",
                            },
                            # Bait rows that MUST be rejected by Findings 2 & 3:
                            {
                                "url": "https://www.instagram.com/explore/p/BadExplore01/",
                                "title": "Kuwait national day parade explore",
                                "preview": f"{base}/thumb/ok-bait1.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.instagram.com/p/NoTitle01/",
                                "title": "",
                                "pageTitle": "",
                                "snippet": "Kuwait national day parade celebration",
                                "preview": f"{base}/thumb/ok-bait2.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.instagram.com/p/SponsoredAd01/",
                                "title": "Kuwait national day parade celebration",
                                "paid": True,
                                "snippet": "Sponsored post",
                                "preview": f"{base}/thumb/ok-bait3.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.instagram.com/p/HashtagOnly01/",
                                "title": "Evening lights #kuwait #parade #nationalday",
                                "snippet": "Evening lights",
                                "preview": f"{base}/thumb/ok-bait4.png",
                                "engine": "Bing images",
                            },
                        ]
                    elif "site:tiktok.com" in query and "kuwait" in query:
                        results = [
                            {
                                "url": "https://www.tiktok.com/@kuwait_views/video/7345678901234567890?lang=en",
                                "title": "Kuwait National Day parade fireworks and traditional dance",
                                "snippet": "Kuwait parade",
                                "preview": f"{base}/thumb/ok-tt-kuwait.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.tiktok.com/tag/kuwait",
                                "title": "Kuwait national day parade hashtag page",
                                "preview": f"{base}/thumb/ok-bait5.png",
                                "engine": "Bing images",
                            },
                        ]
                    elif "coffee" in query and "site:instagram.com" in query:
                        results = [
                            {
                                "url": "https://www.instagram.com/roast_studio/p/CoffeePack01/",
                                "title": "Minimal matte coffee packaging bag typography",
                                "preview": f"{base}/thumb/ok-ig-coffee.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.instagram.com/p/CoffeeHashtagBait/",
                                "title": "Morning sunlight desk setup #coffee #packaging",
                                "preview": f"{base}/thumb/ok-bait6.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.instagram.com/p/CoffeeSnippetOnly/",
                                "title": "",
                                "snippet": "Specialty coffee packaging bag design",
                                "preview": f"{base}/thumb/ok-bait7.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.instagram.com/p/CoffeeAd01/",
                                "title": "Coffee packaging bag design #ad",
                                "preview": f"{base}/thumb/ok-bait8.png",
                                "engine": "Bing images",
                            },
                        ]
                    elif "coffee" in query and "site:tiktok.com" in query:
                        results = [
                            {
                                "url": "https://www.tiktok.com/@bean_brand/video/7399999999999999999",
                                "title": "Specialty coffee packaging box unboxing and foil label",
                                "preview": f"{base}/thumb/ok-tt-coffee.png",
                                "engine": "Bing images",
                            },
                        ]
                    elif "wolf" in query:
                        results = [
                            {
                                "url": "https://www.instagram.com/p/UnrelatedSunset01/",
                                "title": "Ocean sunset waves #wolf #wildlife",
                                "preview": f"{base}/thumb/ok-bait9.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.tiktok.com/@random/video/7311111111111111111",
                                "title": "City skyline night drive #wolf",
                                "preview": f"{base}/thumb/ok-bait10.png",
                                "engine": "Bing images",
                            },
                            {
                                "url": "https://www.instagram.com/p/WolfAd01/",
                                "title": "Arctic wolf photography",
                                "paid": True,
                                "preview": f"{base}/thumb/ok-bait11.png",
                                "engine": "Bing images",
                            },
                        ]
                    self._send_json(200, {"results": results, "engineStatus": {"Bing images": {"status": "ok", "count": len(results)}}})
                    return

                self.send_response(404)
                self.end_headers()

        class ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.httpd = ReusableTCPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None

    def count_posts(self, path: str) -> int:
        with self.lock:
            return sum(1 for m, p, _ in self.requests_log if m == "POST" and p == path)


def _run_browser_smoke(output_path: Path, screenshots_dir: Path) -> list[dict[str, Any]]:
    """Run real Playwright acceptance checks covering Part 1, Part 2, and all 6 audit fixes."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        return [_check("browser_smoke_playwright", False, f"Playwright unavailable: {exc}")]

    screenshots_dir.mkdir(parents=True, exist_ok=True)
    checks: list[dict[str, Any]] = []
    site_dir = output_path.parent

    def run_search(page: Any, phrase: str, wait_ms: int = 8000) -> None:
        page.fill("#keywords", phrase)
        page.click("#search-button")
        page.wait_for_selector(".visual-card, .angle-list button, .status", timeout=15000)
        # Wait until live Wikimedia Commons and social requests settle (bounded).
        deadline = time.time() + (wait_ms / 1000.0)
        while time.time() < deadline:
            loading = page.locator("progress.image-progress").count()
            if loading == 0:
                break
            page.wait_for_timeout(300)
        page.wait_for_timeout(500)

    def _launch_chromium(pw_obj: Any) -> Any:
        try:
            return pw_obj.chromium.launch(headless=True)
        except Exception:
            roots = []
            env_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
            if env_path:
                roots.append(Path(env_path))
            roots.append(Path.home() / ".cache" / "ms-playwright")
            for root in roots:
                if not root.is_dir():
                    continue
                for pattern in ("chromium-*/chrome-linux*/chrome", "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"):
                    for candidate in sorted(root.glob(pattern), reverse=True):
                        if candidate.is_file() and os.access(candidate, os.X_OK):
                            return pw_obj.chromium.launch(headless=True, executable_path=str(candidate))
            raise

    with sync_playwright() as pw:
        browser = _launch_chromium(pw)

        # --- Suite 1: Connected relay + live Wikimedia Commons ---
        srv = _SmokeServer(site_dir, mode="connected")
        base_url = srv.start()
        try:
            ctx = browser.new_context(viewport={"width": 1366, "height": 900})
            page = ctx.new_page()
            page_errors: list[str] = []
            initial_404s: list[str] = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on("response", lambda res: initial_404s.append(res.url) if res.status == 404 and "127.0.0.1" in res.url else None)

            page.goto(base_url + "/index.html", wait_until="networkidle", timeout=30000)
            # Initial load checks: 0 broken imgs, 0 local 404s, 0 page errors
            broken_initial = page.evaluate(
                "() => [...document.querySelectorAll('img')].filter(i => !i.getAttribute('src') || !i.complete || i.naturalWidth === 0).length"
            )
            checks.append(
                _check(
                    "initial_load_clean",
                    broken_initial == 0 and len(initial_404s) == 0 and len(page_errors) == 0,
                    f"broken_imgs={broken_initial}, local_404s={len(initial_404s)}, page_errors={len(page_errors)}",
                )
            )

            # 1) Kuwait independence day festivities (Part 1 live Commons + Part 2 Instagram/TikTok + Findings 2,3,5,6)
            run_search(page, "Kuwait independence day festivities", wait_ms=16000)
            page.screenshot(path=str(screenshots_dir / "accept_kuwait_festivities.png"), full_page=False)

            all_view = page.evaluate(
                r"""() => {
                const rowChips = [...document.querySelectorAll('#visuals-0 > .angle-list button[data-source-name]')].map(b => ({
                    name: b.dataset.sourceName,
                    text: b.textContent.trim(),
                    title: b.title || '',
                    disabled: b.disabled,
                    pressed: b.getAttribute('aria-pressed'),
                }));
                const retryBtns = [...document.querySelectorAll('#visuals-0 button[data-retry-source]')].map(b => b.dataset.retrySource);
                const cards = [...document.querySelectorAll('#visuals-0 .visual-card')].map(c => ({
                    title: c.querySelector('.visual-title')?.textContent?.trim() || '',
                    sourceText: c.querySelector('a.visual-source')?.textContent?.trim() || '',
                    href: c.querySelector('a.visual-source')?.href || '',
                }));
                return { rowChips, retryBtns, cards };
            }"""
            )
            row_names = [c["name"] for c in all_view["rowChips"]]
            ig_idx = row_names.index("Instagram") if "Instagram" in row_names else -1
            tt_idx = row_names.index("TikTok") if "TikTok" in row_names else -1
            ww_idx = row_names.index("Whole web images") if "Whole web images" in row_names else -1
            adjacent_ok = (
                ig_idx >= 0
                and tt_idx == ig_idx + 1
                and (ww_idx == -1 or ig_idx == ww_idx + 1)
            )
            tooltips_ok = all(
                c["title"] == TOOLTIP_TEXT for c in all_view["rowChips"] if c["name"] in ("Instagram", "TikTok")
            )
            commons_kuwait = [
                c for c in all_view["cards"]
                if "wikimedia" in c["sourceText"].lower()
                and re.search(r"kuwait", c["title"], re.I)
                and re.search(r"parade|fireworks|flag|dance|celebration|national day|liberation", c["title"], re.I)
            ]

            # Verify Finding 6: partial failure on Instagram still allows selecting Instagram chip to filter!
            ig_has_separate_retry = "Instagram" in all_view["retryBtns"]
            page.click('#visuals-0 > .angle-list button[data-source-name="Instagram"]')
            page.wait_for_timeout(400)
            ig_filtered_pressed = page.get_attribute('#visuals-0 > .angle-list button[data-source-name="Instagram"]', "aria-pressed")
            filtered_sources = page.evaluate(
                "() => [...document.querySelectorAll('#visuals-0 .visual-card a.visual-source')].map(a => a.textContent.trim())"
            )
            filter_worked = ig_filtered_pressed == "true" and len(filtered_sources) == 2 and all(s.startswith("Instagram") for s in filtered_sources)

            # Clear chip filter and switch to Social tab so both Instagram & TikTok cards are mounted and visible
            page.click('#visuals-0 > .angle-list button[data-source-name="Instagram"]')
            page.wait_for_timeout(200)
            social_tab_btn = page.locator("#filters button", has_text="Social")
            if social_tab_btn.count() > 0:
                social_tab_btn.first.click()
                page.wait_for_timeout(400)

            # Scroll social cards into view and wait for 8s stalled hotlink -> 2.5s proxy recovery (Finding 5)
            page.evaluate("() => document.querySelectorAll('#visuals-0 .visual-card').forEach(el => el.scrollIntoView())")
            page.wait_for_timeout(12500)
            page.screenshot(path=str(screenshots_dir / "accept_kuwait_social.png"), full_page=False)

            social_cards = page.evaluate(
                r"""() => [...document.querySelectorAll('#visuals-0 .visual-card')].map(c => {
                    const img = c.querySelector('.visual-frame img');
                    const srcLink = c.querySelector('a.visual-source');
                    return {
                        title: c.querySelector('.visual-title')?.textContent?.trim() || '',
                        sourceText: srcLink?.textContent?.trim() || '',
                        href: srcLink?.href || '',
                        notes: [...c.querySelectorAll('.table-note')].map(n => n.textContent.trim()),
                        hasSaveOrExport: [...c.querySelectorAll('button')].some(b => /Save JPG|Export/i.test(b.textContent)),
                        imgRendered: Boolean(img && img.complete && img.naturalWidth > 0),
                        imgSrc: img?.getAttribute('src') || '',
                    };
                })"""
            )
            ig_cards = [c for c in social_cards if c["sourceText"].startswith("Instagram")]
            tt_cards = [c for c in social_cards if c["sourceText"].startswith("TikTok")]

            # Verify Findings 2 & 3 on rendered cards
            no_bad_ig = bool(ig_cards) and all(
                "@instagram" not in c["sourceText"]
                and "/explore/p/" not in c["href"]
                and "NoTitle" not in c["href"]
                and "SponsoredAd" not in c["href"]
                and "HashtagOnly" not in c["href"]
                and not c["hasSaveOrExport"]
                and RIGHTS_TEXT in c["notes"]
                for c in ig_cards
            )
            ig_real_posts = [c for c in ig_cards if re.search(r"instagram\.com/(?:[^/]+/)?(?:p|reel|tv)/", c["href"]) and "kuwait" in c["title"].lower()]
            tt_real_posts = [c for c in tt_cards if re.search(r"tiktok\.com/@[^/]+/video/\d+", c["href"]) and "kuwait" in c["title"].lower() and RIGHTS_TEXT in c["notes"] and not c["hasSaveOrExport"]]
            # Both hotlink-403 and stalled-8s Instagram thumbnails must have recovered via image-preview proxy!
            ig_rendered = [c for c in ig_real_posts if c["imgRendered"] and c["imgSrc"].startswith("data:image/png;base64,")]
            tt_rendered = [c for c in tt_real_posts if c["imgRendered"]]

            # Verify new-tab click on social card (does NOT open image-dialog)
            opened_urls = page.evaluate(
                """() => {
                const opened = [];
                const orig = window.open;
                window.open = (u, t, f) => { opened.push({u, t, f}); return null; };
                document.querySelector('#visuals-0 .visual-card .visual-frame')?.click();
                window.open = orig;
                return { opened, dialogOpen: document.getElementById('image-dialog').open };
            }"""
            )
            new_tab_ok = (
                len(opened_urls["opened"]) == 1
                and ("instagram.com" in opened_urls["opened"][0]["u"] or "tiktok.com" in opened_urls["opened"][0]["u"])
                and opened_urls["opened"][0]["t"] == "_blank"
                and "noopener" in opened_urls["opened"][0]["f"]
                and not opened_urls["dialogOpen"]
            )
            # Switch back to All tab for subsequent searches
            all_tab_btn = page.locator("#filters button").first
            all_tab_btn.click()
            page.wait_for_timeout(200)

            checks.append(
                _check(
                    "kuwait_festivities_commons_titles",
                    len(commons_kuwait) >= 1,
                    f"Found {len(commons_kuwait)} live Wikimedia Commons parade/fireworks/flag/dance titles for Kuwait festivities (sample: {[c['title'][:60] for c in commons_kuwait[:3]]}).",
                )
            )
            checks.append(
                _check(
                    "kuwait_event_instagram_tiktok_live_results",
                    bool(
                        adjacent_ok
                        and tooltips_ok
                        and len(ig_real_posts) >= 2
                        and len(tt_real_posts) >= 1
                        and len(ig_rendered) >= 2
                        and len(tt_rendered) >= 1
                        and no_bad_ig
                        and new_tab_ok
                    ),
                    f"adjacent_chips={adjacent_ok} (row={row_names[:6]}), tooltips={tooltips_ok}, ig_posts={len(ig_real_posts)}, ig_proxy_rendered={len(ig_rendered)}, tt_posts={len(tt_real_posts)}, tt_rendered={len(tt_rendered)}, strict_filters={no_bad_ig}, new_tab={new_tab_ok}.",
                )
            )
            checks.append(
                _check(
                    "partial_failure_filter_and_retry_separated",
                    bool(ig_has_separate_retry and filter_worked),
                    f"separate_retry_btn={ig_has_separate_retry}, chip_filter_worked={filter_worked} (aria-pressed={ig_filtered_pressed}, filtered_count={len(filtered_sources)}).",
                )
            )

            # 2) Kuwait national day parade (Part 1 — was 0)
            run_search(page, "Kuwait national day parade", wait_ms=10000)
            parade_count = page.evaluate("() => document.querySelectorAll('#visuals-0 .visual-card').length")
            page.screenshot(path=str(screenshots_dir / "accept_kuwait_parade.png"), full_page=False)
            checks.append(
                _check(
                    "kuwait_national_day_parade_results",
                    parade_count >= 1,
                    f"'Kuwait national day parade' returned {parade_count} rendered cards (was 0 before Part 1 fix).",
                )
            )

            # 3) Saudi national day (Part 1 regression check)
            run_search(page, "Saudi national day", wait_ms=10000)
            saudi_count = page.evaluate("() => document.querySelectorAll('#visuals-0 .visual-card').length")
            checks.append(
                _check(
                    "saudi_national_day_results",
                    saudi_count >= 1,
                    f"'Saudi national day' returned {saudi_count} rendered cards.",
                )
            )

            # 4) coffee packaging (Part 2 title-only relevance + ad/snippet/hashtag rejection)
            run_search(page, "coffee packaging", wait_ms=9000)
            if social_tab_btn.count() > 0:
                social_tab_btn.first.click()
                page.wait_for_timeout(400)
            coffee_social = page.evaluate(
                """() => [...document.querySelectorAll('#visuals-0 .visual-card')]
                .map(c => ({ title: c.querySelector('.visual-title')?.textContent?.trim() || '', source: c.querySelector('a.visual-source')?.textContent?.trim() || '', href: c.querySelector('a.visual-source')?.href || '' }))
                .filter(c => c.source.startsWith('Instagram') || c.source.startsWith('TikTok'))"""
            )
            coffee_ok = (
                len(coffee_social) == 2
                and all("coffee" in c["title"].lower() and "packaging" in c["title"].lower() for c in coffee_social)
                and all("HashtagBait" not in c["href"] and "SnippetOnly" not in c["href"] and "CoffeeAd" not in c["href"] for c in coffee_social)
            )
            page.screenshot(path=str(screenshots_dir / "accept_coffee_packaging.png"), full_page=False)
            all_tab_btn.click()
            page.wait_for_timeout(200)
            checks.append(
                _check(
                    "coffee_packaging_title_relevance",
                    coffee_ok,
                    f"coffee packaging social cards={coffee_social}.",
                )
            )

            # 5) Wolf (Part 1 regression + Part 2 zero unrelated social cards)
            run_search(page, "Wolf", wait_ms=10000)
            wolf_info = page.evaluate(
                """() => {
                const cards = [...document.querySelectorAll('#visuals-0 .visual-card')].map(c => ({
                    title: c.querySelector('.visual-title')?.textContent?.trim() || '',
                    source: c.querySelector('a.visual-source')?.textContent?.trim() || ''
                }));
                return {
                    total: cards.length,
                    social: cards.filter(c => c.source.startsWith('Instagram') || c.source.startsWith('TikTok'))
                };
            }"""
            )
            checks.append(
                _check(
                    "wolf_no_unrelated_social_cards",
                    wolf_info["total"] >= 1 and len(wolf_info["social"]) == 0,
                    f"Wolf total cards={wolf_info['total']}, unrelated social cards={len(wolf_info['social'])}.",
                )
            )
            ctx.close()
        finally:
            srv.stop()

        # --- Suite 2: Ordinary HTTP host without relay (Finding 1) ---
        srv404 = _SmokeServer(site_dir, mode="ordinary_404")
        url404 = srv404.start()
        try:
            ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            page = ctx.new_page()
            err404: list[str] = []
            page.on("pageerror", lambda err: err404.append(str(err)))
            page.goto(url404 + "/index.html", wait_until="networkidle", timeout=30000)
            run_search(page, "Kuwait national day parade", wait_ms=8000)
            web_posts_after_1 = srv404.count_posts("/api/web-search")
            # Second search must NOT hit /api/web-search again after confirmed unavailability!
            run_search(page, "Wolf", wait_ms=6000)
            web_posts_after_2 = srv404.count_posts("/api/web-search")
            # Switch to Social tab and confirm chips + empty tab notice both say not connected.
            social_tab = page.locator("#filters button", has_text="Social")
            if social_tab.count() > 0:
                social_tab.first.click()
                page.wait_for_timeout(300)
            disc_http = page.evaluate(
                """() => {
                const chips = [...document.querySelectorAll('.angle-list button[data-source-name]')].filter(b => ['Instagram','TikTok'].includes(b.dataset.sourceName)).map(b => ({name: b.dataset.sourceName, text: b.textContent.trim(), disabled: b.disabled}));
                const notes = [...document.querySelectorAll('.table-note')].map(n => n.textContent.trim());
                return { chips, notes };
            }"""
            )
            page.screenshot(path=str(screenshots_dir / "accept_disconnected_http.png"), full_page=False)
            chips_not_conn = len(disc_http["chips"]) == 2 and all("not connected" in c["text"].lower() and c["disabled"] for c in disc_http["chips"])
            tab_not_conn = any("instagram and tiktok" in n.lower() and "not connected" in n.lower() for n in disc_http["notes"])
            stopped_gating = web_posts_after_1 == 1 and web_posts_after_2 == 1
            checks.append(
                _check(
                    "ordinary_host_relay_gating_and_consistency",
                    bool(stopped_gating and chips_not_conn and tab_not_conn and len(err404) == 0),
                    f"web_search_posts_after_1={web_posts_after_1}, after_2={web_posts_after_2}, chips_not_connected={chips_not_conn}, tab_not_connected={tab_not_conn}, page_errors={len(err404)}.",
                )
            )
            ctx.close()
        finally:
            srv404.stop()

        # --- Suite 3: 401 and 429 must NEVER fall back to logo-search (Finding 1) ---
        no_fb_results = {}
        for status_mode in ("http_401", "http_429"):
            srv_err = _SmokeServer(site_dir, mode=status_mode)
            url_err = srv_err.start()
            try:
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                page = ctx.new_page()
                page.goto(url_err + "/index.html", wait_until="networkidle", timeout=30000)
                run_search(page, "coffee packaging", wait_ms=6000)
                social_logo_posts = sum(
                    1
                    for m, p, body in srv_err.requests_log
                    if m == "POST" and p == "/.netlify/functions/logo-search" and body.get("kind") == "social"
                )
                no_fb_results[status_mode] = {
                    "web_posts": srv_err.count_posts("/api/web-search"),
                    "social_logo_fallback_posts": social_logo_posts,
                }
                ctx.close()
            finally:
                srv_err.stop()
        checks.append(
            _check(
                "relay_401_429_no_logo_fallback",
                all(v["social_logo_fallback_posts"] == 0 and v["web_posts"] >= 1 for v in no_fb_results.values()),
                f"401/429 fallback counts: {no_fb_results}.",
            )
        )

        # --- Suite 4: file:// offline/disconnected mode ---
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        file_errors: list[str] = []
        page.on("pageerror", lambda err: file_errors.append(str(err)))
        page.goto(output_path.resolve().as_uri(), wait_until="load", timeout=30000)
        page.wait_for_timeout(500)
        run_search(page, "Wolf", wait_ms=6000)
        file_state = page.evaluate(
            """() => {
            const chips = [...document.querySelectorAll('.angle-list button[data-source-name]')].filter(b => ['Instagram','TikTok'].includes(b.dataset.sourceName)).map(b => ({name: b.dataset.sourceName, text: b.textContent.trim(), disabled: b.disabled}));
            const cards = document.querySelectorAll('.visual-card').length;
            return { chips, cards };
        }"""
        )
        page.screenshot(path=str(screenshots_dir / "accept_disconnected_file.png"), full_page=False)
        file_ok = (
            len(file_errors) == 0
            and file_state["cards"] >= 1
            and len(file_state["chips"]) == 2
            and all("not connected" in c["text"].lower() and c["disabled"] for c in file_state["chips"])
        )
        checks.append(
            _check(
                "offline_relay_graceful_state",
                file_ok,
                f"file:// cards={file_state['cards']}, social_chips={file_state['chips']}, page_errors={len(file_errors)}.",
            )
        )
        ctx.close()
        browser.close()

    return checks


def verify_html(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    part1_only_bytes: int | str | os.PathLike[str] | None = None,
    browser_smoke: bool = False,
    screenshots_dir: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Verify a built Briefly page and return a structured pass/fail report.

    ``passed`` is True ONLY when every single check has status ``pass`` (zero
    failures and zero skips).
    """
    source_path, built_path = Path(input_path), Path(output_path)
    checks: list[dict[str, Any]] = []
    try:
        with source_path.open("r", encoding="utf-8", newline="") as handle:
            source = handle.read()
        with built_path.open("r", encoding="utf-8", newline="") as handle:
            built = handle.read()
        source_bytes, built_bytes = source_path.stat().st_size, built_path.stat().st_size
    except (OSError, UnicodeError) as exc:
        return {"passed": False, "checks": [_check("input_output_readable", False, str(exc))], "bytes": {}}

    growth = built_bytes - source_bytes
    checks.append(
        _check(
            "total_size_under_60_kb",
            growth < MAX_TOTAL_GROWTH_BYTES,
            f"Output is {growth:+,} bytes relative to input; limit is strictly less than {MAX_TOTAL_GROWTH_BYTES:,} bytes.",
            input_bytes=source_bytes,
            output_bytes=built_bytes,
            growth_bytes=growth,
        )
    )

    p1_size: int | None = None
    if isinstance(part1_only_bytes, int):
        p1_size = part1_only_bytes
    elif part1_only_bytes is not None:
        try:
            p1_path = Path(part1_only_bytes)
            p1_size = p1_path.stat().st_size - source_bytes
        except OSError as exc:
            checks.append(_check("part1_size_under_6_kb", False, f"Cannot inspect P1 intermediate: {exc}"))
    if p1_size is None and not any(c["name"] == "part1_size_under_6_kb" for c in checks):
        checks.append(_check("part1_size_under_6_kb", None, "No P1-only intermediate size was supplied."))
    elif p1_size is not None:
        checks.append(
            _check(
                "part1_size_under_6_kb",
                p1_size < MAX_PART1_BYTES,
                f"P1 adds {p1_size:,} bytes; limit is strictly less than {MAX_PART1_BYTES:,} bytes.",
                added_bytes=p1_size,
            )
        )

    source_blocks, built_blocks = _embedded_blocks(source), _embedded_blocks(built)
    block_details = {}
    same_blocks = True
    for kind in source_blocks:
        original = source_blocks[kind]
        current = built_blocks[kind]
        match = len(current) >= len(original) and current[: len(original)] == original
        block_details[kind] = {"source_count": len(original), "output_count": len(current), "originals_identical": match}
        same_blocks = same_blocks and match
    checks.append(
        _check(
            "embedded_base64_and_json_identity",
            same_blocks,
            "Original embedded data URI and JSON script blocks are byte-identical."
            if same_blocks
            else "One or more original embedded blocks changed or disappeared.",
            blocks=block_details,
        )
    )

    script = _extract_main_script(built)
    if script is None:
        checks.append(_check("inline_script_node_check", False, "No inline application script was found."))
        checks.append(_check("node_vm_contract", False, "No inline application script was found."))
        script = ""
    else:
        node_ok, node_detail = _node(script)
        checks.append(_check("inline_script_node_check", node_ok, node_detail))
        vm_ok, vm_detail = _run_vm_contract(script)
        checks.append(_check("node_vm_contract", vm_ok, vm_detail))

    required_literals = {
        "parade_fix_country_alias": "parade|parades|procession|processions|fireworks",
        "social_source_instagram": "Instagram",
        "social_source_tiktok": "TikTok",
        "rights_footer_exact": RIGHTS_TEXT,
        "rights_tooltip_exact": TOOLTIP_TEXT,
        "offline_not_connected_state": "not connected",
    }
    lower_script = script.lower()
    for name, literal in required_literals.items():
        if name == "parade_fix_country_alias":
            ok = bool(re.search(r"\bparade\b", script, re.I) and re.search(r"\bfireworks\b", script, re.I))
        else:
            ok = literal.lower() in lower_script
        checks.append(_check(name, ok, f"Required contract text/pattern {'found' if ok else 'missing'} in application script."))

    p1_query_checks = [
        ("part1_event_parade_query", r"const\s+q2\s*=\s*event\?\(\[event\.country,explicit\?medium:'parade'\]", "Part 1 event query 2 uses the country parade query"),
        ("part1_event_fireworks_query", r"const\s+q3\s*=\s*event\?\(event\.query\+' '\+\(explicit\?medium\+' design':'fireworks'\)", "Part 1 event query 3 uses the country fireworks query"),
        ("part1_commons_event_ladder", r"Event celebration.{0,400}Event parade.{0,500}Event fireworks", "Wikimedia Commons event query ladder includes celebration, parade, and fireworks"),
    ]
    for name, pattern, description in p1_query_checks:
        ok = bool(re.search(pattern, script, re.I | re.S))
        checks.append(_check(name, ok, f"{description} {'found' if ok else 'not found'} in app script."))

    version_ok = bool(
        re.search(r"<title>[^<]*2\.9\.3", built, re.I)
        and re.search(r"APP_VERSION\s*=\s*['\"]2\.9\.3['\"]", script)
    )
    checks.append(_check("version_2_9_3", version_ok, "Version 2.9.3 appears in the document title and APP_VERSION."))

    static_rules = [
        ("social_query_site_restrictions", r"site:\s*(?:\(\?:)?(?:instagram|tiktok)\.com", "Site-restricted Instagram/TikTok query construction"),
        ("social_reference_rights_flags", r"socialReference|referenceOnly|previewOnly", "Reference-only card markers"),
        ("social_title_only_relevance", r"isBriefRelevant\s*\(\s*\{\s*title:\s*stripHashtags", "Social title-only relevance check with hashtags stripped"),
        ("social_preview_fallback", r"preview-fetch|image-preview", "Existing thumbnail preview fallback path"),
    ]
    for name, pattern, description in static_rules:
        ok = bool(re.search(pattern, script, re.I))
        checks.append(_check(name, ok, f"{description} {'found' if ok else 'not found'} in app script."))

    exclusion_functions = ["downloadFreeImages", "makeMoodItems"]
    exclusion_bodies = [_function_source(script, name) for name in exclusion_functions]
    exclusion_ok = all(bool(body) and bool(re.search(r"socialReference|referenceOnly", body, re.I)) for body in exclusion_bodies)
    checks.append(
        _check(
            "social_no_download_export_or_catalog",
            exclusion_ok,
            "Social reference exclusion is present in download/export/mood functions."
            if exclusion_ok
            else "Could not confirm social reference exclusion in download/export/mood functions.",
        )
    )

    if browser_smoke:
        shot_dir = Path(screenshots_dir) if screenshots_dir is not None else (built_path.parent / "patches" / "evidence")
        checks.extend(_run_browser_smoke(built_path, shot_dir))
    else:
        for name, detail in [
            ("kuwait_festivities_commons_titles", "Run with --browser-smoke to execute live Commons & browser verification."),
            ("kuwait_event_instagram_tiktok_live_results", "Run with --browser-smoke to execute live source & thumbnail verification."),
            ("kuwait_national_day_parade_results", "Run with --browser-smoke to execute live Kuwait parade verification."),
            ("saudi_national_day_results", "Run with --browser-smoke to execute Saudi national day verification."),
            ("coffee_packaging_title_relevance", "Run with --browser-smoke to execute coffee packaging relevance verification."),
            ("wolf_no_unrelated_social_cards", "Run with --browser-smoke to execute Wolf relevance verification."),
            ("ordinary_host_relay_gating_and_consistency", "Run with --browser-smoke to execute ordinary host relay gating verification."),
            ("relay_401_429_no_logo_fallback", "Run with --browser-smoke to execute 401/429 no-fallback verification."),
            ("offline_relay_graceful_state", "Run with --browser-smoke to execute file:// offline verification."),
        ]:
            checks.append(_check(name, None, detail))

    # Strict pass criterion: zero failures AND zero skips!
    return {
        "passed": all(c["status"] == "pass" for c in checks),
        "checks": checks,
        "bytes": {
            "input": source_bytes,
            "output": built_bytes,
            "growth": growth,
            "part1_only": p1_size,
            "limits": {"part1_exclusive": MAX_PART1_BYTES, "total_growth_exclusive": MAX_TOTAL_GROWTH_BYTES},
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Original app HTML")
    parser.add_argument("output", help="Built index.html")
    parser.add_argument("--part1-only", help="P1-only intermediate HTML or integer byte count")
    parser.add_argument("--browser-smoke", action="store_true", help="Run real Playwright browser & live acceptance checks")
    parser.add_argument("--screenshots-dir", help="Directory for accept_*.png screenshots during --browser-smoke")
    args = parser.parse_args(argv)
    p1: int | str | None = args.part1_only
    if isinstance(p1, str) and p1.isdecimal():
        p1 = int(p1)
    report = verify_html(
        args.input,
        args.output,
        p1,
        browser_smoke=args.browser_smoke,
        screenshots_dir=args.screenshots_dir,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Part 1 parade/celebration search fixes and 2.9.3 version bump for Briefly."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

APP_VERSION = '2.9.3'

PART1_REPLACEMENTS: list[tuple[str, str, str]] = [
    (
        'P1',
        r'\b(?:design|poster|logo|packaging|template|mockup|typography|font|illustration|artwork|photography|reference|banner|flyer|social media|graphics|card|celebration|celebrations|festival|festivities|of|in|for|the|happy|greeting|greetings|202[0-9])\b',
        r'\b(?:design|poster|logo|packaging|template|mockup|typography|font|illustration|artwork|photography|reference|banner|flyer|social media|graphics|card|celebration|celebrations|celebrate|celebrating|celebratory|festival|festivals|festivities|festive|parade|parades|procession|processions|fireworks|firework|flag|flags|event|events|party|parties|holiday|holidays|dance|dancing|dances|music|concert|concerts|show|shows|display|displays|marching|military|street|streets|traditional|cultural|culture|night|nights|lights|food|songs|song|children|kids|family|fun|joy|joyful|and|with|of|in|for|the|happy|greeting|greetings|202[0-9])\b',
    ),
    (
        'P2',
        "if(country==='world'||country==='international'||country==='global')country='';",
        "if(country==='world'||country==='international'||country==='global')country='';if(country&&!holidayCountries[country]){for(const [key,terms] of Object.entries(holidayCountries)){if(key===country||(terms||[]).includes(country)){country=key;break;}}}",
    ),
    (
        'P3',
        "if(event.aliases.some(term=>wordEvidence(title,term)))return true;return Boolean(event.country&&/national day|independence day|republic day|liberation day|flag day/.test(event.name)",
        "if(event.aliases.some(term=>wordEvidence(title,term)))return true;if(/\\b(parade|parades|procession|processions|fireworks|firework|national flag|flag of|flag day|national day|independence day|liberation day|republic day|celebration|celebrations|celebrating|celebrate|festival|festivals|festivities|carnival|folklore|dance|dancing|military parade)\\b/.test(title))return true;return Boolean(event.country&&/national day|independence day|republic day|liberation day|flag day/.test(event.name)",
    ),
    (
        'P4a',
        "const q2=event?([event.country,event.aliases[1]||event.name,explicit?medium:'festivities photography'].filter(Boolean).join(' ')):",
        "const q2=event?([event.country,explicit?medium:'parade'].filter(Boolean).join(' ')):",
    ),
    (
        'P4b',
        "const q3=event?(event.query+' '+(explicit?medium+' design':'flags fireworks poster design')):",
        "const q3=event?(event.query+' '+(explicit?medium+' design':'fireworks')):",
    ),
    (
        'P5',
        "spec.name==='Wikimedia Commons'&&brief.broad?[{query:brief.event?.query||brief.subjectCore,part:'Literal subject'},...extendedBriefQueries(brief,4)]",
        "spec.name==='Wikimedia Commons'&&brief.broad?[...(brief.event?[{query:((brief.event.country?brief.event.country+' ':'')+brief.event.name+' celebration').trim(),part:'Event celebration'},{query:((brief.event.country?brief.event.country+' ':'')+'parade').trim(),part:'Event parade'},{query:((brief.event.country?brief.event.country+' ':'')+brief.event.name+' fireworks').trim(),part:'Event fireworks'},{query:((brief.event.country?brief.event.country+' ':'')+'independence day').trim(),part:'Event independence day'},{query:((brief.event.country?brief.event.country+' ':'')+brief.event.name+' flags').trim(),part:'Event flags'},{query:((brief.event.country?brief.event.country+' ':'')+brief.event.name+' dance').trim(),part:'Event dance'}]:[{query:brief.subjectCore,part:'Literal subject'}]),...extendedBriefQueries(brief,4)]",
    ),
]

VERSION_REPLACEMENTS: list[tuple[str, str, str]] = [
    (
        'title',
        '<title>Briefly — Design research</title>',
        f'<title>Briefly {APP_VERSION} — Design research</title>',
    ),
    (
        'brand_sub',
        '<div class="brand-sub">Design research workspace</div>',
        f'<div class="brand-sub">Design research workspace · {APP_VERSION}</div>',
    ),
    (
        'settings_header',
        '<strong>Settings · Designers I trust</strong>',
        f'<strong>Settings · Designers I trust · Briefly {APP_VERSION}</strong>',
    ),
    (
        'app_version',
        "<script>\n  'use strict';",
        f"<script>\n  'use strict';\n  const APP_VERSION = '{APP_VERSION}';",
    ),
]


def _apply_replacements(
    html: str, replacements: list[tuple[str, str, str]]
) -> tuple[str, dict[str, int]]:
    """Apply exact single-occurrence string replacements with count==1 assertions."""
    counts: dict[str, int] = {}
    for key, old, new in replacements:
        count = html.count(old)
        assert count == 1, f'{key}: expected 1 occurrence, found {count}'
        html = html.replace(old, new, 1)
        counts[key] = count
    return html, counts


def apply_part1(html: str) -> tuple[str, dict[str, int]]:
    """Apply the 6 Part 1 parade/celebration search replacements (P1..P5)."""
    return _apply_replacements(html, PART1_REPLACEMENTS)


def apply_version(html: str) -> tuple[str, dict[str, int]]:
    """Bump version to 2.9.3 in title, brand-sub, Settings header, and APP_VERSION."""
    return _apply_replacements(html, VERSION_REPLACEMENTS)


def extract_main_script(html: str) -> str:
    """Extract the main inline <script> body for syntax checking."""
    marker = "<script>\n  'use strict';"
    start = html.find(marker)
    if start == -1:
        raise ValueError('Main inline <script> marker not found')
    body_start = start + len('<script>')
    body_end = html.find('</script>', body_start)
    if body_end == -1:
        raise ValueError('Closing </script> tag not found for main inline script')
    return html[body_start:body_end]


def main() -> int:
    """Run Part 1 + version patches against the input HTML and verify syntax + delta."""
    default_input = (
        Path(__file__).resolve().parents[3] / 'inputs' / 'app_shd6ruzly9.html'
    )
    input_path = Path(sys.argv[1]) if len(sys.argv) > 1 else default_input
    with open(input_path, 'r', encoding='utf-8', newline='') as fh:
        raw = fh.read()
    bytes_before = len(raw.encode('utf-8'))

    patched_p1, p1_counts = apply_part1(raw)
    bytes_p1 = len(patched_p1.encode('utf-8'))
    p1_delta = bytes_p1 - bytes_before
    assert p1_delta < 6144, f'Part 1 delta {p1_delta} >= 6144 bytes'

    patched, ver_counts = apply_version(patched_p1)
    bytes_after = len(patched.encode('utf-8'))

    script_body = extract_main_script(patched)
    with tempfile.NamedTemporaryFile(
        mode='w', suffix='.js', encoding='utf-8', newline='', delete=False
    ) as tmp:
        tmp.write(script_body)
        tmp_path = tmp.name
    try:
        res = subprocess.run(
            ['node', '--check', tmp_path],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            sys.stderr.write(res.stderr)
            return res.returncode
    finally:
        os.unlink(tmp_path)

    print(f'Input bytes:  {bytes_before}')
    print(f'Part 1 bytes: {bytes_p1} (delta: +{p1_delta} bytes)')
    print(f'Final bytes:  {bytes_after} (delta: +{bytes_after - bytes_before} bytes)')
    print(f'Part 1 counts:  {p1_counts}')
    print(f'Version counts: {ver_counts}')
    print('node --check: PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

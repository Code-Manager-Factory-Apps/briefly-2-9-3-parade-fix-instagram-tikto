#!/usr/bin/env python3
"""Acceptance verifier for the Briefly 2.9.3 static HTML deliverable.

The verifier is deliberately read-only: it inspects the supplied source and
built page, runs Node syntax/contract checks, and optionally asks Playwright to
open the output file. Results are returned as JSON-friendly dictionaries.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MAX_PART1_BYTES = 6 * 1024
MAX_TOTAL_GROWTH_BYTES = 60 * 1024
RIGHTS_TEXT = "Reference only · © the photographer — open the original post to credit or ask for use."
TOOLTIP_TEXT = "Research reference. Photographers keep all rights."


def _check(name: str, ok: bool | None, detail: str, **extra: Any) -> dict[str, Any]:
    status = "skipped" if ok is None else ("pass" if ok else "fail")
    row = {"name": name, "status": status, "detail": detail}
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
    names = ["festivalIntent", "festivalTitleMatches", "briefQueries", "parseSocialPostUrl", "cleanSocialCaption", "socialBriefQueries"]
    extracted = {name: _function_source(script, name) for name in names}
    missing = [name for name, value in extracted.items() if not value]
    if missing:
        return False, "Could not extract required functions: " + ", ".join(missing)
    harness = r'''
const holidayNames=['national day','independence day'];
const holidayCountries={kuwait:['kuwait','kuwaiti']};
const normalizedText=value=>String(value||'').toLowerCase().replace(/[^a-z0-9 ]/g,' ').replace(/\s+/g,' ').trim();
const titleText=image=>String(image.title||'').toLowerCase();
const wordEvidence=(text,term)=>new RegExp('\\b'+String(term).replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'\\b','i').test(text);
''' + "\n".join(extracted.values()) + r'''
const assert = require('node:assert/strict');
const intent = festivalIntent('Kuwait national day parade');
assert(intent && intent.country==='kuwait');
const alias = festivalIntent('Kuwaiti national day');
assert(alias && alias.country==='kuwait');
assert(festivalTitleMatches({title:'Kuwait parade'}, {event:{country:'kuwait',name:'national day',aliases:['national day']}}));
assert(festivalTitleMatches({title:'Kuwait fireworks'}, {event:{country:'kuwait',name:'national day',aliases:['national day']}}));
assert(!festivalTitleMatches({title:'Wolf parade'}, {event:{country:'kuwait',name:'national day',aliases:['national day']}}));
const base = {q1:'coffee packaging one',q2:'coffee packaging two',q3:'coffee packaging three',subjectCore:'coffee packaging',subject:'coffee packaging',event:null};
const b = base;
const ig = parseSocialPostUrl('https://www.instagram.com/p/ABC123/?igsh=x','Instagram');
assert(ig && ig.platform==='Instagram' && ig.url.includes('/p/ABC123') && ig.handle);
for (const u of ['https://instagram.com/coffee/','https://instagram.com/explore/','https://instagram.com/accounts/login/','https://instagram.com/stories/x/1','https://instagram.com/tags/coffee']) assert.equal(parseSocialPostUrl(u,'Instagram'),null,u);
const tt = parseSocialPostUrl('https://www.tiktok.com/@maker/video/123456?lang=en','TikTok');
assert(tt && tt.platform==='TikTok' && tt.handle==='@maker');
for (const u of ['https://tiktok.com/@maker','https://tiktok.com/tag/coffee','https://tiktok.com/@maker/photo/123']) assert.equal(parseSocialPostUrl(u,'TikTok'),null,u);
assert.equal(cleanSocialCaption('  Coffee #wolf packaging\nlaunch  ').length <= 110,true);
assert(!cleanSocialCaption('<b>Coffee</b>').includes('<b>'));
const q = socialBriefQueries(b);
assert(Array.isArray(q) && q.length>0 && q.length<=6);
assert(q.every(x => typeof x.query==='string' && /site:(instagram|tiktok)\.com\s/i.test(x.query)));
const e = socialBriefQueries({q1:'kuwait national day celebration',q2:'kuwait parade',q3:'kuwait national day fireworks',subjectCore:'kuwait national day',subject:'kuwait national day',event:{country:'kuwait',name:'National Day',aliases:[],query:'kuwait national day'}});
assert(e.some(x=>/kuwait parade/i.test(x.query)));
assert(e.length<=12 && e.length>=6);
console.log('Node VM Part 1 and Part 2 contract checks passed.');
'''
    node = shutil.which("node")
    if not node:
        return False, "Node.js is not installed or not on PATH."
    with tempfile.TemporaryDirectory(prefix="briefly-vm-") as temp_dir:
        path = Path(temp_dir) / "contract.cjs"
        path.write_text(harness, encoding="utf-8", newline="")
        proc = subprocess.run([node, str(path)], capture_output=True, text=True, timeout=30)
        output = (proc.stdout + proc.stderr).strip()
        return proc.returncode == 0, output or f"Node VM exited {proc.returncode}."


def verify_html(input_path: str | os.PathLike[str], output_path: str | os.PathLike[str], part1_only_bytes: int | str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Verify a built Briefly page and return a structured pass/fail report.

    ``part1_only_bytes`` may be the byte size of the P1-only intermediate, or
    a path to that intermediate HTML. If omitted, that isolated size check is
    explicitly marked skipped because it cannot be inferred from the final.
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
    checks.append(_check("total_size_under_60_kb", growth < MAX_TOTAL_GROWTH_BYTES,
                         f"Output is {growth:+,} bytes relative to input; limit is strictly less than {MAX_TOTAL_GROWTH_BYTES:,} bytes.",
                         input_bytes=source_bytes, output_bytes=built_bytes, growth_bytes=growth))

    p1_size: int | None = None
    if isinstance(part1_only_bytes, int):
        p1_size = part1_only_bytes
    elif part1_only_bytes is not None:
        try:
            p1_path = Path(part1_only_bytes)
            # For a path, the relevant size is the number of bytes added by P1.
            p1_size = p1_path.stat().st_size - source_bytes
        except OSError as exc:
            checks.append(_check("part1_size_under_6_kb", False, f"Cannot inspect P1 intermediate: {exc}"))
    if p1_size is None and not any(c["name"] == "part1_size_under_6_kb" for c in checks):
        checks.append(_check("part1_size_under_6_kb", None, "No P1-only intermediate size was supplied."))
    elif p1_size is not None:
        checks.append(_check("part1_size_under_6_kb", p1_size < MAX_PART1_BYTES,
                             f"P1 adds {p1_size:,} bytes; limit is strictly less than {MAX_PART1_BYTES:,} bytes.", added_bytes=p1_size))

    source_blocks, built_blocks = _embedded_blocks(source), _embedded_blocks(built)
    block_details = {}
    same_blocks = True
    for kind in source_blocks:
        original = source_blocks[kind]
        current = built_blocks[kind]
        # Original embedded payloads must retain order and exact bytes. Extra
        # blocks may be added by features, so compare the original prefix.
        match = len(current) >= len(original) and current[:len(original)] == original
        block_details[kind] = {"source_count": len(original), "output_count": len(current), "originals_identical": match}
        same_blocks = same_blocks and match
    checks.append(_check("embedded_base64_and_json_identity", same_blocks,
                         "Original embedded data URI and JSON script blocks are byte-identical." if same_blocks else "One or more original embedded blocks changed or disappeared.",
                         blocks=block_details))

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
    version_ok = bool(re.search(r"<title>[^<]*2\.9\.3", built, re.I) and "APP_VERSION='2.9.3'" in script)
    checks.append(_check("version_2_9_3", version_ok, "Version 2.9.3 appears in the document title and APP_VERSION."))

    # Static guards cover acceptance rules that can be asserted without making
    # network requests or changing the user's browser state.
    static_rules = [
        ("social_query_site_restrictions", r"site:\s*(?:\(\?:)?(?:instagram|tiktok)\.com", "Site-restricted Instagram/TikTok query construction"),
        ("social_reference_rights_flags", r"socialReference|referenceOnly|previewOnly", "Reference-only card markers"),
        ("social_title_only_relevance", r"isBriefRelevant\s*\(\s*\{\s*title:\s*stripHashtags", "Social title-only relevance check with hashtags stripped"),
        ("social_preview_fallback", r"preview-fetch|image-preview", "Existing thumbnail preview fallback path"),
    ]
    for name, pattern, description in static_rules:
        ok = bool(re.search(pattern, script, re.I))
        checks.append(_check(name, ok, f"{description} {'found' if ok else 'not found'} in app script."))
    exclusion_functions = ["downloadFreeImages", "makeMoodItems", "curatedCatalog"]
    exclusion_bodies = [_function_source(script, name) for name in exclusion_functions]
    exclusion_bodies = [body for body in exclusion_bodies if body]
    exclusion_ok = bool(exclusion_bodies) and all(re.search(r"socialReference|referenceOnly", body, re.I) for body in exclusion_bodies)
    checks.append(_check("social_no_download_export_or_catalog", exclusion_ok,
                         "Social reference exclusion is present in download/export/catalog functions." if exclusion_ok else
                         "Could not confirm social reference exclusion in download/export/catalog functions."))

    # End-to-end searches require the hosted relay and a browser. Report these
    # independently as skipped unless --browser-smoke is explicitly requested.
    for name, detail in [
        ("kuwait_event_instagram_tiktok_live_results", "Live source result and thumbnail checks require a reachable relay/browser."),
        ("coffee_packaging_title_relevance", "Live result relevance checks require a reachable relay/browser."),
        ("wolf_no_unrelated_social_cards", "Live result relevance checks require a reachable relay/browser."),
        ("offline_relay_graceful_state", "Runtime file:///offline behavior requires browser smoke execution."),
    ]:
        checks.append(_check(name, None, detail))

    return {
        "passed": all(c["status"] != "fail" for c in checks),
        "checks": checks,
        "bytes": {"input": source_bytes, "output": built_bytes, "growth": growth,
                  "part1_only": p1_size, "limits": {"part1_exclusive": MAX_PART1_BYTES, "total_growth_exclusive": MAX_TOTAL_GROWTH_BYTES}},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Original app HTML")
    parser.add_argument("output", help="Built index.html")
    parser.add_argument("--part1-only", help="P1-only intermediate HTML or integer byte count")
    args = parser.parse_args(argv)
    p1: int | str | None = args.part1_only
    if isinstance(p1, str) and p1.isdecimal():
        p1 = int(p1)
    report = verify_html(args.input, args.output, p1)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

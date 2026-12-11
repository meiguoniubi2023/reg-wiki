"""
Permanent QA Regression Suite (v0.3.0):
Covers path-normalization security, multi-regulation ingest & Excel banner headers,
slug collision protection, atomic corrupt-file rollback, BM25Plus cold-start,
auto-index freshness, Art.12a/PFAS bilingual drilldown, truncation transparency,
shared-source confidence downgrade, and dangling raw-source linting.
"""
from __future__ import annotations

import asyncio
import io
from pathlib import Path
from unittest.mock import patch

import openpyxl
import pymupdf
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Inches

from app.core.config import settings
from app.main import app
from app.repositories.vault_repo import dump_frontmatter, list_wiki_pages, parse_frontmatter, rebuild_index_md
from app.services.compiler_service import _build_smart_compile_excerpt
from app.services.drilldown_service import drilldown_raw_sources, extract_clause_numbers
from app.services.indexer_service import build_index, hybrid_search
from app.services.ingest_service import ingest_file_bytes
from app.services.init_service import init_vault
from app.services.linter_service import run_structural_lint
from app.services.query_service import _normalize_answer_wikilinks, clear_query_cache


def _make_banner_xlsx(extra_val: str = "包装") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "受限物质清单"
    ws.append(["2026年企业内部 REACH Annex XVII 受限物质核查台账", None, None, None])
    ws.merge_cells("A1:D1")
    ws.append(["物质编号", "物质名称", "限值要求", "适用产品"])
    ws.append(["REACH-001", "PFAS全氟化合物", "<= 50 ppm", extra_val])
    ws.append(["REACH-002", "DEHP", "< 0.1% wt", "塑胶部件"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_clause_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "章节解读"
    ws.append(["编号", "章节号", "领域", "内容"])
    ws.append(["BAT-012", "Art.12", "储能安全", "固定式储能系统须通过热失控测试"])
    ws.append(["BAT-012A", "Art.12a", "便携电池", "Art.12a 补充要求"])
    ws.append(["BAT-120", "Art.120", "过渡期", "Art.120 过渡条款"])
    for i in range(1, 36):
        ws.append([f"PERF-{i:03d}", "Art.99", "批量测试", f"第{i}条批量要求"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_docx(text: str) -> bytes:
    doc = DocxDocument()
    doc.add_heading("内部评估", level=1)
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_pptx() -> bytes:
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[5])
    tbl = s1.shapes.add_table(2, 2, Inches(1), Inches(1), Inches(6), Inches(2)).table
    tbl.cell(0, 0).text = "物质"
    tbl.cell(0, 1).text = "限值"
    tbl.cell(1, 0).text = "PFAS"
    tbl.cell(1, 1).text = "50 ppm"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_security_path_normalization_allowlists(tmp_path: Path):
    """BUG-01 / 02 / 03: Block internal '..' path normalization bypasses across all endpoints."""
    orig = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    client = TestClient(app)
    try:
        client.post("/api/init")
        res = client.post(
            "/api/ingest",
            files=[("files", ("sec_test.md", b"# Test\noriginal content", "text/markdown"))],
        ).json()["results"][0]
        raw_path = res["raw_path"]

        # 1) PUT /api/file cannot bypass raw/ read-only via wiki/../raw/
        r_put_raw = client.put("/api/file", json={"path": f"wiki/../{raw_path}", "content": "HACKED"})
        assert r_put_raw.status_code == 403
        assert "HACKED" not in (tmp_path / raw_path).read_text(encoding="utf-8")

        # 2) PUT /api/file cannot write to .index/ or wiki/index.md or wiki/log/
        assert client.put("/api/file", json={"path": ".index/evil.json", "content": "{}"}).status_code == 403
        assert client.put("/api/file", json={"path": "wiki/index.md", "content": "x"}).status_code == 403
        assert client.put("/api/file", json={"path": "wiki/log/20261128.md", "content": "x"}).status_code == 403
        # Allowed: SCHEMA.md and standard wiki page
        assert client.put("/api/file", json={"path": "wiki/concepts/允许编辑页.md", "content": "---\ntitle: 允许编辑页\n---\n正文"}).status_code == 200

        # 3) DELETE /api/wiki/page cannot bypass via wiki/entities/../../SCHEMA.md
        r_del_schema = client.delete("/api/wiki/page", params={"path": "wiki/entities/../../SCHEMA.md"})
        assert r_del_schema.status_code == 403
        assert (tmp_path / "SCHEMA.md").exists()

        # 4) GET /api/raw-download cannot bypass via raw/files/../../SCHEMA.md
        r_dl = client.get("/api/raw-download", params={"path": "raw/files/../../SCHEMA.md"})
        assert r_dl.status_code == 403

        # 5) GET /api/raw/detail cannot bypass via raw/../SCHEMA.md
        r_det = client.get("/api/raw/detail", params={"path": "raw/../SCHEMA.md"})
        assert r_det.status_code == 400
    finally:
        settings.vault_dir = orig


def test_ingest_banner_header_slug_collision_and_corrupt_rollback(tmp_path: Path):
    """BUG-05 / 06 / 11: Banner Excel headers, same-day slug collision, and corrupt binary cleanup."""
    orig = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    client = TestClient(app)
    try:
        client.post("/api/init")

        # 1) Banner Excel skips merged title Row 1 and detects Row 2 columns
        r1 = client.post(
            "/api/ingest",
            files=[("files", ("SameReport.xlsx", _make_banner_xlsx("包装1"), "application/octet-stream"))],
        ).json()["results"][0]
        assert r1["ok"] is True
        cols = r1["extra_meta"]["excel_sheets"][0]["columns"]
        assert cols == ["物质编号", "物质名称", "限值要求", "适用产品"]

        # 2) Same-day same-stem .docx does NOT overwrite .xlsx raw markdown
        r2 = client.post(
            "/api/ingest",
            files=[("files", ("SameReport.docx", _make_docx("同名Word内容"), "application/octet-stream"))],
        ).json()["results"][0]
        assert r2["ok"] is True
        assert r2["raw_path"] != r1["raw_path"]
        assert (tmp_path / r1["raw_path"]).exists()
        assert (tmp_path / r2["raw_path"]).exists()

        # 3) Corrupted .xlsx fails gracefully and leaves ZERO orphan binary in raw/files/
        before = set(p.name for p in (tmp_path / "raw" / "files").glob("*"))
        r_bad = client.post(
            "/api/ingest",
            files=[("files", ("Corrupt.xlsx", b"NOT_A_ZIP", "application/octet-stream"))],
        ).json()["results"][0]
        after = set(p.name for p in (tmp_path / "raw" / "files").glob("*"))
        assert r_bad["ok"] is False
        assert before == after
    finally:
        settings.vault_dir = orig


def test_bm25_cold_start_auto_index_freshness_confidence_and_lint(tmp_path: Path):
    """BUG-07 / 08 / 12 / 13: 1-doc BM25Plus positive score, auto-index sync, confidence downgrade & missing source lint."""
    orig = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    client = TestClient(app)
    try:
        client.post("/api/init")
        r_a = client.post("/api/ingest", files=[("files", ("src_a.md", b"# A\nPPWR", "text/markdown"))]).json()["results"][0]
        r_b = client.post("/api/ingest", files=[("files", ("src_b.md", b"# B\nPPWR", "text/markdown"))]).json()["results"][0]

        # Single wiki page cold-start BM25 test
        p1 = tmp_path / "wiki" / "entities" / "PPWR法规.md"
        p1.write_text(
            dump_frontmatter(
                {
                    "title": "PPWR法规",
                    "type": "entity",
                    "aliases": ["PPWR"],
                    "status": "active",
                    "sources": [r_a["raw_path"], r_b["raw_path"]],
                    "confidence": "high",
                    "contested": False,
                    "updated": "2026-11-28",
                },
                "PPWR 欧盟包装与包装废弃物法规。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(tmp_path)
        asyncio.run(build_index(tmp_path, include_vectors=False))

        # BM25Plus must return positive rank even when N=1 and all docs contain "PPWR"
        hits_cold = asyncio.run(hybrid_search(tmp_path, queries=["PPWR"], top_k=5))
        assert len(hits_cold) == 1
        assert hits_cold[0]["diagnostics"]["bm25_rank"] == 1

        # Add a second page via PUT /api/file -> auto-refreshes lightweight index without manual build_index!
        client.put(
            "/api/file",
            json={
                "path": "wiki/concepts/PFAS概念.md",
                "content": dump_frontmatter(
                    {
                        "title": "PFAS概念",
                        "type": "concept",
                        "aliases": ["PFAS"],
                        "status": "active",
                        "sources": [r_a["raw_path"]],
                        "confidence": "medium",
                        "contested": False,
                        "updated": "2026-11-28",
                    },
                    "全氟化合物 PFAS 限值要求。",
                ),
            },
        )
        hits_new = asyncio.run(hybrid_search(tmp_path, queries=["PFAS"], top_k=5))
        assert any(h["title"] == "PFAS概念" for h in hits_new)

        # Delete PFAS page -> auto-prunes index, NO ghost hit!
        assert client.delete("/api/wiki/page", params={"path": "wiki/concepts/PFAS概念.md"}).status_code == 200
        hits_after_del = asyncio.run(hybrid_search(tmp_path, queries=["PFAS"], top_k=5))
        assert not any(h["title"] == "PFAS概念" for h in hits_after_del)

        # Delete 1 of 2 shared raw sources with cleanup_exclusive_wiki=True -> confidence downgrades high -> medium
        del_shared = client.delete("/api/raw", params={"path": r_a["raw_path"], "cleanup_exclusive_wiki": True}).json()
        assert del_shared["deleted"] is True
        ppwr_page = next(p for p in list_wiki_pages(tmp_path) if p["title"] == "PPWR法规")
        assert len(ppwr_page["sources"]) == 1
        assert ppwr_page["confidence"] == "medium"

        # Delete remaining raw source with cleanup_exclusive_wiki=False -> lint flags missing_raw_source
        client.delete("/api/raw", params={"path": r_b["raw_path"], "cleanup_exclusive_wiki": False})
        lint = run_structural_lint(tmp_path)
        assert any(i["kind"] == "missing_raw_source" for i in lint["issues"])
    finally:
        settings.vault_dir = orig


def test_drilldown_art12a_bilingual_pfas_and_truncation_transparency(tmp_path: Path):
    """BUG-09 / 10: Exact Art.12 vs Art.12a vs Art.120, English PFAS fallback, and truncation metadata."""
    orig = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    client = TestClient(app)
    try:
        client.post("/api/init")
        r_clause = client.post(
            "/api/ingest",
            files=[("files", ("clauses.xlsx", _make_clause_xlsx(), "application/octet-stream"))],
        ).json()["results"][0]
        r_pptx = client.post(
            "/api/ingest",
            files=[("files", ("pfas.pptx", _make_pptx(), "application/octet-stream"))],
        ).json()["results"][0]

        # 1) Art.12a extracted accurately as '12a', not '12'
        assert extract_clause_numbers("欧盟电池法 Art.12a 要求") == ["12a"]

        # 2) Querying Art.12 matches ONLY BAT-012, excluding BOTH BAT-012A and BAT-120
        dd12 = drilldown_raw_sources(tmp_path, [r_clause["raw_path"]], "第12条有什么要求？", ["Art.12"])
        rows12 = [r for h in dd12["hits"] for r in h["rows"]]
        assert any("BAT-012 |" in r for r in rows12)
        assert not any("BAT-012A" in r for r in rows12)
        assert not any("BAT-120" in r for r in rows12)

        # 3) Querying Art.12a matches ONLY BAT-012A
        dd12a = drilldown_raw_sources(tmp_path, [r_clause["raw_path"]], "Art.12a 规定了什么？", [])
        rows12a = [r for h in dd12a["hits"] for r in h["rows"]]
        assert any("BAT-012A" in r for r in rows12a)
        assert not any("BAT-012 |" in r for r in rows12a)

        # 4) Bilingual fallback hits English acronym PFAS in PPTX table
        dd_pfas = drilldown_raw_sources(tmp_path, [r_pptx["raw_path"]], "PFAS 限值是多少？", [])
        assert len(dd_pfas["hits"]) == 1
        assert any("50 ppm" in r for r in dd_pfas["hits"][0]["rows"])

        # 5) Truncation transparency when matching 35 rows (>25 limit)
        dd99 = drilldown_raw_sources(tmp_path, [r_clause["raw_path"]], "Art.99 对应哪些要求？", ["Art.99"])
        hit99 = dd99["hits"][0]
        assert hit99["row_count"] == 25
        assert hit99["total_matched"] == 35
        assert hit99["truncated"] is True
        assert any("共命中 35 行" in blk and "截断" in blk for blk in dd99["evidence_blocks"])
    finally:
        settings.vault_dir = orig


def test_long_eu_english_pdf_smart_digest_and_article_drilldown(tmp_path: Path):
    """v0.3.2: Long EU Official Journal PDF (recitals >30k chars) smart digest + Article N page-anchored drilldown."""
    orig = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    client = TestClient(app)
    try:
        client.post("/api/init")

        # Build a realistic multi-page EU Regulation PDF with huge Whereas recitals before operative articles
        doc = pymupdf.open()
        p1 = doc.new_page()
        p1.insert_text(
            (50, 60),
            "REGULATION (EU) 2023/1542 OF THE EUROPEAN PARLIAMENT AND OF THE COUNCIL\n"
            "of 12 July 2023 concerning batteries and waste batteries\n"
            "Whereas:\n"
            "(1) The European Green Deal is Europe's growth strategy.\n",
        )
        # Add 18 pages of long recitals (~32,000 chars) wrapped inside page rect so naive raw_body[:26000] never reaches Article 7
        recital_chunk = "Whereas recital background text explaining harmonized sustainability rules across Member States. " * 22
        for i in range(2, 20):
            pg = doc.new_page()
            pg.insert_textbox(pymupdf.Rect(40, 40, 550, 800), f"({i}) {recital_chunk[:1900]}", fontsize=9)

        # Operative text starts on Page 20
        p20 = doc.new_page()
        p20.insert_text(
            (50, 50),
            "HAVE ADOPTED THIS REGULATION:\n\n"
            "CHAPTER I\nGENERAL PROVISIONS\n\n"
            "Article 1\nSubject matter and scope\n"
            "1. This Regulation lays down requirements on sustainability, safety, labelling and digital battery passports.\n\n"
            "CHAPTER II\nSUSTAINABILITY AND SAFETY REQUIREMENTS\n\n"
            "Article 7\nCarbon footprint of electric vehicle batteries\n"
            "1. For electric vehicle batteries and rechargeable industrial batteries with capacity greater than 2 kWh,\n"
            "a carbon footprint declaration shall be drawn up for each battery model per manufacturing plant.\n",
        )
        # Article 7 continues onto Page 21, followed by Article 12, Article 12a, Article 96, ANNEX I
        p21 = doc.new_page()
        p21.insert_text(
            (50, 50),
            "2. The carbon footprint declaration shall apply from 18 February 2025 for electric vehicle batteries.\n\n"
            "Article 12\nSafety of stationary battery energy storage systems\n"
            "1. Stationary battery energy storage systems placed on the market shall be safe during normal operation.\n\n"
            "Article 12a\nSpecial supplementary rules for portable batteries\n"
            "1. Portable batteries of general use shall satisfy supplementary leakage testing.\n\n"
            "Article 96\nEntry into force and application\n"
            "This Regulation shall enter into force on the twentieth day following its publication.\n\n"
            "ANNEX I\nRESTRICTIONS ON SUBSTANCES\n"
            "Mercury and cadmium limits apply to all battery categories.\n",
        )
        pdf_bytes = doc.tobytes()
        doc.close()

        ing = client.post(
            "/api/ingest",
            files=[("files", ("EU_2023_1542_Simulated.pdf", pdf_bytes, "application/pdf"))],
        ).json()["results"][0]
        assert ing["ok"] is True
        raw_path = ing["raw_path"]
        raw_text = (tmp_path / raw_path).read_text(encoding="utf-8")
        assert len(raw_text) > 28000

        # 1) Smart digest skips 30k recitals and captures TOC + Article 7 + Article 96 + ANNEX I
        digest = _build_smart_compile_excerpt(raw_text, max_chars=28000)
        assert "Article 7" in digest
        assert "Article 96" in digest
        assert "ANNEX I" in digest
        assert "18 February 2025" in digest

        # 2) Chinese question about 第7条 drills down exact English Article 7 across Page 20-21
        dd7 = drilldown_raw_sources(tmp_path, [raw_path], "欧盟新电池法第7条有哪些碳足迹要求？", ["Art.7"])
        assert len(dd7["hits"]) == 1
        h7 = dd7["hits"][0]
        assert h7["kind"] == "passage"
        assert "Article 7" in h7["section"]
        assert "Page 20" in h7["section"]
        assert "18 February 2025" in h7["content"]
        assert "Article 12" not in h7["content"]

        # 3) Article 12 does NOT pull Article 12a
        dd12 = drilldown_raw_sources(tmp_path, [raw_path], "第12条固定储能安全要求", ["Art.12"])
        assert len(dd12["hits"]) == 1
        assert "stationary battery energy storage" in dd12["hits"][0]["content"].lower()
        assert "Article 12a" not in dd12["hits"][0]["content"]
    finally:
        settings.vault_dir = orig


def test_query_wikilink_auto_repair_and_dead_link_stripping():
    """v0.3.5: Paraphrased LLM wikilinks auto-resolve to exact page titles; non-existent links strip to plain text."""
    pages = [
        {
            "path": "wiki/entities/欧盟包装和包装废弃物法规（EU 2025-40）.md",
            "category": "entities",
            "title": "欧盟包装和包装废弃物法规（EU 2025/40）",
            "aliases": ["PPWR", "EU 2025/40"],
            "sources": [],
        },
        {
            "path": "wiki/summaries/summary-ppwr.md",
            "category": "summaries",
            "title": "欧盟包装和包装废弃物法规（PPWR）来源摘要",
            "aliases": ["PPWR摘要"],
            "sources": [],
        },
        {
            "path": "wiki/concepts/包装标签与标记要求.md",
            "category": "concepts",
            "title": "包装标签与标记要求",
            "aliases": ["标签要求"],
            "sources": [],
        },
    ]
    raw_answer = (
        "出处：[[欧盟包装和包装废弃物法规（PPWR）]] Article 12；"
        "[[包装标签与标记要求]]；以及幻觉引用 [[根本不存在的页面]]。"
    )
    fixed, cited = _normalize_answer_wikilinks(raw_answer, pages, pages)
    assert "[[欧盟包装和包装废弃物法规（EU 2025/40）|欧盟包装和包装废弃物法规（PPWR）]]" in fixed
    assert "[[包装标签与标记要求]]" in fixed
    assert "[[根本不存在的页面]]" not in fixed
    assert "根本不存在的页面" in fixed
    assert [c["title"] for c in cited] == ["欧盟包装和包装废弃物法规（EU 2025/40）", "包装标签与标记要求"]


def test_incremental_vector_sync_cache_invalidation_and_sse_stream(tmp_path: Path):
    """v0.4.0: Incremental vector reuse, auto-invalidating query TTL cache, and SSE streaming endpoint."""
    orig = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    clear_query_cache()
    client = TestClient(app)
    try:
        client.post("/api/init")
        r_a = client.post("/api/ingest", files=[("files", ("ppwr_sse.md", b"# PPWR\nArt.12 labelling", "text/markdown"))]).json()["results"][0]
        p1 = tmp_path / "wiki" / "entities" / "PPWR法规.md"
        p1.write_text(
            dump_frontmatter(
                {
                    "title": "PPWR法规",
                    "type": "entity",
                    "aliases": ["PPWR"],
                    "status": "active",
                    "sources": [r_a["raw_path"]],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-11-28",
                },
                "PPWR 法规核心正文。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(tmp_path)

        # 1) Incremental vector sync: 1st build embeds 1 page; 2nd build with 1 new page embeds ONLY the new page!
        embed_calls: list[str] = []

        async def fake_embed(text: str):
            embed_calls.append(text[:30])
            return [1.0, 0.0, 0.0, 0.0]

        with patch("app.services.indexer_service.embedding_client.is_configured", return_value=True), \
             patch("app.services.indexer_service.embedding_client.embed_text", side_effect=fake_embed):
            res1 = asyncio.run(build_index(tmp_path, include_vectors=True))
            assert res1["vector_count"] == 1
            assert len(embed_calls) == 1

            # Re-running with no changes -> 0 new embedding calls!
            res2 = asyncio.run(build_index(tmp_path, include_vectors=True))
            assert res2["vector_count"] == 1
            assert len(embed_calls) == 1
            assert "0 次模型调用" in res2["vector_note"]

            # Add 2nd page -> embeds ONLY 1 new page, reuses 1st!
            p2 = tmp_path / "wiki" / "concepts" / "包装标签.md"
            p2.write_text(
                dump_frontmatter(
                    {
                        "title": "包装标签",
                        "type": "concept",
                        "aliases": ["Labelling"],
                        "status": "active",
                        "sources": [r_a["raw_path"]],
                        "confidence": "medium",
                        "contested": False,
                        "updated": "2026-11-28",
                    },
                    "包装标签须清晰标注材料成分。",
                ),
                encoding="utf-8",
            )
            rebuild_index_md(tmp_path)
            res3 = asyncio.run(build_index(tmp_path, include_vectors=True))
            assert res3["vector_count"] == 2
            assert len(embed_calls) == 2
            assert "新增/更新 1 篇" in res3["vector_note"]
            assert "复用已有 1 篇" in res3["vector_note"]

        # 2) SSE stream emits status -> meta -> delta -> done, caches result, and auto-invalidates on vault change
        stream_calls = 0

        async def fake_rw(**kwargs):
            return {"normalized_intent": "PPWR标签要求", "search_queries": ["PPWR", "包装标签"], "selected_titles": ["PPWR法规", "包装标签"]}

        async def fake_stream(**kwargs):
            nonlocal stream_calls
            stream_calls += 1
            yield "核心结论："
            yield "参见 [[PPWR]] 与 [[包装标签]]。"

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rw), \
             patch("app.services.query_service.llm_client.chat_text_stream", side_effect=fake_stream), \
             patch("app.services.indexer_service.embedding_client.is_configured", return_value=False):
            r_sse1 = client.post("/api/query/stream", json={"question": "PPWR标签要求是什么？"})
            assert r_sse1.status_code == 200
            body1 = r_sse1.text
            assert "event: status" in body1
            assert "event: meta" in body1
            assert "event: delta" in body1
            assert "event: done" in body1
            assert "[[PPWR法规|PPWR]]" in body1
            assert stream_calls == 1

            # 2nd identical call hits TTL cache -> 0 new LLM stream calls!
            r_sse2 = client.post("/api/query/stream", json={"question": "PPWR标签要求是什么？"})
            assert r_sse2.status_code == 200
            assert '"cached": true' in r_sse2.text
            assert stream_calls == 1

            # Modify wiki/index.md -> cache auto-invalidates -> triggers fresh stream call!
            idx_p = tmp_path / "wiki" / "index.md"
            idx_p.write_text(idx_p.read_text(encoding="utf-8") + "\n<!-- changed -->\n", encoding="utf-8")
            r_sse3 = client.post("/api/query/stream", json={"question": "PPWR标签要求是什么？"})
            assert r_sse3.status_code == 200
            assert stream_calls == 2
    finally:
        clear_query_cache()
        settings.vault_dir = orig


def test_status_endpoint_desensitized_and_admin_config_isolated(tmp_path: Path):
    """v0.4.2: /api/status must not expose model vendor/IDs or server disk paths; /api/config serves admin settings."""
    orig = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    client = TestClient(app)
    try:
        client.post("/api/init")
        st = client.get("/api/status").json()
        for sensitive_key in (
            "vault_path",
            "llm_model",
            "llm_base_url",
            "llm_key_source",
            "embedding_model",
            "embedding_base_url",
            "embedding_key_source",
        ):
            assert sensitive_key not in st
        assert "raw_count" in st and "llm_configured" in st

        cfg = client.get("/api/config").json()
        assert "llm_model" in cfg and "embedding_model" in cfg and "llm_key_source" in cfg
    finally:
        settings.vault_dir = orig


def test_enhanced_docx_nested_tables_vertical_slice_stitching_and_zero_impact(tmp_path: Path):
    """v0.4.4: Pure-local enhanced Word parsing + vertical slice stitching + offline RapidOCR table reconstruction."""
    from PIL import Image, ImageDraw, ImageFont

    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    client = TestClient(app)

    def _png_bytes(w: int, h: int, color: tuple[int, int, int]) -> bytes:
        im = Image.new("RGB", (w, h), color)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()

    def _render_milestone_slices() -> tuple[bytes, bytes]:
        """Render a crisp 3-column Chinese+English milestone table and slice vertically into 2 halves."""
        im = Image.new("RGB", (1020, 320), (255, 255, 255))
        draw = ImageDraw.Draw(im)
        font_path = None
        for cand in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\simsun.ttc"):
            if Path(cand).exists():
                font_path = cand
                break
        font = ImageFont.truetype(font_path, 22) if font_path else ImageFont.load_default()
        # Header background & grid lines
        draw.rectangle([(10, 10), (1010, 68)], fill=(242, 245, 250))
        for y_line in (10, 68, 160, 290):
            draw.line([(10, y_line), (1010, y_line)], fill=(210, 215, 224), width=1)
        draw.text((28, 26), "时间节点", fill=(20, 20, 20), font=font)
        draw.text((230, 26), "里程碑阶段", fill=(20, 20, 20), font=font)
        draw.text((460, 26), "核心合规要求与变化", fill=(20, 20, 20), font=font)

        draw.text((28, 96), "2026-08-12", fill=(20, 20, 20), font=font)
        draw.text((230, 96), "全面实施", fill=(20, 20, 20), font=font)
        draw.text((460, 96), "PPWR 包装合规与PFAS限值要求生效", fill=(20, 20, 20), font=font)

        draw.text((28, 206), "2028-08-12", fill=(20, 20, 20), font=font)
        draw.text((230, 206), "标签强制", fill=(20, 20, 20), font=font)
        draw.text((460, 206), "Art.12 统一分类回收标签全面实施", fill=(20, 20, 20), font=font)

        top_half = im.crop((0, 0, 1020, 160))
        bot_half = im.crop((0, 160, 1020, 320))
        b1, b2 = io.BytesIO(), io.BytesIO()
        top_half.save(b1, format="PNG")
        bot_half.save(b2, format="PNG")
        return b1.getvalue(), b2.getvalue()

    try:
        client.post("/api/init")

        # 1) Ordinary Word (nested sub-table + header + tiny 40x40 logo) -> 0 OCR calls!
        doc_plain = DocxDocument()
        doc_plain.sections[0].header.paragraphs[0].text = "内部合规报告 v2.0"
        doc_plain.add_heading("法规解读总览", level=1)
        doc_plain.add_paragraph("普通多行文本第一行\n普通多行文本第二行")
        doc_plain.add_picture(io.BytesIO(_png_bytes(40, 40, (200, 200, 200))))
        outer_tbl = doc_plain.add_table(rows=2, cols=2)
        outer_tbl.rows[0].cells[0].text = "条款"
        outer_tbl.rows[0].cells[1].text = "子明细"
        outer_tbl.rows[1].cells[0].text = "Art.12"
        outer_tbl.rows[1].cells[1].text = "外层说明"
        sub = outer_tbl.rows[1].cells[1].add_table(rows=2, cols=2)
        sub.rows[0].cells[0].text = "子编号"
        sub.rows[0].cells[1].text = "要求"
        sub.rows[1].cells[0].text = "SUB-01"
        sub.rows[1].cells[1].text = "嵌套子表核心要求"
        buf_plain = io.BytesIO()
        doc_plain.save(buf_plain)

        with patch("app.services.ingest_service.ocr_image_to_markdown") as mock_ocr:
            r_plain = client.post(
                "/api/ingest",
                files=[("files", ("ordinary_report.docx", buf_plain.getvalue(), "application/octet-stream"))],
            ).json()["results"][0]
            assert r_plain["ok"] is True
            assert mock_ocr.call_count == 0
            assert r_plain["extra_meta"]["extracted_images"] == 0
            plain_md = (tmp_path / r_plain["raw_path"]).read_text(encoding="utf-8")
            assert "内部合规报告 v2.0" in plain_md
            assert "SUB-01" in plain_md and "嵌套子表核心要求" in plain_md

        # 2) Real sliced milestone Word -> auto-stitch (1020x320) -> real offline RapidOCR -> Markdown table -> drilldown!
        slice1, slice2 = _render_milestone_slices()
        doc_sliced = DocxDocument()
        doc_sliced.add_heading("里程碑规划", level=1)
        doc_sliced.add_picture(io.BytesIO(slice1))
        doc_sliced.add_picture(io.BytesIO(slice2))
        buf_sliced = io.BytesIO()
        doc_sliced.save(buf_sliced)

        r_sliced = client.post(
            "/api/ingest",
            files=[("files", ("milestone_sliced.docx", buf_sliced.getvalue(), "application/octet-stream"))],
        ).json()["results"][0]
        assert r_sliced["ok"] is True
        assert r_sliced["extra_meta"]["stitched_image_groups"] == 1
        assert r_sliced["extra_meta"]["ocr_recognized_images"] == 1
        img_file = tmp_path / "raw" / "files" / f"{r_sliced['slug']}_images" / "img_01.png"
        assert img_file.exists()
        with Image.open(img_file) as stitched_im:
            assert stitched_im.size == (1020, 320)
        sliced_md = (tmp_path / r_sliced["raw_path"]).read_text(encoding="utf-8")
        assert "2026-08-12" in sliced_md
        assert "2028-08-12" in sliced_md
        assert "|" in sliced_md

        # Verify the OCR-restored Markdown table is immediately searchable by drilldown_raw_sources!
        dd = drilldown_raw_sources(tmp_path, [r_sliced["raw_path"]], "第12条里程碑是什么时候？", ["Art.12"])
        assert len(dd["hits"]) >= 1
        assert any("2028-08-12" in r for r in dd["hits"][0]["rows"])

        # Deleting raw Word also cleans up archived stitched images folder
        assert client.delete("/api/raw", params={"path": r_sliced["raw_path"]}).status_code == 200
        assert not img_file.parent.exists()
    finally:
        settings.vault_dir = orig_vault


def test_v050_config_single_source_and_prod_static_hosting(tmp_path: Path):
    """v0.5.0: Zero hardcoded vendor model IDs in Git-tracked config/templates, and safe prod SPA hosting."""
    from fastapi import FastAPI
    from app.main import _mount_prod_frontend

    repo_root = Path(__file__).resolve().parents[2]
    cfg_src = (repo_root / "backend" / "app" / "core" / "config.py").read_text(encoding="utf-8").lower()
    env_example = (repo_root / "backend" / ".env.example").read_text(encoding="utf-8").lower()
    for forbidden in ("deepseek", "doubao", "volces.com"):
        assert forbidden not in cfg_src, f"config.py must not hardcode {forbidden}"
        assert forbidden not in env_example, f".env.example must not hardcode {forbidden}"

    # Build a synthetic dist directory and verify prod SPA mounting + API 404 isolation + traversal protection
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>REGWIKI_SPA_OK</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")

    orig_mode = settings.app_mode
    orig_dist = settings.frontend_dist_dir
    settings.app_mode = "prod"
    settings.frontend_dist_dir = str(dist_dir)
    try:
        prod_app = FastAPI()

        @prod_app.get("/api/ping")
        def _ping():
            return {"pong": True}

        _mount_prod_frontend(prod_app)
        c = TestClient(prod_app)

        assert c.get("/api/ping").json() == {"pong": True}
        assert c.get("/api/nonexistent").status_code == 404
        r_root = c.get("/")
        assert r_root.status_code == 200 and "REGWIKI_SPA_OK" in r_root.text
        r_asset = c.get("/assets/app.js")
        assert r_asset.status_code == 200 and "console.log" in r_asset.text
        r_spa = c.get("/admin/settings")
        assert r_spa.status_code == 200 and "REGWIKI_SPA_OK" in r_spa.text
        # Traversal outside dist must NEVER leak sibling secret.txt
        r_trav = c.get("/../secret.txt")
        assert "TOP_SECRET" not in r_trav.text
    finally:
        settings.app_mode = orig_mode
        settings.frontend_dist_dir = orig_dist


def test_v052_admin_password_lock_and_portal_public_access(tmp_path: Path, monkeypatch):
    """v0.5.2: ADMIN_PASSWORD protects admin write/config APIs while keeping portal search & provenance open."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    client = TestClient(app)
    try:
        # 1) When ADMIN_PASSWORD is unset, auth is disabled and admin routes work directly
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
        assert client.get("/api/auth/status").json() == {"auth_enabled": False, "authenticated": True}
        assert client.post("/api/init").status_code == 200
        assert client.get("/api/config").status_code == 200

        # 2) Enable ADMIN_PASSWORD -> portal read endpoints remain open, admin/write endpoints return 401
        monkeypatch.setenv("ADMIN_PASSWORD", "CorpAdmin#2026")
        assert client.get("/api/auth/status").json() == {"auth_enabled": True, "authenticated": False}
        assert client.get("/api/status").status_code == 200
        assert client.get("/api/wiki/pages").status_code == 200
        assert client.get("/api/raw").status_code == 200
        assert client.get("/api/file", params={"path": "SCHEMA.md"}).status_code == 200

        for method, url, kwargs in (
            ("get", "/api/config", {}),
            ("post", "/api/config", {"json": {"token_budget": 12000}}),
            ("post", "/api/init", {}),
            ("put", "/api/file", {"json": {"path": "SCHEMA.md", "content": "hack"}}),
            ("delete", "/api/raw", {"params": {"path": "raw/x.md"}}),
            ("delete", "/api/wiki/page", {"params": {"path": "wiki/concepts/x.md"}}),
        ):
            r = getattr(client, method)(url, **kwargs)
            assert r.status_code == 401, f"{method.upper()} {url} should require admin auth, got {r.status_code}"

        # 3) Wrong password rejected; correct password issues valid HMAC token
        assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
        login_res = client.post("/api/auth/login", json={"password": "CorpAdmin#2026"})
        assert login_res.status_code == 200
        token = login_res.json()["token"]
        assert token and token.count(".") == 2

        headers = {"X-Admin-Token": token}
        assert client.get("/api/auth/status", headers=headers).json() == {"auth_enabled": True, "authenticated": True}
        assert client.get("/api/config", headers=headers).status_code == 200
        assert client.post("/api/init", headers=headers).status_code == 200

        # 4) Tampered token rejected
        assert client.get("/api/config", headers={"X-Admin-Token": token + "tampered"}).status_code == 401
    finally:
        settings.vault_dir = orig_vault


def test_v060_scale_200_raw_800_wiki_performance_and_routing_cap(tmp_path: Path):
    """v0.6.0: Verify 200 large raw docs + 800 wiki pages stay fast via header-only cache & bounded LLM routing."""
    import time
    from app.repositories.vault_repo import list_raw_sources, list_wiki_pages, rebuild_index_md
    from app.services.indexer_service import build_index
    from app.services.init_service import init_vault
    from app.services.query_service import _build_compact_routing_index
    from app.services.raw_service import list_raw_catalog, search_raw_verbatim

    init_vault(tmp_path)

    # 1) Create 200 raw files with 40KB body each (8MB total) + 800 wiki pages across all 5 categories
    filler_body = ("## [Page 1]\n合规通用条款正文示例文本 PFAS 包装回收要求。\n" * 600)
    raw_dir = tmp_path / "raw"
    for i in range(200):
        rp = raw_dir / f"20261128-reg-{i:03d}.md"
        rp.write_text(
            dump_frontmatter(
                {
                    "title": f"法规文档_{i:03d}",
                    "slug": f"20261128-reg-{i:03d}",
                    "kind": "ref",
                    "file_type": "pdf" if i % 2 == 0 else "xlsx",
                    "original_filename": f"法规文档_{i:03d}.pdf",
                    "external_path": f"raw/files/20261128-reg-{i:03d}.pdf",
                    "ingested_at": "2026-11-28 10:00:00",
                    "compiled": True,
                },
                filler_body,
            ),
            encoding="utf-8",
        )

    cats = ["summaries", "entities", "concepts", "comparisons", "syntheses"]
    for j in range(800):
        cat = cats[j % len(cats)]
        is_target = (j == 789)  # Deep in syntheses/ — old [:18000] truncation would completely miss it!
        title = "欧盟电池护照合规实操指南" if is_target else f"法规百科条目_{j:03d}"
        aliases = ["电池护照", "Battery Passport"] if is_target else [f"别名{j:03d}"]
        body = (
            "本指南详细规定欧盟电池护照二维码与碳足迹披露义务。"
            if is_target
            else f"第 {j} 篇法规百科说明了通用合规管理流程与周期复核要求。"
        )
        wp = tmp_path / "wiki" / cat / f"page_{j:03d}.md"
        wp.write_text(
            dump_frontmatter(
                {
                    "title": title,
                    "type": cat[:-1] if cat != "summaries" else "summary",
                    "aliases": aliases,
                    "status": "active",
                    "sources": [f"raw/20261128-reg-{j % 200:03d}.md"],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-11-28",
                },
                body,
            ),
            encoding="utf-8",
        )

    full_index = rebuild_index_md(tmp_path)
    assert len(full_index) > 50000  # Huge index.md (~80KB+)

    # 2) Cold & warm catalog listing must stay super fast via header-only scan + mtime cache
    t0 = time.perf_counter()
    cat_cold = list_raw_catalog(tmp_path)
    cold_ms = (time.perf_counter() - t0) * 1000
    assert len(cat_cold) == 200
    assert cat_cold[0]["derived_wiki_count"] == 4

    t1 = time.perf_counter()
    cat_warm = list_raw_catalog(tmp_path)
    warm_ms = (time.perf_counter() - t1) * 1000
    assert len(cat_warm) == 200
    assert warm_ms < 250, f"Warm 200-raw + 800-wiki catalog took too long: {warm_ms:.1f}ms (cold={cold_ms:.1f}ms)"

    # 3) Editing a single wiki page immediately invalidates its cache entry
    edit_target = tmp_path / "wiki" / "entities" / "page_001.md"
    edit_target.write_text(
        edit_target.read_text(encoding="utf-8").replace("法规百科条目_001", "已更新法规标题_001"),
        encoding="utf-8",
    )
    refreshed_titles = {p["title"] for p in list_wiki_pages(tmp_path)}
    assert "已更新法规标题_001" in refreshed_titles

    # 4) Verbatim search across 200 files respects limit=50 and exposes total_matched_files=200
    sr = search_raw_verbatim(tmp_path, "PFAS", limit=50)
    assert sr["total_matched_files"] == 200
    assert len(sr["matches"]) == 50
    assert sr["truncated"] is True

    # 5) Compact routing index keeps prompt <= 10,000 chars AND still retrieves page #789 in syntheses/!
    asyncio.run(build_index(tmp_path, include_vectors=False))
    compact_idx = asyncio.run(
        _build_compact_routing_index(tmp_path, "电池护照二维码有什么要求？", False, full_index)
    )
    assert len(compact_idx) <= 10000
    assert "欧盟电池护照合规实操指南" in compact_idx


def test_v070_doc_quotas_and_4layer_query_rate_limit_circuit_breaker(tmp_path: Path):
    """v0.7.0: Verify configurable doc quotas (dedup-safe), question length cap, IP rate limit (cache-exempt), and daily circuit breaker."""
    from app.core.guard import get_daily_usage_snapshot, reset_runtime_guard_state
    from app.repositories.vault_repo import rebuild_index_md
    from app.services.indexer_service import build_index
    from app.services.query_service import clear_query_cache

    orig_vault = settings.vault_dir
    orig_vals = {
        "max_raw_docs": settings.max_raw_docs,
        "max_upload_batch": settings.max_upload_batch,
        "max_upload_file_mb": settings.max_upload_file_mb,
        "max_question_chars": settings.max_question_chars,
        "rate_limit_query_per_min": settings.rate_limit_query_per_min,
        "rate_limit_query_per_hour": settings.rate_limit_query_per_hour,
        "max_concurrent_llm_queries": settings.max_concurrent_llm_queries,
        "daily_llm_call_limit": settings.daily_llm_call_limit,
        "daily_token_budget": settings.daily_token_budget,
    }
    settings.vault_dir = str(tmp_path)
    settings.max_raw_docs = 2
    settings.max_upload_batch = 2
    settings.max_upload_file_mb = 50
    settings.max_question_chars = 30
    settings.rate_limit_query_per_min = 2
    settings.rate_limit_query_per_hour = 10
    settings.max_concurrent_llm_queries = 4
    settings.daily_llm_call_limit = 2
    settings.daily_token_budget = 2000000
    reset_runtime_guard_state()
    clear_query_cache()
    client = TestClient(app)

    try:
        client.post("/api/init")

        # 1) Status & admin config expose dynamic quota values
        st = client.get("/api/status").json()
        assert st["max_raw_docs"] == 2 and st["max_question_chars"] == 30
        cfg = client.get("/api/config").json()
        assert cfg["max_raw_docs"] == 2 and cfg["daily_llm_call_limit"] == 2

        # 2) Batch size > max_upload_batch rejected (400)
        r_batch = client.post(
            "/api/ingest",
            files=[
                ("files", ("a.txt", b"doc a", "text/plain")),
                ("files", ("b.txt", b"doc b", "text/plain")),
                ("files", ("c.txt", b"doc c", "text/plain")),
            ],
        )
        assert r_batch.status_code == 400 and "单次最多同时上传" in r_batch.json()["detail"]

        # 3) Upload 2 unique files -> OK; duplicate SHA256 -> OK (does NOT consume new quota!); 3rd unique -> 400!
        r_ok = client.post(
            "/api/ingest",
            files=[
                ("files", ("doc1.txt", b"regulation one content", "text/plain")),
                ("files", ("doc2.txt", b"regulation two content", "text/plain")),
            ],
        )
        assert r_ok.status_code == 200 and len(r_ok.json()["results"]) == 2

        r_dup = client.post(
            "/api/ingest",
            files=[("files", ("doc1_copy.txt", b"regulation one content", "text/plain"))],
        )
        assert r_dup.status_code == 200 and r_dup.json()["results"][0]["duplicate"] is True

        r_over = client.post(
            "/api/ingest",
            files=[("files", ("doc3.txt", b"regulation three content", "text/plain"))],
        )
        assert r_over.status_code == 400 and "原始文档总数量超出上限" in r_over.json()["detail"]

        # Seed a wiki page + index so query hits LLM path
        wp = tmp_path / "wiki" / "entities" / "测试法规.md"
        wp.write_text(
            dump_frontmatter(
                {
                    "title": "测试法规",
                    "type": "entity",
                    "aliases": ["测试"],
                    "status": "active",
                    "sources": [r_ok.json()["results"][0]["raw_path"]],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-11-29",
                },
                "测试法规要求建立完善的合规审查流程。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(tmp_path)
        asyncio.run(build_index(tmp_path, include_vectors=False))

        # 4) Question exceeding max_question_chars -> 400
        r_long = client.post("/api/query", json={"question": "a" * 35})
        assert r_long.status_code == 400 and "提问内容过长" in r_long.json()["detail"]

        async def fake_rw(**kwargs):
            return {"normalized_intent": "测试法规要求", "search_queries": ["测试法规"], "selected_titles": ["测试法规"]}

        async def fake_ans(**kwargs):
            return "依据 [[测试法规]]，需建立合规审查流程。"

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rw), \
             patch("app.services.query_service.llm_client.chat_text", side_effect=fake_ans), \
             patch("app.services.indexer_service.embedding_client.is_configured", return_value=False):
            # 2 distinct queries from IP-A succeed
            q1 = client.post("/api/query", json={"question": "测试法规要求1"}, headers={"X-Forwarded-For": "10.0.0.1"})
            assert q1.status_code == 200
            q2 = client.post("/api/query", json={"question": "测试法规要求2"}, headers={"X-Forwarded-For": "10.0.0.1"})
            assert q2.status_code == 200

            # Cached repeat of q1 STILL succeeds even at rate limit AND daily limit!
            q1_cached = client.post("/api/query", json={"question": "测试法规要求1"}, headers={"X-Forwarded-For": "10.0.0.1"})
            assert q1_cached.status_code == 200 and q1_cached.json()["cached"] is True

            # New query from IP-B hits daily_llm_call_limit=2 circuit breaker -> 429!
            q_cb = client.post("/api/query", json={"question": "测试法规要求3"}, headers={"X-Forwarded-For": "10.0.0.2"})
            assert q_cb.status_code == 429 and "熔断" in q_cb.json()["detail"]

            # Raise daily limit -> IP-A still blocked by per-minute rate limit=2 -> 429!
            settings.daily_llm_call_limit = 100
            q_rl = client.post("/api/query", json={"question": "测试法规要求4"}, headers={"X-Forwarded-For": "10.0.0.1"})
            assert q_rl.status_code == 429 and "提问过于频繁" in q_rl.json()["detail"]

            snap = get_daily_usage_snapshot(tmp_path)
            assert snap["calls"] == 2 and snap["estimated_tokens"] > 0
    finally:
        for k, v in orig_vals.items():
            setattr(settings, k, v)
        settings.vault_dir = orig_vault
        reset_runtime_guard_state()
        clear_query_cache()


def test_v072_cors_open_and_pna_headers_for_vue2_embed():
    """v0.7.2: Backend CORS must allow arbitrary external origins without credentials plus Chrome PNA preflight."""
    client = TestClient(app)
    opt = client.options(
        "/api/query/stream",
        headers={
            "Origin": "https://biz-portal.corp.local",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert opt.status_code == 200
    assert opt.headers.get("access-control-allow-origin") == "*"
    assert opt.headers.get("access-control-allow-private-network") == "true"

    st = client.get("/api/status", headers={"Origin": "https://biz-portal.corp.local"})
    assert st.status_code == 200
    assert st.headers.get("access-control-allow-origin") == "*"


def test_v080_version_auto_detect_supersede_quota_neutral_and_active_only_drilldown(tmp_path: Path):
    """v0.8.0: Auto-detect older same-format revision, supersede cleanly at full quota, and drilldown ONLY latest version."""
    import json as _json
    import openpyxl as _openpyxl
    from app.repositories.vault_repo import parse_frontmatter
    from app.services.compiler_service import compile_raw_source
    from app.services.drilldown_service import drilldown_raw_sources

    orig_vault = settings.vault_dir
    orig_max = settings.max_raw_docs
    settings.vault_dir = str(tmp_path)
    settings.max_raw_docs = 2
    client = TestClient(app)

    def _make_eval_xlsx(risk: str, owner: str) -> bytes:
        wb = _openpyxl.Workbook()
        ws = wb.active
        ws.title = "合规义务评估"
        ws.append(["法规名称", "对应章节", "风险等级", "责任人"])
        ws.append(["PPWR", "Art.12", risk, owner])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    try:
        client.post("/api/init")

        # 1) Upload Q1 Excel + complementary PDF (fills max_raw_docs=2 completely!)
        r_q1 = client.post(
            "/api/ingest",
            files=[
                ("files", ("PPWR合规评估_2026Q1.xlsx", _make_eval_xlsx("旧版低风险", "张三"), "application/octet-stream")),
                ("files", ("PPWR_官方说明.txt", b"EU 2025/40 official summary text", "text/plain")),
            ],
        )
        assert r_q1.status_code == 200
        q1_path = r_q1.json()["results"][0]["raw_path"]
        txt_path = r_q1.json()["results"][1]["raw_path"]

        # Create an exclusive summary for Q1 and a shared entity page referencing Q1 + txt
        sum_p = tmp_path / "wiki" / "summaries" / "summary-ppwr-q1.md"
        sum_p.write_text(
            dump_frontmatter(
                {
                    "title": "PPWR Q1评估摘要",
                    "type": "summary",
                    "status": "active",
                    "sources": [q1_path],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-03-01",
                },
                "Q1 阶段评估摘要。",
            ),
            encoding="utf-8",
        )
        ent_p = tmp_path / "wiki" / "entities" / "PPWR法规.md"
        ent_p.write_text(
            dump_frontmatter(
                {
                    "title": "PPWR法规",
                    "type": "entity",
                    "aliases": ["PPWR"],
                    "status": "active",
                    "sources": [q1_path, txt_path],
                    "confidence": "high",
                    "contested": False,
                    "updated": "2026-03-01",
                },
                "旧版正文：Art.12 为旧版低风险，由张三负责。",
            ),
            encoding="utf-8",
        )

        # 2) Auto-detect version for Q2 Excel -> must recommend Q1 Excel (NEVER the txt!)
        q2_bytes = _make_eval_xlsx("新版高风险", "李四")
        det = client.post(
            "/api/raw/detect-version",
            files=[("files", ("PPWR合规评估_2026Q2.xlsx", q2_bytes, "application/octet-stream"))],
        )
        assert det.status_code == 200
        d0 = det.json()["detections"][0]
        assert d0["recommended_replace"] is not None
        assert d0["recommended_replace"]["raw_path"] == q1_path

        # 3) Upload Q2 replacing Q1 even when at max_raw_docs=2 (net new quota = 0 -> MUST SUCCEED!)
        r_q2 = client.post(
            "/api/ingest",
            files=[("files", ("PPWR合规评估_2026Q2.xlsx", q2_bytes, "application/octet-stream"))],
            data={"replace_map": _json.dumps({"PPWR合规评估_2026Q2.xlsx": q1_path})},
        )
        assert r_q2.status_code == 200
        q2_res = r_q2.json()["results"][0]
        assert q2_res["ok"] is True
        assert q2_res["superseded_old_path"] == q1_path
        assert q2_res["version_no"] == 2
        q2_path = q2_res["raw_path"]

        # 4) Active list & search exclude superseded Q1; include_superseded=true reveals it for audit
        st = client.get("/api/status").json()
        assert st["raw_count"] == 2 and st["superseded_raw_count"] == 1
        active_paths = [x["raw_path"] for x in client.get("/api/raw").json()["items"]]
        assert q2_path in active_paths and q1_path not in active_paths
        all_paths = [x["raw_path"] for x in client.get("/api/raw", params={"include_superseded": True}).json()["items"]]
        assert q1_path in all_paths and q2_path in all_paths

        sr_active = client.get("/api/raw/search", params={"q": "旧版低风险"}).json()
        assert len(sr_active["matches"]) == 0
        sr_all = client.get("/api/raw/search", params={"q": "旧版低风险", "include_superseded": True}).json()
        assert len(sr_all["matches"]) == 1

        # 5) Q1 summary retired (repealed); shared entity swapped Q1 -> Q2; drilldown reads ONLY Q2!
        sum_meta, _ = parse_frontmatter(sum_p.read_text(encoding="utf-8"))
        assert sum_meta["status"] == "repealed"
        ent_meta, _ = parse_frontmatter(ent_p.read_text(encoding="utf-8"))
        assert q2_path in ent_meta["sources"] and q1_path not in ent_meta["sources"]

        dd = drilldown_raw_sources(tmp_path, ent_meta["sources"], "PPWR 第12条责任人是谁？", ["Art.12"])
        joined = "\n".join(dd["evidence_blocks"])
        assert "新版高风险" in joined and "李四" in joined
        assert "旧版低风险" not in joined and "张三" not in joined

        # 6) Compiling Q2 injects revision diff instructions referencing Q1
        captured_prompts: list[str] = []

        async def fake_plan(**kwargs):
            captured_prompts.append(kwargs.get("user_prompt", ""))
            return {
                "compile_summary": "修订更新 PPWR 合规评估至 v2",
                "planned_pages": [
                    {"category": "entities", "filename": "PPWR法规.md", "title": "PPWR法规", "aliases": ["PPWR"], "status": "active", "contested": False, "focus": "以新版覆盖"}
                ],
            }

        async def fake_write(**kwargs):
            captured_prompts.append(kwargs.get("user_prompt", ""))
            return "新版正文：Art.12 为新版高风险，由李四负责。\n\n## 版本修订记录\n- 相比 Q1：风险等级调整为高风险，责任人调整为李四。"

        with patch("app.services.compiler_service.llm_client.chat_json", side_effect=fake_plan), \
             patch("app.services.compiler_service.llm_client.chat_text", side_effect=fake_write):
            comp = asyncio.run(compile_raw_source(tmp_path, q2_path))
        assert comp["version_no"] == 2 and comp["supersedes"] == q1_path
        assert any("修订版本更新模式" in p and "版本修订记录" in p for p in captured_prompts)
    finally:
        settings.vault_dir = orig_vault
        settings.max_raw_docs = orig_max


def test_compile_plan_preview_and_dedup_merge(tmp_path: Path):
    """v0.9.0: /api/compile/plan enforces mandatory summary page, normalized/alias dedup merge, and custom instruction."""
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.config import settings
    from app.repositories.vault_repo import dump_frontmatter

    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    try:
        init_vault(tmp_path)
        # Seed an existing entity page with slight bracket difference & alias
        ent_path = tmp_path / "wiki" / "entities" / "欧盟包装和包装废弃物法规（EU 2025-40）.md"
        ent_path.write_text(
            dump_frontmatter(
                {
                    "title": "欧盟包装和包装废弃物法规（EU 2025/40）",
                    "type": "entity",
                    "aliases": ["PPWR", "欧盟包装法规"],
                    "status": "active",
                    "sources": ["raw/old.md"],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-11-28",
                },
                "既有 EU 2025/40 实体正文内容。",
            ),
            encoding="utf-8",
        )
        raw_res = ingest_file_bytes(
            tmp_path,
            "PPWR_Labeling_Guide.md",
            "## 标签与回收要求\nEU 2025/40 第12条要求 2028 年起实施统一包装分类标签，再生料比例需达到 30%。\n".encode("utf-8"),
        )
        raw_path = raw_res["raw_path"]
        captured_prompts: list[str] = []

        # Intentionally omit summaries page & use slightly different brackets/alias in title
        async def fake_plan(**kwargs):
            captured_prompts.append(kwargs.get("user_prompt", ""))
            return {
                "compile_summary": "规划 PPWR 标签核心页面",
                "planned_pages": [
                    {
                        "category": "entities",
                        "filename": "ppwr.md",
                        "title": "欧盟包装和包装废弃物法规(EU 2025/40)",  # half-width brackets -> normalized match
                        "aliases": ["PPWR"],
                        "status": "active",
                        "contested": False,
                        "focus": "更新标签要求",
                    },
                    {
                        "category": "concepts",
                        "filename": "包装标签义务.md",
                        "title": "包装分类标签义务",
                        "aliases": ["PPWR Labeling"],
                        "status": "active",
                        "contested": False,
                        "focus": "提炼 2028 年标签义务",
                    },
                ],
            }

        client = TestClient(app)
        with patch("app.services.compiler_service.llm_client.chat_json", side_effect=fake_plan):
            resp = client.post(
                "/api/compile/plan",
                json={"raw_path": raw_path, "custom_instruction": "重点提炼2028年标签节点"},
            )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "重点提炼2028年标签节点" in captured_prompts[0]
        planned = data["planned_pages"]
        # Auto-guard injected 1 summary page
        assert any(p["category"] == "summaries" and p["match_mode"] == "auto_guard" for p in planned)
        # Normalized bracket title auto-merged to existing entity instead of creating duplicate
        ent_spec = next(p for p in planned if p["category"] == "entities")
        assert ent_spec["planned_action"] == "update"
        assert ent_spec["match_mode"] == "normalized"
        assert ent_spec["title"] == "欧盟包装和包装废弃物法规（EU 2025/40）"
        assert ent_spec["merge_target_path"] == "wiki/entities/欧盟包装和包装废弃物法规（EU 2025-40）.md"
        assert data["outline_info"]["total_sections"] >= 1
    finally:
        settings.vault_dir = orig_vault


def test_compile_focused_excerpt_for_long_multisheet():
    """v0.9.0: build_focused_excerpt retrieves middle/tail sheets (>28,000 chars) matching page topic."""
    from app.services.compile_audit_service import build_focused_excerpt

    filler_a = "\n".join(f"Row {i}: 通用背景说明与行政审批条款占位文本。" * 4 for i in range(420))
    filler_b = "\n".join(f"Row {i}: 常规财务归档与日常办公流程说明文本。" * 4 for i in range(420))
    raw_body = (
        "# 欧盟综合合规评估台账\n\n"
        f"## Sheet: 通用总则\n{filler_a}\n\n"
        "## Sheet: PFAS全氟化合物限值清单\n"
        "| Row | 条款 | 限值要求 | 生效年份 |\n| --- | --- | --- | --- |\n"
        "| 1 | Art.5 | 食品接触包装中 PFAS 单个物质限值 25 ppb，总量 250 ppb | 2026 |\n\n"
        f"## Sheet: 附录归档记录\n{filler_b}\n"
    )
    assert len(raw_body) > 35000

    spec = {
        "category": "concepts",
        "title": "食品接触包装 PFAS 限值要求",
        "aliases": ["PFAS", "全氟化合物"],
        "focus": "提炼 PFAS 25 ppb 与 250 ppb 限值要求及 2026 年生效节点",
    }
    excerpt = build_focused_excerpt(raw_body, spec, fallback_excerpt=raw_body[:24000], max_chars=12000)
    assert "PFAS全氟化合物限值清单" in excerpt
    assert "25 ppb" in excerpt and "250 ppb" in excerpt


def test_compile_audit_grounding_shrink_and_rollback(tmp_path: Path):
    """v0.9.0: Grounding Check detects hallucinated codes/percents, flags content shrink, generates diff, and rolls back cleanly."""
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.config import settings
    from app.repositories.vault_repo import dump_frontmatter

    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    try:
        init_vault(tmp_path)
        old_long_body = "## 核心条款解读\n\n" + ("这是原有精编的欧盟包装合规解读细节，涵盖生产者延伸责任、回收设计与供应链审核要点。" * 14)
        ent_path = tmp_path / "wiki" / "entities" / "PPWR法规.md"
        ent_path.write_text(
            dump_frontmatter(
                {
                    "title": "PPWR法规",
                    "type": "entity",
                    "aliases": ["PPWR"],
                    "status": "active",
                    "sources": ["raw/existing.md"],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-11-28",
                },
                old_long_body,
            ),
            encoding="utf-8",
        )
        raw_res = ingest_file_bytes(
            tmp_path,
            "PPWR_2026_Update.md",
            "## 包装标签义务\nEU 2025/40 第12条要求 2028 年执行统一包装标签，再生料比例 30%。\n\n## 罚款与执法\n由成员国主管部门抽查。\n".encode("utf-8"),
        )
        raw_path = raw_res["raw_path"]

        # Simulate: (1) shrinking existing PPWR法规 page drastically + hallucinating EU 2099/999 & 88%
        #           (2) creating 1 new summary page
        async def fake_write(**kwargs):
            prompt = kwargs.get("user_prompt", "")
            if "标题：PPWR法规" in prompt:
                return "简短重写正文：引用 EU 2025/40 与虚构文号 EU 2099/999，以及未出现的 88% 指标和 2033 年。"
            return "## 来源摘要\n本文归纳 EU 2025/40 第12条包装标签义务与 30% 再生料要求。"

        client = TestClient(app)
        custom_plan = [
            {
                "category": "summaries",
                "title": "PPWR更新摘要",
                "aliases": ["PPWR"],
                "status": "active",
                "contested": False,
                "focus": "总结原文",
                "merge_target_path": "",
            },
            {
                "category": "entities",
                "title": "PPWR法规",
                "aliases": ["PPWR"],
                "status": "active",
                "contested": False,
                "focus": "更新 PPWR 实体页",
                "merge_target_path": "wiki/entities/PPWR法规.md",
            },
        ]
        with patch("app.services.compiler_service.llm_client.chat_text", side_effect=fake_write):
            resp = client.post(
                "/api/compile",
                json={"raw_path": raw_path, "planned_pages": custom_plan, "compile_summary": "审阅确认编译"},
            )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        compile_id = data["compile_id"]
        audit = data["audit_report"]

        # 1) Grounding check caught hallucinated EU 2099/999, 88%, 2033 (and did NOT flag real EU 2025/40 or 30%)
        ent_unverified = next(x for x in audit["unverified_anchors"] if x["title"] == "PPWR法规")
        vals = {it["value"] for it in ent_unverified["items"]}
        assert "EU 2099/999" in vals and "88%" in vals and "2033" in vals
        assert "EU 2025/40" not in vals and "30%" not in vals

        # 2) Shrink warning & unified diff generated for PPWR法规
        assert len(audit["shrink_warnings"]) == 1
        assert audit["shrink_warnings"][0]["title"] == "PPWR法规"
        ent_audit = next(p for p in audit["page_audits"] if p["title"] == "PPWR法规")
        assert ent_audit["diff"] is not None and ent_audit["diff"]["removed_lines"] >= 1

        # 3) Coverage report shows covered vs uncovered sections
        assert "包装标签义务" in audit["covered_sections"]
        assert "罚款与执法" in audit["uncovered_sections"]

        # 4) .snapshots/ cannot be read via /api/file
        snap_read = client.get("/api/file", params={"path": f".snapshots/{compile_id}/manifest.json"})
        assert snap_read.status_code == 403

        # 5) Snapshots list & one-click rollback restores old page verbatim & removes created summary
        snaps = client.get("/api/compile/snapshots").json()["snapshots"]
        assert any(s["compile_id"] == compile_id and not s["rolled_back"] for s in snaps)

        rb = client.post("/api/compile/rollback", json={"compile_id": compile_id})
        assert rb.status_code == 200, rb.text
        rb_data = rb.json()
        assert "wiki/entities/PPWR法规.md" in rb_data["restored_pages"]
        assert len(rb_data["deleted_created_pages"]) == 1

        # Verify restored exact old body & deleted created summary & raw back to uncompiled
        restored_meta, restored_body = parse_frontmatter(ent_path.read_text(encoding="utf-8"))
        assert restored_body.strip() == old_long_body.strip()
        assert not (tmp_path / rb_data["deleted_created_pages"][0]).exists()
        raw_meta_after, _ = parse_frontmatter((tmp_path / raw_path).read_text(encoding="utf-8"))
        assert raw_meta_after.get("compiled") is False
    finally:
        settings.vault_dir = orig_vault


def test_compile_single_page_retry_and_isolation(tmp_path: Path):
    """v0.9.0: Single-page LLM failure retries once; persistent single-page failure is isolated without failing whole compile."""
    from unittest.mock import patch
    from app.services.compiler_service import compile_raw_source

    init_vault(tmp_path)
    raw_res = ingest_file_bytes(
        tmp_path,
        "retry_test.md",
        "## 合规要求\n欧盟要求 2027 年落实电池护照。\n".encode("utf-8"),
    )
    attempts = {"summary": 0, "broken": 0}

    async def flaky_write(**kwargs):
        prompt = kwargs.get("user_prompt", "")
        if "标题：电池护照摘要" in prompt:
            attempts["summary"] += 1
            if attempts["summary"] == 1:
                raise RuntimeError("transient gateway timeout")
            return "## 来源摘要\n欧盟要求 2027 年落实电池护照。"
        attempts["broken"] += 1
        raise RuntimeError("persistent model error")

    planned = [
        {"category": "summaries", "title": "电池护照摘要", "aliases": [], "status": "active", "contested": False, "focus": "摘要", "merge_target_path": ""},
        {"category": "concepts", "title": "故障测试页", "aliases": [], "status": "active", "contested": False, "focus": "测试失败隔离", "merge_target_path": ""},
    ]
    with patch("app.services.compiler_service.llm_client.chat_text", side_effect=flaky_write):
        res = asyncio.run(compile_raw_source(tmp_path, raw_res["raw_path"], planned_pages=planned))

    assert attempts["summary"] == 2  # Retried once and succeeded
    assert attempts["broken"] == 2   # Retried once then gracefully isolated
    assert len(res["written_pages"]) == 1 and res["written_pages"][0]["title"] == "电池护照摘要"
    assert len(res["failed_pages"]) == 1 and res["failed_pages"][0]["title"] == "故障测试页"


def test_v010_bilingual_parallel_query_stream_and_cache_isolation(tmp_path: Path):
    """v0.10.0: Bilingual query runs single retrieval + mirror translation streaming, merges citations, and isolates cache."""
    from app.core.guard import reset_runtime_guard_state

    orig_vault = settings.vault_dir
    orig_bi_mode = settings.query_bilingual_mode
    settings.vault_dir = str(tmp_path)
    settings.query_bilingual_mode = "mirror_translate"
    clear_query_cache()
    reset_runtime_guard_state()
    try:
        init_vault(tmp_path)
        raw_res = ingest_file_bytes(
            tmp_path,
            "PPWR_Bilingual.md",
            "## Article 12 标签义务\n欧盟包装法规 EU 2025/40 第12条要求 2028 年实施统一分类回收标签。\n".encode("utf-8"),
        )
        raw_path = raw_res["raw_path"]
        p1 = tmp_path / "wiki" / "entities" / "欧盟包装和包装废弃物法规（EU 2025-40）.md"
        p1.write_text(
            dump_frontmatter(
                {
                    "title": "欧盟包装和包装废弃物法规（EU 2025/40）",
                    "type": "entity",
                    "aliases": ["PPWR", "EU 2025/40"],
                    "status": "active",
                    "sources": [raw_path],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-12-01",
                },
                "EU 2025/40 第12条规定统一分类回收标签。",
            ),
            encoding="utf-8",
        )
        p2 = tmp_path / "wiki" / "concepts" / "包装分类标签义务.md"
        p2.write_text(
            dump_frontmatter(
                {
                    "title": "包装分类标签义务",
                    "type": "concept",
                    "aliases": ["Packaging Labeling"],
                    "status": "active",
                    "sources": [raw_path],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-12-01",
                },
                "2028 年起实施统一包装分类标签。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(tmp_path)
        asyncio.run(build_index(tmp_path, include_vectors=False))

        client = TestClient(app)

        async def fake_rewrite(**_kwargs):
            return {
                "normalized_intent": "PPWR 第12条包装标签要求",
                "search_queries": ["PPWR", "第12条", "包装分类标签"],
                "selected_titles": ["欧盟包装和包装废弃物法规（EU 2025/40）", "包装分类标签义务"],
            }

        captured_en_prompts: list[str] = []

        async def fake_chat_text(**kwargs):
            sys_p = kwargs.get("system_prompt", "")
            user_p = kwargs.get("user_prompt", "")
            if "translator" in sys_p.lower():
                captured_en_prompts.append(user_p)
                assert "[[CITE_1]]" in user_p and "[[CITE_2]]" in user_p
                return "## Core Conclusion\nUnder [[CITE_1]] and [[CITE_2]], harmonized labels apply from 2028."
            return "## 核心结论\n根据 [[欧盟包装和包装废弃物法规（EU 2025/40）]] 与 [[包装分类标签义务]]，2028 年起实施统一分类标签。"

        async def fake_stream(**kwargs):
            sys_p = kwargs.get("system_prompt", "")
            user_p = kwargs.get("user_prompt", "")
            if "translator" in sys_p.lower():
                # Intentionally split [[CITE_1]] across two chunks to verify stream buffer decoding!
                assert "[[CITE_1]]" in user_p
                for tok in ["## Core Conclusion\nHarmonized labels under [[CI", "TE_1]] & [[CITE_2]] from 2028."]:
                    await asyncio.sleep(0.005)
                    yield tok
            else:
                for tok in ["## 核心结论\n", "根据 [[欧盟包装和包装废弃物法规（EU 2025/40）]] 与 [[包装分类标签义务]]，2028 年起生效。"]:
                    await asyncio.sleep(0.005)
                    yield tok

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
             patch("app.services.query_service.llm_client.chat_text", side_effect=fake_chat_text), \
             patch("app.services.query_service.llm_client.chat_text_stream", side_effect=fake_stream):
            # 1) Single-language query first (populates ZH-only cache)
            r_mono = client.post("/api/query", json={"question": "PPWR 标签要求是什么？", "bilingual": False})
            assert r_mono.status_code == 200, r_mono.text
            d_mono = r_mono.json()
            assert d_mono["bilingual"] is False
            assert d_mono["answer_en"] == ""
            assert "核心结论" in d_mono["answer"]

            # 2) Same question in bilingual mode must NOT hit mono cache; translates authoritative ZH 1-to-1 with exact citations
            r_bi = client.post("/api/query", json={"question": "PPWR 标签要求是什么？", "bilingual": True})
            assert r_bi.status_code == 200, r_bi.text
            d_bi = r_bi.json()
            assert d_bi["bilingual"] is True
            assert d_bi["cached"] is False
            assert "核心结论" in d_bi["answer"]
            assert "Core Conclusion" in d_bi["answer_en"]
            assert "[[欧盟包装和包装废弃物法规（EU 2025/40）]]" in d_bi["answer_en"]
            assert "[[包装分类标签义务]]" in d_bi["answer_en"]
            assert "[[CITE_" not in d_bi["answer_en"]
            cited_titles = {p["title"] for p in d_bi["cited_pages"]}
            assert "欧盟包装和包装废弃物法规（EU 2025/40）" in cited_titles
            assert "包装分类标签义务" in cited_titles

            # 3) Bilingual SSE stream locks cited_pages before EN translation & decodes split [[CITE_1]] cleanly
            clear_query_cache()
            r_sse = client.post("/api/query/stream", json={"question": "PPWR 标签要求是什么？", "bilingual": True})
            assert r_sse.status_code == 200, r_sse.text
            langs_seen: set[str] = set()
            en_streamed = ""
            saw_translating_meta = False
            done_payload = None
            import json as _json
            for block in r_sse.text.strip().split("\n\n"):
                ev_name = ""
                data_str = ""
                for ln in block.splitlines():
                    if ln.startswith("event:"):
                        ev_name = ln[6:].strip()
                    elif ln.startswith("data:"):
                        data_str += ln[5:].strip()
                if ev_name == "meta":
                    mp = _json.loads(data_str)
                    if mp.get("phase") == "translating_en" and len(mp.get("cited_pages") or []) == 2:
                        saw_translating_meta = True
                elif ev_name == "delta":
                    dp = _json.loads(data_str)
                    langs_seen.add(dp.get("lang", ""))
                    if dp.get("lang") == "en":
                        en_streamed += dp.get("text", "")
                elif ev_name == "done":
                    done_payload = _json.loads(data_str)

            assert saw_translating_meta is True
            assert langs_seen == {"zh", "en"}
            assert "[[CITE_" not in en_streamed
            assert "[[欧盟包装和包装废弃物法规（EU 2025/40）]]" in en_streamed
            assert done_payload is not None and done_payload["bilingual"] is True
            assert "核心结论" in done_payload["answer"] and "Core Conclusion" in done_payload["answer_en"]

        # 4) Bilingual stream translation failure must NOT poison the 10-min hot cache
        clear_query_cache()
        from app.services.query_service import is_query_cached

        async def flaky_en_stream(**kwargs):
            sys_p = kwargs.get("system_prompt", "")
            if "translator" in sys_p.lower():
                raise RuntimeError("upstream EN rate limit")
            yield "## 核心结论\n中文流正常完成。"

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
             patch("app.services.query_service.llm_client.chat_text_stream", side_effect=flaky_en_stream):
            r_err = client.post("/api/query/stream", json={"question": "PPWR 标签要求是什么？", "bilingual": True})
            assert r_err.status_code == 200
            assert "中文流正常完成" in r_err.text
            assert "English translation failed" in r_err.text
            assert is_query_cached(tmp_path, "PPWR 标签要求是什么？", False, None, bilingual=True) is False
    finally:
        clear_query_cache()
        reset_runtime_guard_state()
        settings.vault_dir = orig_vault
        settings.query_bilingual_mode = orig_bi_mode


def test_v0103_bilingual_block_pipeline_interleaved_streaming_and_ordering(tmp_path: Path):
    """v0.10.3: Verify block-level pipeline streams ZH+EN concurrently, preserves intact GFM tables/code fences, enforces strict block order, and locks citations monotonically."""
    from app.core.guard import reset_runtime_guard_state
    from app.services.query_service import _MarkdownBlockSplitter, is_query_cached, stream_answer_query

    # 1) Unit test: _MarkdownBlockSplitter protects GFM tables, fenced code blocks, and attaches headings to body
    splitter = _MarkdownBlockSplitter(min_block_chars=80, max_block_chars=600)
    sample_md = (
        "## 核心结论\n\n"
        "根据欧盟包装法规要求，所有投放欧盟市场的包装均须在规定期限前完成统一的分类回收标识，并同步向主管机构留存合规技术文档与声明。\n\n"
        "## 合规义务明细\n\n"
        "| 义务编号 | 条款 | 要求 |\n"
        "| --- | --- | --- |\n"
        "| PPWR-OBL-012 | Art.12 | 统一分类回收标签 |\n"
        "| PPWR-OBL-013 | Art.12 | 回收桶配套图例 |\n\n"
        "```json\n"
        "{\n"
        "\n"
        "  \"article\": 12\n"
        "}\n"
        "```\n\n"
        "## 关联实操建议\n"
        "- 建议提前评估包装材料标签模具改造周期。\n"
    )
    blocks: list[tuple[str, str]] = []
    for i in range(0, len(sample_md), 17):
        blocks.extend(splitter.feed(sample_md[i : i + 17]))
    blocks.extend(splitter.flush())

    assert len(blocks) == 4, f"Expected 4 clean blocks (intro, table, code fence, advice), got {len(blocks)}: {blocks}"
    assert blocks[0][0].startswith("## 核心结论") and "分类回收标识" in blocks[0][0]
    assert "| PPWR-OBL-012 |" in blocks[1][0] and "| PPWR-OBL-013 |" in blocks[1][0]
    assert "```json" in blocks[2][0] and '"article": 12' in blocks[2][0] and blocks[2][0].rstrip().endswith("```")
    assert blocks[3][0].startswith("## 关联实操建议")

    # BUG-01 regression: prose line containing two [[RealTitle|Label]] links MUST NOT trigger false GFM table split
    splitter_pipe = _MarkdownBlockSplitter(min_block_chars=120)
    prose_pipe = (
        "## 核心结论\n\n"
        "根据 [[欧盟包装法规|PPWR]] 与 [[电池法规|Battery]]，生产商须在 2028 年前完成标签更新。\n"
        "同一段落第二句不应被误判为表格而拆开。\n"
    )
    pipe_blocks = splitter_pipe.feed(prose_pipe) + splitter_pipe.flush()
    assert len(pipe_blocks) == 1, f"False table split on [[Title|Label]] prose: {pipe_blocks}"

    # 2) End-to-end SSE pipeline test: true ZH/EN interleaving + out-of-order EN latency still emits strictly 0->1->2
    orig_vault = settings.vault_dir
    orig_bi_mode = settings.query_bilingual_mode
    settings.vault_dir = str(tmp_path)
    settings.query_bilingual_mode = "mirror_translate"
    clear_query_cache()
    reset_runtime_guard_state()
    try:
        init_vault(tmp_path)
        raw_res = ingest_file_bytes(
            tmp_path,
            "PPWR_Art12.md",
            "## Article 12\nEU 2025/40 第12条规定包装分类标签与回收桶图例要求。\n".encode("utf-8"),
        )
        raw_path = raw_res["raw_path"]
        p1 = tmp_path / "wiki" / "entities" / "欧盟包装和包装废弃物法规（EU 2025-40）.md"
        p1.write_text(
            dump_frontmatter(
                {
                    "title": "欧盟包装和包装废弃物法规（EU 2025/40）",
                    "type": "entity",
                    "aliases": ["PPWR", "EU 2025/40"],
                    "status": "active",
                    "sources": [raw_path],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-12-02",
                },
                "EU 2025/40 第12条核心要求。",
            ),
            encoding="utf-8",
        )
        p2 = tmp_path / "wiki" / "concepts" / "包装分类标签义务.md"
        p2.write_text(
            dump_frontmatter(
                {
                    "title": "包装分类标签义务",
                    "type": "concept",
                    "aliases": ["Packaging Labeling"],
                    "status": "active",
                    "sources": [raw_path],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-12-02",
                },
                "包装分类回收标签与回收容器配套标识明细。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(tmp_path)
        asyncio.run(build_index(tmp_path, include_vectors=False))

        async def fake_rewrite(**_kwargs):
            return {
                "normalized_intent": "PPWR 第12条义务",
                "search_queries": ["PPWR", "第12条", "包装分类标签"],
                "selected_titles": ["欧盟包装和包装废弃物法规（EU 2025/40）", "包装分类标签义务"],
            }

        zh_block_0 = (
            "## 核心结论\n\n"
            "根据 [[欧盟包装和包装废弃物法规（EU 2025/40）]] 第12条，所有投放欧盟市场的包装均须在 2028 年起加贴统一协调的分类回收标签，"
            "并在技术文件中完整留存材料构成说明与合格评定记录，以确保消费者与回收商准确识别分类规则。\n\n"
        )
        zh_block_1 = (
            "## 合规义务明细\n\n"
            "| 编号 | 条款 | 义务要点 | 依据 |\n"
            "| --- | --- | --- | --- |\n"
            "| PPWR-OBL-012 | Art.12 | 统一分类回收标签 | [[包装分类标签义务]] |\n"
            "| PPWR-OBL-013 | Art.12 | 垃圾桶配套图例 | [[包装分类标签义务]] |\n\n"
        )
        zh_block_2 = (
            "## 关联实操建议\n"
            "- 建议提前盘点现有 SKU 包装版面并对接 [[欧盟包装和包装废弃物法规（EU 2025/40）]] 与 [[包装分类标签义务]] 的最新实施细则。"
        )

        captured_table_prompts: list[str] = []

        async def fake_pipelined_stream(**kwargs):
            sys_p = kwargs.get("system_prompt", "")
            user_p = kwargs.get("user_prompt", "")
            if "translator" in sys_p.lower():
                if "block #1" in user_p:
                    # Block 1 deliberately slower than Block 2 to prove strict output ordering!
                    assert "[[CITE_1]]" in user_p
                    await asyncio.sleep(0.08)
                    yield "\n## Core Conclusion\n\nUnder [[CI"
                    await asyncio.sleep(0.02)
                    yield "TE_1]] Article 12, harmonized sorting labels apply from 2028.\n\n"
                elif "block #2" in user_p:
                    # Entire GFM table must arrive in a single prompt intact!
                    captured_table_prompts.append(user_p)
                    assert "| PPWR-OBL-012 |" in user_p and "| PPWR-OBL-013 |" in user_p
                    assert "[[CITE_2]]" in user_p
                    await asyncio.sleep(0.01)  # Faster than Block 1!
                    yield (
                        "## Compliance Obligations\n\n"
                        "| ID | Article | Obligation | Source |\n"
                        "| --- | --- | --- | --- |\n"
                        "| PPWR-OBL-012 | Art.12 | Harmonized sorting label | [[CITE_2]] |\n"
                        "| PPWR-OBL-013 | Art.12 | Waste receptacle pictogram | [[CITE_2]] |"
                    )
                else:
                    assert "[[CITE_1]]" in user_p and "[[CITE_2]]" in user_p
                    await asyncio.sleep(0.01)
                    yield "## Practical Recommendations\n- Audit SKU packaging against [[CITE_1]] and [[CITE_2]]."
            else:
                # Stream ZH across 3 blocks with pauses so Block 0 EN starts BEFORE ZH finishes!
                for part in [zh_block_0[:60], zh_block_0[60:]]:
                    await asyncio.sleep(0.01)
                    yield part
                # Give EN Block 0 time to start emitting while ZH is still generating Block 1 & 2
                await asyncio.sleep(0.14)
                for part in [zh_block_1[:70], zh_block_1[70:]]:
                    await asyncio.sleep(0.01)
                    yield part
                await asyncio.sleep(0.04)
                yield zh_block_2

        async def _collect_events():
            events = []
            async for ev, payload in stream_answer_query(
                tmp_path, "PPWR 第12条对应哪些合规义务？", include_repealed=False, bilingual=True
            ):
                events.append((ev, payload))
            return events

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
             patch("app.services.query_service.llm_client.chat_text_stream", side_effect=fake_pipelined_stream):
            events = asyncio.run(_collect_events())

        delta_seq = [p["lang"] for ev, p in events if ev == "delta"]
        first_en_idx = delta_seq.index("en")
        last_zh_idx = len(delta_seq) - 1 - delta_seq[::-1].index("zh")
        assert first_en_idx < last_zh_idx, (
            f"Expected true concurrent ZH+EN interleaving (first EN delta at {first_en_idx} < last ZH delta at {last_zh_idx}), "
            f"got sequence: {delta_seq}"
        )

        # Verify intact table sent in single translation block
        assert len(captured_table_prompts) == 1

        # Verify incremental streaming_bilingual meta never overwrote live answer and citations grew monotonically
        streaming_metas = [p for ev, p in events if ev == "meta" and p.get("phase") == "streaming_bilingual"]
        translating_metas = [p for ev, p in events if ev == "meta" and p.get("phase") == "translating_en"]
        assert len(streaming_metas) >= 2
        assert len(translating_metas) == 1
        for sm in streaming_metas:
            assert "answer" not in sm and "answer_en" not in sm
        first_meta_titles = [c["title"] for c in streaming_metas[0]["cited_pages"]]
        second_meta_titles = [c["title"] for c in streaming_metas[1]["cited_pages"]]
        final_meta_titles = [c["title"] for c in translating_metas[0]["cited_pages"]]
        assert first_meta_titles == ["欧盟包装和包装废弃物法规（EU 2025/40）"]
        assert second_meta_titles == ["欧盟包装和包装废弃物法规（EU 2025/40）", "包装分类标签义务"]
        assert final_meta_titles == second_meta_titles

        # Verify strict output order (Block 1 -> Block 2 -> Block 3) and zero raw [[CITE_N]] tokens
        en_streamed = "".join(p["text"] for ev, p in events if ev == "delta" and p.get("lang") == "en")
        assert "[[CITE_" not in en_streamed
        pos_b1 = en_streamed.index("## Core Conclusion")
        pos_b2 = en_streamed.index("## Compliance Obligations")
        pos_b3 = en_streamed.index("## Practical Recommendations")
        assert pos_b1 < pos_b2 < pos_b3
        assert "| PPWR-OBL-012 | Art.12 | Harmonized sorting label | [[包装分类标签义务]] |" in en_streamed
        assert "[[欧盟包装和包装废弃物法规（EU 2025/40）]]" in en_streamed

        done_payload = next(p for ev, p in events if ev == "done")
        assert done_payload["answer_en"] == en_streamed
        assert is_query_cached(tmp_path, "PPWR 第12条对应哪些合规义务？", False, None, bilingual=True) is True

        # 3) Partial block failure: Block 3 fails while Blocks 1 & 2 succeed -> ZH intact, EN notes failure, cache skipped
        clear_query_cache()

        async def partial_fail_stream(**kwargs):
            sys_p = kwargs.get("system_prompt", "")
            user_p = kwargs.get("user_prompt", "")
            if "translator" in sys_p.lower():
                if "block #3" in user_p:
                    raise RuntimeError("section 3 timeout")
                yield "Translated block ok."
            else:
                yield zh_block_0
                yield zh_block_1
                yield zh_block_2

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
             patch("app.services.query_service.llm_client.chat_text_stream", side_effect=partial_fail_stream):
            err_events = asyncio.run(_collect_events())

        err_done = next(p for ev, p in err_events if ev == "done")
        assert "核心结论" in err_done["answer"] and "关联实操建议" in err_done["answer"]
        assert "Translated block ok." in err_done["answer_en"]
        assert "English translation failed for section 3" in err_done["answer_en"]
        assert is_query_cached(tmp_path, "PPWR 第12条对应哪些合规义务？", False, None, bilingual=True) is False
    finally:
        clear_query_cache()
        reset_runtime_guard_state()
        settings.vault_dir = orig_vault
        settings.query_bilingual_mode = orig_bi_mode


def test_v0110_usage_audit_monitoring_security_and_csv_export(tmp_path: Path, monkeypatch):
    """v0.11.0: Verify multi-user search/download/admin audit JSONL, IP & Vue2 userLabel decoding, 403/401 protection, CSV formula safety, and retention pruning."""
    from datetime import date as _date
    from app.core.guard import reset_runtime_guard_state
    from app.services.audit_service import prune_expired_audit_logs, reset_audit_runtime_state

    orig_vault = settings.vault_dir
    orig_rate_min = settings.rate_limit_query_per_min
    orig_audit_enabled = settings.audit_log_enabled
    orig_retention = settings.audit_retention_days

    settings.vault_dir = str(tmp_path)
    settings.rate_limit_query_per_min = 1
    settings.audit_log_enabled = True
    settings.audit_retention_days = 90
    monkeypatch.setenv("ADMIN_PASSWORD", "audit-secret-99")
    clear_query_cache()
    reset_runtime_guard_state()
    reset_audit_runtime_state()

    try:
        init_vault(tmp_path)
        raw_res = ingest_file_bytes(
            tmp_path,
            "Audit_PPWR.txt",
            "EU 2025/40 PPWR 第12条要求包装分类回收标签。".encode("utf-8"),
        )
        raw_path = raw_res["raw_path"]
        ext_path = raw_res["external_path"]
        wp = tmp_path / "wiki" / "entities" / "PPWR 包装法规.md"
        wp.write_text(
            dump_frontmatter(
                {
                    "title": "PPWR 包装法规",
                    "type": "entity",
                    "aliases": ["PPWR", "EU 2025/40"],
                    "status": "active",
                    "sources": [raw_path],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-12-02",
                },
                "PPWR 第12条规定统一分类回收标签。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(tmp_path)
        asyncio.run(build_index(tmp_path, include_vectors=False))

        client = TestClient(app)

        async def fake_rewrite(**kwargs):
            up = kwargs.get("user_prompt", "")
            if "火星漫游者" in up:
                return {"normalized_intent": "火星漫游者飞行许可证", "search_queries": ["火星漫游者飞行许可证xyz999"], "selected_titles": []}
            return {"normalized_intent": "PPWR 第12条", "search_queries": ["PPWR", "第12条"], "selected_titles": ["PPWR 包装法规"]}

        async def fake_stream(**kwargs):
            sys_p = kwargs.get("system_prompt", "")
            if "translator" in sys_p.lower():
                yield "Under [[CITE_1]], harmonized labels are required."
            else:
                yield "根据 [[PPWR 包装法规]]，需实施统一分类标签。"

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
             patch("app.services.query_service.llm_client.chat_text_stream", side_effect=fake_stream):
            # 1) User A via Vue 2 embed (URL-encoded UTF-8 userLabel): miss + cache hit + raw download
            hdr_a = {
                "X-Forwarded-For": "10.20.30.40",
                "X-RegWiki-Source": "vue2_embed",
                "X-RegWiki-User": "%E5%BC%A0%E4%B8%89-QA",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36",
            }
            r1 = client.post("/api/query/stream", json={"question": "PPWR 第12条是什么？", "bilingual": True}, headers=hdr_a)
            assert r1.status_code == 200
            r1_cached = client.post("/api/query/stream", json={"question": "PPWR 第12条是什么？", "bilingual": True}, headers=hdr_a)
            assert r1_cached.status_code == 200

            r_dl = client.get(f"/api/raw-download?path={ext_path}", headers=hdr_a)
            assert r_dl.status_code == 200

            # 2) User B asks unindexed question with Excel formula prefix -> empty_hit
            hdr_b = {"X-Forwarded-For": "10.20.30.99", "X-RegWiki-Source": "portal"}
            r_empty = client.post(
                "/api/query/stream",
                json={"question": "=CMD('whoami') 火星漫游者飞行许可证xyz999", "bilingual": False},
                headers=hdr_b,
            )
            assert r_empty.status_code == 200

            # 3) User C triggers per-minute rate limit (limit=1) -> 429 audited as rate_limited
            hdr_c = {"X-Forwarded-For": "10.20.30.88", "X-RegWiki-Source": "portal"}
            r_c1 = client.post("/api/query/stream", json={"question": "PPWR 标签生效时间？"}, headers=hdr_c)
            assert r_c1.status_code == 200
            r_c2 = client.post("/api/query/stream", json={"question": "PPWR 另一个新问题？"}, headers=hdr_c)
            assert r_c2.status_code == 429

        # 4) Admin login failure + success (verify plaintext passwords NEVER logged!)
        r_bad = client.post("/api/auth/login", json={"password": "wrong-pass-123"}, headers={"X-Forwarded-For": "10.20.30.77"})
        assert r_bad.status_code == 401
        r_ok = client.post("/api/auth/login", json={"password": "audit-secret-99"}, headers={"X-Forwarded-For": "10.20.30.1"})
        assert r_ok.status_code == 200
        admin_token = r_ok.json()["token"]
        admin_hdr = {"X-Admin-Token": admin_token}

        # 5) Security: .audit/ and .index/ blocked via /api/file (403); /api/audit/* blocked without admin token (401)
        today_str = _date.today().isoformat()
        assert client.get(f"/api/file?path=.audit/events-{today_str}.jsonl").status_code == 403
        assert client.get("/api/file?path=.index/usage_daily.json").status_code == 403
        assert client.get("/api/audit/summary").status_code == 401
        assert client.get("/api/audit/events").status_code == 401
        assert client.get("/api/audit/export").status_code == 401

        raw_jsonl = (tmp_path / ".audit" / f"events-{today_str}.jsonl").read_text(encoding="utf-8")
        assert "audit-secret-99" not in raw_jsonl
        assert "wrong-pass-123" not in raw_jsonl

        # 6) Verify summary aggregation, decoded Chinese userLabel, empty_hit blind-spot detection, and CSV formula protection
        sum_res = client.get("/api/audit/summary?days=7", headers=admin_hdr)
        assert sum_res.status_code == 200, sum_res.text
        sd = sum_res.json()
        kpis = sd["kpis"]
        assert kpis["total_queries"] == 5
        assert kpis["ok_queries"] == 3
        assert kpis["cached_queries"] == 1
        assert kpis["bilingual_queries"] == 2
        assert kpis["empty_hit_queries"] == 1
        assert kpis["rate_limited_queries"] == 1
        assert kpis["total_downloads"] == 1
        assert kpis["admin_login_fails"] == 1
        assert kpis["unique_ips"] >= 3
        assert sd["by_source"].get("vue2_embed") == 2

        ip_a = next((x for x in sd["top_ips"] if x["client_ip"] == "10.20.30.40"), None)
        assert ip_a is not None
        assert "张三-QA" in ip_a["user_labels"]
        assert ip_a["queries"] == 2 and ip_a["downloads"] == 1

        assert any("火星漫游者飞行许可证xyz999" in q["question"] for q in sd["empty_hit_questions"])

        ev_res = client.get("/api/audit/events?days=7&status=empty_hit", headers=admin_hdr)
        assert ev_res.status_code == 200
        assert ev_res.json()["total"] == 1
        assert ev_res.json()["items"][0]["client_ip"] == "10.20.30.99"

        # BUG-02 regression: status='error' filter MUST include admin_login 'failed' events
        err_ev = client.get("/api/audit/events?days=7&event_type=admin_action&status=error", headers=admin_hdr)
        assert err_ev.status_code == 200
        assert err_ev.json()["total"] == 1
        assert err_ev.json()["items"][0]["client_ip"] == "10.20.30.77"

        # BUG-04 regression: tied-count top_questions MUST order most-recent first (not oldest first)
        top_qs_single = [q["question"] for q in sd["top_questions"] if q["count"] == 1]
        assert top_qs_single[0] == "PPWR 另一个新问题？" or top_qs_single[0] == "PPWR 标签生效时间？"

        csv_res = client.get("/api/audit/export?days=7", headers=admin_hdr)
        assert csv_res.status_code == 200
        csv_text = csv_res.content.decode("utf-8-sig")
        assert "客户端IP" in csv_text
        assert "张三-QA" in csv_text
        assert "'=CMD('whoami')" in csv_text  # Formula injection neutralized!

        # 7) Retention pruning removes expired files while preserving today's file
        old_file = tmp_path / ".audit" / "events-2020-01-01.jsonl"
        old_file.write_text('{"ts":"2020-01-01T00:00:00","event_type":"query"}\n', encoding="utf-8")
        pruned = prune_expired_audit_logs(tmp_path, retention_days=90)
        assert pruned == 1
        assert not old_file.exists()
        assert (tmp_path / ".audit" / f"events-{today_str}.jsonl").exists()
    finally:
        clear_query_cache()
        reset_runtime_guard_state()
        reset_audit_runtime_state()
        settings.vault_dir = orig_vault
        settings.rate_limit_query_per_min = orig_rate_min
        settings.audit_log_enabled = orig_audit_enabled
        settings.audit_retention_days = orig_retention


def test_v0120_knowledge_writeback_guardrails_alias_and_stale_lint(tmp_path: Path, monkeypatch):
    """v0.12.0: Verify LLMWiki controlled write-back guardrails (auth, sourceless reject, grounding check, snapshot rollback, zero-LLM alias boost, and stale-source lint)."""
    from app.core.guard import reset_runtime_guard_state
    from app.services.audit_service import reset_audit_runtime_state
    from app.services.indexer_service import hybrid_search
    from app.services.linter_service import run_structural_lint

    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    monkeypatch.setenv("ADMIN_PASSWORD", "wb-admin-pass")
    clear_query_cache()
    reset_runtime_guard_state()
    reset_audit_runtime_state()

    try:
        init_vault(tmp_path)
        raw_res = ingest_file_bytes(
            tmp_path,
            "PPWR_WB_v1.txt",
            "EU 2025/40 Art.12 规定所有包装须于 2028 年起实施统一分类回收标签。".encode("utf-8"),
        )
        raw_path = raw_res["raw_path"]
        entity_rel = "wiki/entities/PPWR 包装法规.md"
        entity_abs = tmp_path / entity_rel
        orig_entity_body = "欧盟包装法规 EU 2025/40 第12条要求 2028 年实施统一分类回收标签。"
        entity_abs.write_text(
            dump_frontmatter(
                {
                    "title": "PPWR 包装法规",
                    "type": "entity",
                    "aliases": ["PPWR", "EU 2025/40"],
                    "status": "active",
                    "sources": [raw_path],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-12-01",
                },
                orig_entity_body,
            ),
            encoding="utf-8",
        )
        rebuild_index_md(tmp_path)
        asyncio.run(build_index(tmp_path, include_vectors=False))

        client = TestClient(app)

        # 1) All 3 writeback endpoints require admin auth when ADMIN_PASSWORD is set
        assert client.post("/api/wiki/writeback/draft", json={"question": "q", "answer_md": "a"}).status_code == 401
        assert client.post(
            "/api/wiki/writeback/commit",
            json={"title": "t", "category": "syntheses", "body_md": "b", "sources": [raw_path]},
        ).status_code == 401
        assert client.post(
            "/api/wiki/writeback/alias",
            json={"page_path": entity_rel, "aliases": ["欧包法"]},
        ).status_code == 401

        login = client.post("/api/auth/login", json={"password": "wb-admin-pass"})
        assert login.status_code == 200
        hdr = {"X-Admin-Token": login.json()["token"]}

        # 2) Guardrail #1: Sourceless / empty-hit answers MUST be rejected (400)
        r_no_src = client.post(
            "/api/wiki/writeback/draft",
            json={"question": "未收录问题", "answer_md": "知识库暂未收录该依据。", "cited_paths": []},
            headers=hdr,
        )
        assert r_no_src.status_code == 400 and "禁止沉淀回补" in r_no_src.json()["detail"]

        r_bad_commit = client.post(
            "/api/wiki/writeback/commit",
            json={"title": "无源专题", "category": "syntheses", "body_md": "测试", "sources": ["raw/does-not-exist.md"]},
            headers=hdr,
        )
        assert r_bad_commit.status_code == 400

        # 3) Channel B: Zero-LLM colloquial alias writeback boosts BM25 immediately without touching body!
        r_alias = client.post(
            "/api/wiki/writeback/alias",
            json={"page_path": entity_rel, "aliases": ["欧包法", "包装回收绿标"]},
            headers=hdr,
        )
        assert r_alias.status_code == 200, r_alias.text
        ad = r_alias.json()
        assert ad["saved"] is True
        assert ad["added_aliases"] == ["欧包法", "包装回收绿标"]
        _, body_after_alias = parse_frontmatter(entity_abs.read_text(encoding="utf-8"))
        assert body_after_alias.strip() == orig_entity_body

        hits_alias = asyncio.run(hybrid_search(tmp_path, ["欧包法"], top_k=3))
        assert hits_alias and hits_alias[0]["title"] == "PPWR 包装法规"

        # 4) Channel A: Draft inherits raw/ sources & runs deterministic grounding check (catches fabricated year 2035!)
        async def fake_draft_json(**_kwargs):
            return {
                "title": "出口欧盟包装标签实操自查指南",
                "aliases": ["欧盟包装自查清单", "出口包装标签核对"],
                "subtype": "guide",
                "summary_note": "沉淀出口欧盟包装分类回收标签自查要点",
                "body_md": (
                    "## 自查要点\n"
                    "- 依据 [[PPWR 包装法规]] Art.12，2028 年起实施统一分类回收标签。\n"
                    "- 假想未核验年份：2035 年全面免检。\n"
                ),
            }

        with patch("app.services.writeback_service.llm_client.chat_json", side_effect=fake_draft_json):
            r_draft = client.post(
                "/api/wiki/writeback/draft",
                json={
                    "question": "出口欧盟包装标签怎么自查？",
                    "answer_md": "根据 [[PPWR 包装法规]] Art.12，2028 年起实施统一分类回收标签。",
                    "cited_paths": [entity_rel],
                    "target_category": "syntheses",
                },
                headers=hdr,
            )
        assert r_draft.status_code == 200, r_draft.text
        dd = r_draft.json()
        assert dd["sources"] == [raw_path]
        assert dd["grounding"]["verified_count"] >= 2  # Art.12 and 2028 verified
        unverified_vals = [x["value"] for x in dd["grounding"]["unverified_items"]]
        assert "2035" in unverified_vals

        # 5) Commit reviewed page -> origin=query_writeback, snapshot created, immediately searchable
        clean_body = "## 自查要点\n- 依据 [[PPWR 包装法规]] Art.12，2028 年起实施统一分类回收标签。"
        r_commit = client.post(
            "/api/wiki/writeback/commit",
            json={
                "title": dd["title"],
                "category": "syntheses",
                "body_md": clean_body,
                "sources": dd["sources"],
                "aliases": dd["aliases"],
                "subtype": "guide",
                "derived_from_pages": dd["derived_from_pages"],
                "question": "出口欧盟包装标签怎么自查？",
                "sync_vectors": False,
            },
            headers=hdr,
        )
        assert r_commit.status_code == 200, r_commit.text
        cd = r_commit.json()
        assert cd["saved"] is True and cd["action"] == "created"
        assert cd["grounding"]["unverified_count"] == 0
        syn_path = cd["path"]
        syn_meta, _ = parse_frontmatter((tmp_path / syn_path).read_text(encoding="utf-8"))
        assert syn_meta.get("origin") == "query_writeback"
        assert syn_meta.get("sources") == [raw_path]

        hits_syn = asyncio.run(hybrid_search(tmp_path, ["欧盟包装自查清单"], top_k=3))
        assert any(h["path"] == syn_path for h in hits_syn)

        # 6) Guardrail #3: When underlying raw/ is superseded, structural lint flags stale_writeback_source!
        raw_abs = tmp_path / raw_path
        rm, rb = parse_frontmatter(raw_abs.read_text(encoding="utf-8"))
        rm["version_status"] = "superseded"
        rm["superseded_by"] = "raw/20261202-ppwr-v2.md"
        raw_abs.write_text(dump_frontmatter(rm, rb), encoding="utf-8")

        lint_res = run_structural_lint(tmp_path)
        stale_issues = [i for i in lint_res["issues"] if i["kind"] == "stale_writeback_source" and i["page"] == syn_path]
        assert len(stale_issues) == 1

        # 7) Guardrail #4: Snapshot rollback atomically removes newly filed synthesis page without deleting raw/!
        r_rb = client.post("/api/compile/rollback", json={"compile_id": cd["snapshot_id"]}, headers=hdr)
        assert r_rb.status_code == 200, r_rb.text
        assert not (tmp_path / syn_path).exists()
        assert raw_abs.exists()

        # 8) BUG-05 regression: 3 same-day non-merge commits with identical title MUST create 3 distinct files (no silent overwrite)
        created_paths: list[str] = []
        for idx in range(3):
            r_dup_wb = client.post(
                "/api/wiki/writeback/commit",
                json={
                    "title": "同日重名防覆盖测试",
                    "category": "syntheses",
                    "body_md": f"第 {idx + 1} 份独立专题，依据 [[PPWR 包装法规]]。",
                    "sources": [raw_path],
                    "sync_vectors": False,
                },
                headers=hdr,
            )
            assert r_dup_wb.status_code == 200, r_dup_wb.text
            created_paths.append(r_dup_wb.json()["path"])
        assert len(set(created_paths)) == 3
    finally:
        clear_query_cache()
        reset_runtime_guard_state()
        reset_audit_runtime_state()
        settings.vault_dir = orig_vault


def test_v0121_external_scan_fixes_supersede_env_regex_and_cold_cache(tmp_path: Path):
    """v0.12.1: Verify P1-1 stale-wiki bypass on supersede, P2-5 .env preservation, P2-6 _v1/_v2 regex + negative sample, and P2-8 <250ms cold-start scan on 200 raw + 800 wiki."""
    import io as _io
    import time as _time
    import openpyxl as _openpyxl
    from app.core.guard import reset_runtime_guard_state
    from app.repositories.vault_repo import clear_vault_meta_caches, list_wiki_pages
    from app.services.raw_service import list_raw_catalog
    from app.services.version_service import apply_raw_supersede, detect_supersede_candidates
    from app.services.wiki_service import _persist_env_updates_in_place

    orig_vault = settings.vault_dir
    orig_max_q = settings.max_question_chars
    settings.vault_dir = str(tmp_path)
    clear_query_cache()
    clear_vault_meta_caches()
    reset_runtime_guard_state()

    def _make_xlsx(sheet_name: str, val: str) -> bytes:
        wb = _openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_name
        ws.append(["项目", "抽检数量"])
        ws.append(["包装抽检", val])
        buf = _io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    try:
        init_vault(tmp_path)

        # --- 1) P2-6: _v1.xlsx vs _v2.xlsx detection + negative sample (same sheet, different regulation) ---
        v1_bytes = _make_xlsx("抽检清单", "应抽检 17 件")
        v2_bytes = _make_xlsx("抽检清单", "应抽检 23 件")
        raw_v1 = ingest_file_bytes(tmp_path, "包装抽检规程_v1.xlsx", v1_bytes)
        det_v2 = detect_supersede_candidates(tmp_path, "包装抽检规程_v2.xlsx", v2_bytes)
        assert det_v2["recommended_replace"] is not None, f"Expected _v1 match for _v2, got: {det_v2}"
        assert det_v2["recommended_replace"]["raw_path"] == raw_v1["raw_path"]

        # Negative sample: same Excel sheet name '抽检清单', completely different regulation -> MUST NOT false-match!
        other_bytes = _make_xlsx("抽检清单", "美国 TSCA 化学物质清单")
        det_other = detect_supersede_candidates(tmp_path, "美国TSCA化学品台账_v1.xlsx", other_bytes)
        assert det_other["recommended_replace"] is None and len(det_other["candidates"]) == 0

        # --- 2) P1-1: Supersede v1 (17 件) with v2 (23 件); before recompile, query MUST NOT feed stale 17 件 wiki body ---
        wiki_p = tmp_path / "wiki" / "entities" / "包装抽检规程.md"
        wiki_p.write_text(
            dump_frontmatter(
                {
                    "title": "包装抽检规程",
                    "type": "entity",
                    "aliases": ["抽检规程", "抽检数量"],
                    "status": "active",
                    "sources": [raw_v1["raw_path"]],
                    "confidence": "medium",
                    "contested": False,
                    "updated": "2026-12-01",
                },
                "根据最新包装抽检规程，每批应抽检 17 件样品。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(tmp_path)
        asyncio.run(build_index(tmp_path, include_vectors=False))

        raw_v2 = ingest_file_bytes(tmp_path, "包装抽检规程_v2.xlsx", v2_bytes)
        apply_raw_supersede(tmp_path, raw_v2["raw_path"], raw_v1["raw_path"])

        stale_meta, _ = parse_frontmatter(wiki_p.read_text(encoding="utf-8"))
        assert stale_meta.get("stale_source_updated") is True
        light_pages = list_wiki_pages(tmp_path, include_body=False)
        stale_light = [p for p in light_pages if p["title"] == "包装抽检规程"]
        assert stale_light and stale_light[0].get("stale_source_updated") is True
        assert stale_light[0].get("stale_replaced_by") == raw_v2["raw_path"]

        captured_prompts: list[str] = []

        async def fake_rw(**_kwargs):
            return {
                "normalized_intent": "按最新资料应抽检几件",
                "search_queries": ["抽检规程", "抽检数量", "最新资料"],
                "selected_titles": ["包装抽检规程"],
            }

        async def fake_ans(**kwargs):
            captured_prompts.append(kwargs.get("user_prompt", ""))
            return "按最新现行原件，每批应抽检 23 件。"

        client = TestClient(app)
        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rw), \
             patch("app.services.query_service.llm_client.chat_text", side_effect=fake_ans):
            r_q = client.post("/api/query", json={"question": "按最新资料应抽检几件？"})
            assert r_q.status_code == 200, r_q.text
            assert captured_prompts
            assert "23 件" in captured_prompts[0]
            assert "17 件" not in captured_prompts[0]
            assert any(h["raw_path"] == raw_v2["raw_path"] for h in r_q.json()["raw_drilldown"]["hits"])

        # --- 3) P2-5: In-place .env update preserves FRONTEND_DIST_DIR & custom lines ---
        custom_env = tmp_path / "custom.env"
        custom_env.write_text(
            "# custom deploy note\n"
            "APP_MODE=prod\n"
            "FRONTEND_DIST_DIR=D:/custom/frontend/dist\n"
            "MAX_QUESTION_CHARS=500\n"
            "CUSTOM_OPS_FLAG=keep_me\n",
            encoding="utf-8",
        )
        _persist_env_updates_in_place(custom_env, {"MAX_QUESTION_CHARS": "320"})
        env_after = custom_env.read_text(encoding="utf-8")
        assert "FRONTEND_DIST_DIR=D:/custom/frontend/dist" in env_after
        assert "CUSTOM_OPS_FLAG=keep_me" in env_after
        assert "# custom deploy note" in env_after
        assert "MAX_QUESTION_CHARS=320" in env_after

        # --- 4) P2-8: Cold-start (cleared in-memory cache) catalog scan on 200 raw + 800 wiki < 250ms ---
        scale_vault = tmp_path / "scale_cold"
        init_vault(scale_vault)
        for i in range(200):
            (scale_vault / "raw" / f"20261203-reg-{i:03d}.md").write_text(
                dump_frontmatter(
                    {
                        "slug": f"20261203-reg-{i:03d}",
                        "title": f"法规原件 {i:03d}",
                        "file_type": "pdf",
                        "original_filename": f"reg-{i:03d}.pdf",
                        "external_path": f"raw/files/reg-{i:03d}.pdf",
                        "ingested_at": "2026-12-03 10:00:00",
                        "compiled": True,
                    },
                    f"第 {i} 份原件正文内容。",
                ),
                encoding="utf-8",
            )
        cats = ["summaries", "entities", "concepts", "comparisons", "syntheses"]
        for j in range(800):
            cat = cats[j % len(cats)]
            (scale_vault / "wiki" / cat / f"p_{j:03d}.md").write_text(
                dump_frontmatter(
                    {
                        "title": f"条目_{j:03d}",
                        "type": cat[:-1] if cat != "summaries" else "summary",
                        "aliases": [f"别名_{j:03d}"],
                        "status": "active",
                        "sources": [f"raw/20261203-reg-{j % 200:03d}.md"],
                        "confidence": "medium",
                        "contested": False,
                        "updated": "2026-12-03",
                    },
                    f"百科正文 {j}。",
                ),
                encoding="utf-8",
            )

        # Warm OS filesystem dentry once (simulates an existing vault on disk rather than files created 1ms ago)
        for _md in scale_vault.rglob("*.md"):
            _md.read_bytes()

        # Prime check 1: ZERO-index cold scan (no meta_cache.json on disk at all!) must ALSO be < 250ms!
        meta_cache_path = scale_vault / ".index" / "meta_cache.json"
        zero_cache_times_ms: list[float] = []
        for _ in range(3):
            clear_vault_meta_caches()
            meta_cache_path.unlink(missing_ok=True)
            t0 = _time.perf_counter()
            cat_res = list_raw_catalog(scale_vault)
            wiki_res = list_wiki_pages(scale_vault, include_body=False)
            dt = (_time.perf_counter() - t0) * 1000
            assert len(cat_res) == 200 and len(wiki_res) == 800
            zero_cache_times_ms.append(dt)
        assert min(zero_cache_times_ms) < 250.0 and sorted(zero_cache_times_ms)[1] < 280.0, (
            f"Zero-cache cold-start scan exceeded budget: {zero_cache_times_ms}"
        )
        assert meta_cache_path.exists()

        # Prime check 2: Warm-index cold-process scan (meta_cache.json present, in-memory wiped) must be < 100ms!
        cold_times_ms: list[float] = []
        for _ in range(3):
            clear_vault_meta_caches()
            t0 = _time.perf_counter()
            cat_res = list_raw_catalog(scale_vault)
            wiki_res = list_wiki_pages(scale_vault, include_body=False)
            dt = (_time.perf_counter() - t0) * 1000
            assert len(cat_res) == 200 and len(wiki_res) == 800
            cold_times_ms.append(dt)
        assert max(cold_times_ms) < 100.0, f"Warm-index cold-start scan exceeded 100ms: {cold_times_ms}"

        # Verify file modification invalidates disk meta_cache cleanly (zero stale read!)
        mod_file = scale_vault / "wiki" / "entities" / "p_001.md"
        mod_file.write_text(
            mod_file.read_text(encoding="utf-8").replace("条目_001", "已更新冷缓存条目_001"),
            encoding="utf-8",
        )
        clear_vault_meta_caches()
        refreshed = {p["title"] for p in list_wiki_pages(scale_vault, include_body=False)}
        assert "已更新冷缓存条目_001" in refreshed
    finally:
        clear_query_cache()
        clear_vault_meta_caches()
        reset_runtime_guard_state()
        settings.vault_dir = orig_vault
        settings.max_question_chars = orig_max_q


def test_v0121_model_switch_vector_rebuild_and_query_cache_clear(tmp_path: Path, monkeypatch):
    """Verify switching embedding_model triggers clean vector invalidation/rebuild and changing llm_model clears query cache."""
    import json as _json
    import numpy as _np
    from app.clients.ark_client import embedding_client
    from app.schemas.api import ConfigUpdateRequest
    from app.services.indexer_service import build_index, get_index_sync_stats, hybrid_search
    from app.services.query_service import _QUERY_CACHE, clear_query_cache
    from app.services.wiki_service import update_non_secret_config
    from app.repositories.vault_repo import dump_frontmatter, list_wiki_pages, rebuild_index_md

    orig_vault = settings.vault_dir
    orig_llm_model = settings.llm_model
    orig_emb_model = settings.embedding_model
    orig_emb_url = settings.embedding_base_url

    vault_dir = tmp_path / "model_switch_vault"
    init_vault(vault_dir)
    settings.vault_dir = str(vault_dir)

    # Isolate .env writes to tmp_path so workspace backend/.env is never touched
    fake_env = tmp_path / "test.env"
    fake_env.write_text("APP_MODE=prod\nLLM_MODEL=old-llm\nEMBEDDING_MODEL=emb-model-a\n", encoding="utf-8")
    monkeypatch.setattr(type(settings), "env_file_path", property(lambda self: fake_env))

    try:
        for i in range(2):
            (vault_dir / "wiki" / "entities" / f"doc_{i}.md").write_text(
                dump_frontmatter(
                    {
                        "title": f"法规条目{i}",
                        "type": "entity",
                        "aliases": [f"别名{i}"],
                        "status": "active",
                        "sources": [],
                        "confidence": "medium",
                        "contested": False,
                        "updated": "2026-12-03",
                    },
                    f"这是法规条目 {i} 的详细合规说明。",
                ),
                encoding="utf-8",
            )
        rebuild_index_md(vault_dir)

        call_log: list[str] = []
        monkeypatch.setattr(embedding_client, "is_configured", lambda: True)

        async def fake_embed(text: str):
            m = settings.embedding_model
            call_log.append(m)
            if m == "emb-model-a":
                return [1.0, 0.0, 0.0, 0.0]
            # Different model with DIFFERENT vector dimension (6 vs 4)
            return [0.0, 1.0, 0.0, 0.0, 0.5, 0.2]

        monkeypatch.setattr(embedding_client, "embed_text", fake_embed)

        # 1. Initial build with emb-model-a (dim=4)
        settings.embedding_model = "emb-model-a"
        settings.embedding_base_url = "https://example.invalid/v1/embeddings"
        r1 = asyncio.run(build_index(vault_dir, include_vectors=True))
        assert r1["vector_count"] == 2
        assert len(call_log) == 2
        vmeta = _json.loads((vault_dir / ".index" / "vectors_meta.json").read_text(encoding="utf-8"))
        assert vmeta["embedding_model"] == "emb-model-a"

        # 2. Same model rebuild must reuse cache (0 new calls)
        r2 = asyncio.run(build_index(vault_dir, include_vectors=True))
        assert len(call_log) == 2
        assert "直接复用" in r2["vector_note"]

        # 3. Switch to emb-model-b via update_non_secret_config -> clears query cache & marks vectors pending
        _QUERY_CACHE["dummy_key"] = (9999999999.0, {"answer": "stale"})
        update_non_secret_config(ConfigUpdateRequest(embedding_model="emb-model-b", llm_model="new-llm"))
        assert len(_QUERY_CACHE) == 0

        pages = list_wiki_pages(vault_dir, include_body=False)
        sync_stats = get_index_sync_stats(vault_dir, pages)
        assert sync_stats["vector_indexed_count"] == 0
        assert sync_stats["vector_pending_count"] == 2

        # 4. Before rebuild, hybrid_search must NOT crash or pollute scores with old 4-dim vectors
        hits_before = asyncio.run(hybrid_search(vault_dir, ["法规条目0"]))
        assert hits_before and all(h["diagnostics"]["vector_rank"] is None for h in hits_before)

        # 5. Rebuild index must auto-detect model switch and recompute all 2 pages with dim=6
        calls_before_rebuild = len(call_log)
        r3 = asyncio.run(build_index(vault_dir, include_vectors=True))
        assert len(call_log) - calls_before_rebuild == 2
        assert "emb-model-a -> emb-model-b" in r3["vector_note"]
        assert "dim=6" in r3["vector_note"]
        vmeta2 = _json.loads((vault_dir / ".index" / "vectors_meta.json").read_text(encoding="utf-8"))
        assert vmeta2["embedding_model"] == "emb-model-b"
        mat2 = _np.load(vault_dir / ".index" / "vectors.npz")["embeddings"]
        assert mat2.shape == (2, 6)

        # 6. Legacy vectors_meta.json (without embedding_model) stays backward-compatible
        vmeta2.pop("embedding_model", None)
        (vault_dir / ".index" / "vectors_meta.json").write_text(_json.dumps(vmeta2), encoding="utf-8")
        legacy_stats = get_index_sync_stats(vault_dir, pages)
        assert legacy_stats["vector_indexed_count"] == 2
        assert legacy_stats["vector_pending_count"] == 0
    finally:
        clear_query_cache()
        settings.vault_dir = orig_vault
        settings.llm_model = orig_llm_model
        settings.embedding_model = orig_emb_model
        settings.embedding_base_url = orig_emb_url


def test_v0130_query_output_policy_nonsense_guard_presets_and_rollback(tmp_path: Path, monkeypatch):
    """v0.13.0: Verify 0-Token nonsense guard, immutable core guardrails, bounded config validation, sandbox preview, snapshot rollback & reset."""
    from app.core.guard import get_daily_usage_snapshot, reset_runtime_guard_state
    from app.repositories.vault_repo import dump_frontmatter, rebuild_index_md
    from app.services.indexer_service import build_index
    from app.services.query_output_policy import (
        ANSWER_CORE_GUARDRAILS_PROMPT,
        build_answer_system_prompt,
        detect_nonsense_query,
        get_default_output_config,
    )
    from app.services.query_service import clear_query_cache

    orig_vault = settings.vault_dir
    orig_out = {
        "query_style_preset": settings.query_style_preset,
        "query_temperature": settings.query_temperature,
        "query_max_output_tokens": settings.query_max_output_tokens,
        "query_nonsense_guard_enabled": settings.query_nonsense_guard_enabled,
        "query_min_vector_sim": settings.query_min_vector_sim,
        "query_refusal_message": settings.query_refusal_message,
        "query_custom_rules": settings.query_custom_rules,
    }
    vault_dir = tmp_path / "out_policy_vault"
    init_vault(vault_dir)
    settings.vault_dir = str(vault_dir)
    clear_query_cache()
    reset_runtime_guard_state()

    fake_env = tmp_path / "policy.env"
    fake_env.write_text("APP_MODE=prod\nFRONTEND_DIST_DIR=D:/keep/dist\n", encoding="utf-8")
    monkeypatch.setattr(type(settings), "env_file_path", property(lambda self: fake_env))
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    try:
        # 1) Deterministic 0-Token nonsense detector: positive & anti-false-positive checks
        for bad_q in ("666666", "123456", "???", "aaaaaa", "哈哈哈哈哈", "a", "。。。", "asdfasdf"):
            blocked, _ = detect_nonsense_query(bad_q)
            assert blocked is True, f"Expected nonsense block for {bad_q!r}"

        for valid_q in ("PPWR", "PFAS", "RoHS", "REACH", "第12条", "Art.7", "2025/40", "GB 4806", "包装法", "回收标签何时生效"):
            blocked, _ = detect_nonsense_query(valid_q)
            assert blocked is False, f"False-positive nonsense block on valid query {valid_q!r}"

        # Seed a wiki page
        (vault_dir / "wiki" / "entities" / "ppwr.md").write_text(
            dump_frontmatter(
                {
                    "title": "欧盟包装法",
                    "type": "entity",
                    "aliases": ["PPWR", "包装法"],
                    "status": "active",
                    "sources": [],
                    "confidence": "high",
                    "contested": False,
                    "updated": "2026-12-04",
                },
                "欧盟包装法要求 2028-08-12 起执行统一分类回收标签。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(vault_dir)
        asyncio.run(build_index(vault_dir, include_vectors=False))

        client = TestClient(app)

        # 2) 666666 must short-circuit with 0 LLM calls, 0 citations, and 0 daily usage calls
        llm_calls: list[dict] = []

        async def mock_rw(**kwargs):
            llm_calls.append({"kind": "rw", **kwargs})
            return {"normalized_intent": "欧盟包装法", "search_queries": ["欧盟包装法", "PPWR"], "selected_titles": ["欧盟包装法"]}

        async def mock_ans(**kwargs):
            llm_calls.append({"kind": "ans", **kwargs})
            return "核心结论：自 **2028-08-12** 起执行统一分类标签 [[欧盟包装法]]。"

        with patch("app.services.query_service.llm_client.chat_json", side_effect=mock_rw), \
             patch("app.services.query_service.llm_client.chat_text", side_effect=mock_ans):
            r_ns = client.post("/api/query", json={"question": "666666"})
            assert r_ns.status_code == 200
            body_ns = r_ns.json()
            assert body_ns.get("guard_reason") == "nonsense_input"
            assert body_ns["cited_pages"] == [] and body_ns["retrieved_pages"] == []
            assert len(llm_calls) == 0
            assert get_daily_usage_snapshot(vault_dir)["calls"] == 0

            # 3) Sandbox preview uses draft settings WITHOUT mutating live settings or .env
            r_prev = client.post(
                "/api/config/preview-query",
                json={
                    "question": "PPWR 标签何时生效？",
                    "query_style_preset": "strict_table",
                    "query_temperature": 0.0,
                    "query_max_output_tokens": 3072,
                    "query_custom_rules": "第一条：所有日期加粗\n第二条：禁止寒暄",
                },
            )
            assert r_prev.status_code == 200, r_prev.text
            prev_data = r_prev.json()
            assert prev_data["preview_mode"] is True
            assert prev_data["effective_output_config"]["query_style_preset"] == "strict_table"
            ans_call = [c for c in llm_calls if c["kind"] == "ans"][-1]
            assert ans_call["temperature"] == 0.0
            assert ans_call["max_tokens"] == 3072
            assert ANSWER_CORE_GUARDRAILS_PROMPT[:60] in ans_call["system_prompt"]
            assert "严格结构化表格" in ans_call["system_prompt"]
            assert "所有日期加粗" in ans_call["system_prompt"]
            # Live settings MUST remain untouched after preview
            assert settings.query_style_preset == "balanced"
            assert settings.query_temperature == 0.1

        # 4) Out-of-range temperature (>0.5) rejected with HTTP 422
        r_bad = client.post("/api/config", json={"query_temperature": 1.5})
        assert r_bad.status_code == 422

        # 5) Save valid config -> snapshots previous config, preserves FRONTEND_DIST_DIR, quotes multiline safely
        r_save = client.post(
            "/api/config",
            json={
                "query_style_preset": "conclusion_first",
                "query_temperature": 0.05,
                "query_max_output_tokens": 1800,
                "query_min_vector_sim": 0.42,
                "query_refusal_message": "自定义拒答：请咨询合规部 #1",
                "query_custom_rules": "规则1：关键日期加粗\n规则2：不寒暄",
            },
        )
        assert r_save.status_code == 200, r_save.text
        env_txt = fake_env.read_text(encoding="utf-8")
        assert "FRONTEND_DIST_DIR=D:/keep/dist" in env_txt
        assert "QUERY_STYLE_PRESET=conclusion_first" in env_txt
        assert len(r_save.json()["output_config_history"]) >= 1

        # 6) Rollback restores previous config cleanly
        r_rb = client.post("/api/config/rollback-query-output", json={})
        assert r_rb.status_code == 200, r_rb.text
        assert settings.query_style_preset == "balanced"
        assert settings.query_temperature == 0.1

        # 7) Reset to factory defaults restores default baseline even after another change
        client.post("/api/config", json={"query_style_preset": "strict_table", "query_temperature": 0.25})
        assert settings.query_style_preset == "strict_table"
        r_rst = client.post("/api/config/reset-query-output")
        assert r_rst.status_code == 200, r_rst.text
        defaults = get_default_output_config()
        assert settings.query_style_preset == defaults["query_style_preset"]
        assert settings.query_temperature == defaults["query_temperature"]
        assert settings.query_max_output_tokens == defaults["query_max_output_tokens"]
        assert settings.query_custom_rules == ""
    finally:
        clear_query_cache()
        reset_runtime_guard_state()
        settings.vault_dir = orig_vault
        for k, v in orig_out.items():
            setattr(settings, k, v)

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pymupdf
import openpyxl
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from pptx import Presentation

from app.core.config import settings
from app.main import app
from app.services.compiler_service import compile_raw_source
from app.services.drilldown_service import drilldown_raw_sources, extract_clause_numbers
from app.services.indexer_service import build_index, hybrid_search
from app.services.ingest_service import ingest_file_bytes
from app.services.init_service import init_vault
from app.services.linter_service import run_structural_lint
from app.services.query_service import answer_query


def _make_sample_xlsx(headers: list[str], rows: list[list[str]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "合规义务清单"
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_sample_docx() -> bytes:
    doc = DocxDocument()
    doc.add_heading("数据安全法内部解读报告", level=1)
    doc.add_paragraph("向外包测试环境提供真实客户手机号时，简单掩码仅属于去标识化而非匿名化，须先签署DPA协议。")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "场景"
    tbl.cell(0, 1).text = "合规要求"
    tbl.cell(1, 0).text = "外包测试"
    tbl.cell(1, 1).text = "首选仿真数据"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "PDF Attachment: Data Security Guidelines Page 1")
    data = doc.tobytes()
    doc.close()
    return data


def _make_sample_pptx() -> bytes:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "2026 数据合规培训"
    slide.placeholders[1].text = "严禁向外部测试环境直接发送未匿名化的真实手机号"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_init_and_deterministic_ingest_dynamic_excel_and_office(tmp_path: Path):
    vault = tmp_path / "vault"
    res = init_vault(vault)
    assert res["initialized"] is True
    assert (vault / "SCHEMA.md").exists()
    for cat in ["summaries", "entities", "concepts", "comparisons", "syntheses"]:
        assert (vault / "wiki" / cat).is_dir()

    # 1) Dynamic Excel Q1 vs Q2 (added/renamed/removed columns -> zero hardcoding!)
    q1_bytes = _make_sample_xlsx(
        ["法规名称", "义务编号", "适用岗位"],
        [["中华人民共和国数据安全法", "OBL-01", "研发负责人"]],
    )
    q2_bytes = _make_sample_xlsx(
        ["法规名称", "责任岗位", "整改责任人", "复查周期"],
        [["中华人民共和国数据安全法", "研发负责人", "信息安全部-李工", "每季度"]],
    )
    r1 = ingest_file_bytes(vault, "台账_Q1.xlsx", q1_bytes)
    r2 = ingest_file_bytes(vault, "台账_Q2.xlsx", q2_bytes)
    assert r1["duplicate"] is False
    assert r2["duplicate"] is False
    q2_md = (vault / r2["raw_path"]).read_text(encoding="utf-8")
    assert "整改责任人" in q2_md
    assert "信息安全部-李工" in q2_md
    assert "kind: ref" in q2_md

    # SHA256 deduplication check
    r2_dup = ingest_file_bytes(vault, "台账_Q2_副本.xlsx", q2_bytes)
    assert r2_dup["duplicate"] is True

    # 2) Word, PDF, PPTX extraction
    r_doc = ingest_file_bytes(vault, "解读报告.docx", _make_sample_docx())
    r_pdf = ingest_file_bytes(vault, "脱敏指南.pdf", _make_sample_pdf())
    r_ppt = ingest_file_bytes(vault, "合规培训.pptx", _make_sample_pptx())

    assert "去标识化" in (vault / r_doc["raw_path"]).read_text(encoding="utf-8")
    assert "[Page 1]" in (vault / r_pdf["raw_path"]).read_text(encoding="utf-8")
    assert "[Slide 1]" in (vault / r_ppt["raw_path"]).read_text(encoding="utf-8")


def test_compile_lint_index_2hop_graph_and_query(tmp_path: Path):
    vault = tmp_path / "vault"
    init_vault(vault)
    ing = ingest_file_bytes(vault, "数据安全解读.docx", _make_sample_docx())

    mock_plan_output = {
        "compile_summary": "创建来源摘要、法规实体、去标识化概念与外包测试指南",
        "planned_pages": [
            {
                "category": "summaries",
                "filename": "summary-data-security-report.md",
                "title": "数据安全法内部解读报告摘要",
                "status": "active",
                "contested": False,
                "focus": "摘要",
            },
            {
                "category": "entities",
                "filename": "中华人民共和国数据安全法.md",
                "title": "中华人民共和国数据安全法",
                "subtype": "regulation",
                "aliases": ["数安法"],
                "status": "active",
                "contested": False,
                "focus": "法规实体",
            },
            {
                "category": "concepts",
                "filename": "去标识化与匿名化.md",
                "title": "去标识化与匿名化",
                "aliases": ["手机号脱敏", "外包导数掩码"],
                "status": "active",
                "contested": False,
                "focus": "概念",
            },
            {
                "category": "syntheses",
                "filename": "外部测试数据共享指南.md",
                "title": "外部测试数据共享指南",
                "aliases": ["外包测试发手机号"],
                "status": "active",
                "contested": False,
                "focus": "实操指南",
            },
        ],
    }

    mock_bodies = {
        "数据安全法内部解读报告摘要": "本报告梳理了 [[中华人民共和国数据安全法]] 与 [[去标识化与匿名化]] 在外包测试场景的合规要求。",
        "中华人民共和国数据安全法": "确立企业数据安全保护义务，涉及 [[去标识化与匿名化]] 及 [[外部测试数据共享指南]]。",
        "去标识化与匿名化": "简单手机号掩码仅属去标识化，不等于匿名化，详见 [[中华人民共和国数据安全法]] 与 [[外部测试数据共享指南]]。",
        "外部测试数据共享指南": "外部测试应首选仿真数据，如使用真实脱敏数据须签署 DPA 协议并遵循 [[去标识化与匿名化]]。",
    }

    async def _fake_chat_text(system_prompt: str, user_prompt: str, **_kwargs):
        for title, body in mock_bodies.items():
            if f"标题：{title}" in user_prompt:
                return body
        return "测试正文"

    with (
        patch("app.services.compiler_service.llm_client.chat_json", new=AsyncMock(return_value=mock_plan_output)),
        patch("app.services.compiler_service.llm_client.chat_text", new=AsyncMock(side_effect=_fake_chat_text)),
    ):
        comp_res = asyncio.run(compile_raw_source(vault, ing["raw_path"]))

    assert len(comp_res["written_pages"]) == 4
    assert comp_res["lint_issue_count"] == 0
    assert "[[中华人民共和国数据安全法]]" in (vault / "wiki" / "index.md").read_text(encoding="utf-8")

    # Build BM25 + 2-hop Wikilink Graph index (without requiring live embedding key)
    idx_res = asyncio.run(build_index(vault, include_vectors=False))
    assert idx_res["page_count"] == 4
    assert idx_res["edge_count"] >= 4

    # Test colloquial alias retrieval + RRF + 2-hop expansion
    hits = asyncio.run(hybrid_search(vault, ["手机号脱敏 外包测试"]))
    titles = [h["title"] for h in hits]
    assert "去标识化与匿名化" in titles
    assert "外部测试数据共享指南" in titles

    # Test end-to-end query with mocked LLM
    mock_rewrite = {
        "normalized_intent": "外包测试环境提供脱敏客户手机号的合规要求",
        "search_queries": ["去标识化与匿名化", "外包测试 手机号 DPA"],
        "selected_titles": ["去标识化与匿名化", "外部测试数据共享指南"],
    }
    mock_answer = "原则上禁止直接发送，简单掩码仅属于 [[去标识化与匿名化]]，请遵循 [[外部测试数据共享指南]]。"

    with (
        patch("app.services.query_service.llm_client.chat_json", new=AsyncMock(return_value=mock_rewrite)),
        patch("app.services.query_service.llm_client.chat_text", new=AsyncMock(return_value=mock_answer)),
    ):
        q_res = asyncio.run(answer_query(vault, "给外包发脱敏客户手机号能直接发吗？"))

    assert len(q_res["cited_pages"]) == 2
    assert q_res["cited_pages"][0]["resolved_sources"][0]["external_path"].startswith("raw/files/")

    # Intentionally inject a broken link and verify lint writes to error_book.md
    broken_file = vault / "wiki" / "concepts" / "测试断链概念.md"
    broken_file.write_text(
        "---\ntitle: 测试断链概念\ntype: concept\nsources: [raw/x.md]\nupdated: 2026-11-28\nconfidence: low\n---\n\n指向 [[不存在的法规页]]。\n",
        encoding="utf-8",
    )
    lint_res = run_structural_lint(vault)
    kinds = {i["kind"] for i in lint_res["issues"]}
    assert "broken_link" in kinds
    assert "orphan_page" in kinds
    assert "不存在的法规页" in (vault / "wiki" / "error_book.md").read_text(encoding="utf-8")


def test_api_raw_readonly_protection(tmp_path: Path):
    old_dir = settings.vault_dir
    settings.vault_dir = str(tmp_path / "api_vault")
    try:
        init_vault(settings.vault_path)
        client = TestClient(app)
        resp = client.get("/api/status")
        assert resp.status_code == 200
        assert resp.json()["wiki_count"] == 0

        # Layer 1 raw/ must strictly forbid edits via API
        put_res = client.put("/api/file", json={"path": "raw/hack.md", "content": "bad"})
        assert put_res.status_code == 403

        # Control files like SCHEMA.md must not be deletable via wiki delete endpoint
        del_schema = client.delete("/api/wiki/page", params={"path": "SCHEMA.md"})
        assert del_schema.status_code == 403

        # Upload, create an exclusive wiki page, verify Raw detail lineage & verbatim search, then delete cleanly
        ing = ingest_file_bytes(settings.vault_path, "待删样本.docx", _make_sample_docx())
        wiki_page = settings.vault_path / "wiki" / "concepts" / "临时测试概念.md"
        wiki_page.write_text(
            f"---\ntitle: 临时测试概念\ntype: concept\nsources:\n  - {ing['raw_path']}\nupdated: 2026-11-28\nconfidence: medium\n---\n\n测试正文\n",
            encoding="utf-8",
        )

        # Verify Raw -> Wiki reverse lineage & verbatim search
        detail_res = client.get("/api/raw/detail", params={"path": ing["raw_path"]})
        assert detail_res.status_code == 200
        detail_json = detail_res.json()
        assert len(detail_json["derived_wiki_pages"]) == 1
        assert detail_json["derived_wiki_pages"][0]["title"] == "临时测试概念"
        assert detail_json["derived_wiki_pages"][0]["exclusive"] is True

        search_res = client.get("/api/raw/search", params={"q": "去标识化"})
        assert search_res.status_code == 200
        assert len(search_res.json()["matches"]) == 1
        assert search_res.json()["matches"][0]["match_count"] >= 1

        del_raw = client.delete(
            "/api/raw",
            params={"path": ing["raw_path"], "cleanup_exclusive_wiki": True},
        )
        assert del_raw.status_code == 200
        body = del_raw.json()
        assert body["deleted"] is True
        assert body["removed_binary"] is True
        assert "wiki/concepts/临时测试概念.md" in body["removed_wiki"]
        assert not (settings.vault_path / ing["raw_path"]).exists()
        assert not wiki_page.exists()
    finally:
        settings.vault_dir = old_dir


def test_raw_structured_drilldown_clause_and_cross_sheet_join(tmp_path: Path):
    vault = tmp_path / "vault_drill"
    init_vault(vault)

    # Multi-sheet regulation Excel mimicking PPWR: Sheet 章节解读 (Art.12 x2 + Art.120 decoy) & Sheet 合规义务评估 (M:N semicolon links)
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "章节解读"
    ws1.append(["法规IT系统编号", "法规章节", "技术领域", "法规要求"])
    ws1.append(["PPWR-INT-012", "Art.12", "审计准备", "审计准备记录要求 PKG-012"])
    ws1.append(["PPWR-INT-083", "Art.12", "内部培训", "内部培训记录要求 PKG-083"])
    ws1.append(["PPWR-INT-120", "Art.120", "干扰条款", "高编号干扰行不应被误命中"])

    ws2 = wb.create_sheet("合规义务评估")
    ws2.append(["合规义务分类", "合规义务子项", "对应法规解读章节", "合规义务IT系统编号"])
    ws2.append(["内部培训", "内部培训核对任务 11", "Art.11;Art.35;Art.12", "PPWR-OBL-011"])
    ws2.append(["审计准备", "审计准备核对任务 12", "Art.12;Art.36;Art.13", "PPWR-OBL-012"])
    ws2.append(["包装设计", "干扰任务", "Art.120;Art.1", "PPWR-OBL-999"])

    buf = io.BytesIO()
    wb.save(buf)
    ing = ingest_file_bytes(vault, "ppwr-test.xlsx", buf.getvalue())

    assert extract_clause_numbers("ppwr第12条对应哪些合规义务") == ["12"]
    assert extract_clause_numbers("第十二条的要求") == ["12"]

    # Query by Chinese clause number -> must hit Art.12 across BOTH sheets, NEVER Art.120!
    dd = drilldown_raw_sources(vault, [ing["raw_path"]], "ppwr第12条对应哪些合规义务", ["PPWR Art.12 合规义务"])
    assert len(dd["hits"]) == 2
    by_sec = {h["section"]: h["rows"] for h in dd["hits"]}
    assert len(by_sec["Sheet: 章节解读"]) == 2
    assert len(by_sec["Sheet: 合规义务评估"]) == 2
    joined_text = "\n".join(dd["evidence_blocks"])
    assert "PPWR-OBL-011" in joined_text
    assert "PPWR-OBL-012" in joined_text
    assert "PPWR-INT-012" in joined_text
    assert "PPWR-INT-083" in joined_text
    assert "Art.120" not in joined_text

    # Reverse query by obligation ID -> cross-sheet 1-hop join must automatically pull Art.12 chapter rows too!
    dd_rev = drilldown_raw_sources(vault, [ing["raw_path"]], "PPWR-OBL-012 关联了哪些章节解读", [])
    rev_text = "\n".join(dd_rev["evidence_blocks"])
    assert "PPWR-OBL-012" in rev_text
    assert "PPWR-INT-012" in rev_text
    assert "PPWR-INT-083" in rev_text

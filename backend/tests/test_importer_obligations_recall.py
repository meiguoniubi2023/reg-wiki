from __future__ import annotations

from pathlib import Path

from app.services.compiler_service import _build_smart_compile_excerpt
from app.services.drilldown_service import drilldown_raw_sources
from app.services.query_service import _drilldown_and_pack_context_sync


def _build_ppwr_excel_raw_md(extra_interp_rows: int = 50, long_interp_padding: bool = False) -> str:
    pad = (
        " 需要开展全生命周期包材合规评审、核对供应链材质声明与检测报告、建立企业内部合规台账并按季度归档。"
        * 5
        if long_interp_padding
        else ""
    )
    lines = [
        "---",
        "title: PPWR内部法规解读与合规义务评估",
        "slug: 20261209-ppwr-eval",
        "kind: ref",
        "file_type: xlsx",
        "original_filename: PPWR内部法规解读与合规义务评估.xlsx",
        "external_path: raw/files/20261209-ppwr-eval.xlsx",
        "version_status: active",
        "compiled: true",
        "---",
        "# PPWR内部法规解读与合规义务评估",
        "",
        "## Sheet: 填写说明",
        "| 行号 | 模板说明 | 备注 |",
        "| :--- | :--- | :--- |",
        "| Row 2 | 每个工作簿填写一个法规版本。 | 请勿修改表头 |",
        "",
        "## Sheet: 法规基础信息",
        "| 行号 | 法规编号 | 法规名称 | 立法主体 |",
        "| :--- | :--- | :--- | :--- |",
        "| Row 2 | EU 2025/40 | 欧盟包装和包装废弃物法规（PPWR） | 欧盟议会与理事会 |",
        "",
        "## Sheet: 章节解读",
        "| 行号 | 法规IT系统编号 | 法规章节 | 章节名称/技术领域 | 法规要求 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for idx in range(1, extra_interp_rows + 1):
        lines.append(
            f"| Row {idx + 1} | PPWR-INT-{idx:03d} | Art.{idx} | 欧盟PPWR包装要求{idx} | "
            f"欧盟包装和包装废弃物法规（PPWR）规定经济经营者需遵守第{idx}条包装设计与合规要求。{pad} |"
        )

    lines.extend(
        [
            "",
            "## Sheet: 合规义务评估",
            "| 行号 | 合规义务分类 | 整体影响分析 | 合规义务子项 | 影响分析 | 对应法规解读章节 | 合规义务IT系统编号 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for idx in range(1, 28):
        lines.append(
            f"| Row {idx + 1} | 制造商义务 | 影响欧盟包装设计 | PPWR欧盟包装合规任务{idx} | "
            f"经济经营者针对欧盟包装和包装废弃物开展合规要求评估。 | Art.{idx} | PPWR-OBL-{idx:03d} |"
        )
    # 4 importer obligation rows sitting AFTER 27 other rows (Row 29..32)
    lines.extend(
        [
            "| Row 29 | 进口商义务 | 需核验非欧盟制造商包装合规 | 投放市场前核查义务 | 确保仅将符合要求的包装投放欧盟市场，核验制造商已完成合格评定与技术文档。 | Art.16 | PPWR-OBL-028 |",
            "| Row 30 | 进口商义务 | 需标注进口商联系信息 | 包装标示进口商信息 | 在包装上标注进口商名称、注册商号或商标及可联系邮政地址与电子联系方式。 | Art.18 | PPWR-OBL-029 |",
            "| Row 31 | 进口商义务 | 需留存合规声明与纠正措施 | 留存符合性声明与召回配合 | 留存欧盟符合性声明副本5年/10年，发现不合规包装及时采取纠正措施并通知主管机关。 | Art.18;Art.19 | PPWR-OBL-030 |",
            "| Row 32 | 进口商义务 | 需完成EPR注册与申报 | 生产者责任延伸核查 | 如进口商构成首次在成员国境内投放包装的实体，需履行EPR注册与数据报告义务。 | Art.44;Art.45 | PPWR-OBL-031 |",
            "",
            "## Sheet: 里程碑",
            "| 行号 | 里程碑节点 | 里程碑说明 |",
            "| :--- | :--- | :--- |",
            "| Row 2 | 2026-08-12 | PPWR 正式适用日期 |",
            "| Row 3 | 2030-01-01 | 包装可回收性分级与再生含量目标生效 |",
        ]
    )
    return "\n".join(lines)


def _build_eu_ppwr_pdf_raw_md() -> str:
    long_article_18 = (
        "Article 18\n"
        "Obligations of importers\n"
        "1. Importers shall only place on the market packaging which is in conformity with the requirements of Articles 5 to 12.\n"
        "2. Before placing packaging on the market, importers shall ensure that the appropriate conformity assessment procedure has been carried out by the manufacturer.\n"
        + ("Additional statutory obligations of importers regarding technical documentation, EU declaration of conformity, corrective measures, and market surveillance cooperation. " * 25)
    )
    return "\n".join(
        [
            "---",
            "title: Regulation (EU) 2025/40 PPWR Official Journal",
            "slug: 20261209-oj-eu-2025-40",
            "kind: ref",
            "file_type: pdf",
            "original_filename: OJ_L_202500040_EN.pdf",
            "external_path: raw/files/OJ_L_202500040_EN.pdf",
            "version_status: active",
            "compiled: true",
            "---",
            "# Regulation (EU) 2025/40",
            "",
            "## [Page 45]",
            long_article_18,
            "",
            "## [Page 46]",
            "Article 19\nObligations of distributors\nDistributors shall act with due care in relation to the requirements of this Regulation.",
        ]
    )


def test_drilldown_importer_obligations_immune_to_rewrite_noise_and_anchors(tmp_path: Path):
    """All 4 importer obligation rows must be recalled with 0 noise across every LLM rewrite trap."""
    (tmp_path / "raw").mkdir(parents=True, exist_ok=True)
    raw_rel = "raw/20261209-ppwr-eval.md"
    (tmp_path / raw_rel).write_text(_build_ppwr_excel_raw_md(), encoding="utf-8")

    cases = [
        ("进口商合规义务有哪些？", ["进口商合规义务有哪些？"]),
        (
            "进口商合规义务有哪些？",
            ["进口商合规义务有哪些？", "PPWR 进口商义务 Article 18", "欧盟包装法规 进口商 合规要求"],
        ),
        (
            "进口商合规义务有哪些？",
            ["进口商合规义务有哪些？", "PPWR 欧盟包装和包装废弃物法规 进口商义务", "经济经营者 包装 合规要求"],
        ),
        (
            "进口商合规义务有哪些？",
            ["进口商合规义务有哪些？", "PPWR-OBL 进口商义务", "欧盟包装法 进口商"],
        ),
        (
            "欧盟PPWR进口商合规义务有哪些？",
            ["欧盟PPWR进口商合规义务有哪些？", "PPWR 欧盟包装和包装废弃物法规 经济经营者"],
        ),
    ]

    for question, rewrite_queries in cases:
        dd = drilldown_raw_sources(tmp_path, [raw_rel], question, rewrite_queries)
        obl_hits = [h for h in dd["hits"] if "合规义务评估" in h["section"]]
        assert len(obl_hits) == 1, f"Expected 合规义务评估 hit for {question} / {rewrite_queries}"
        rows = obl_hits[0]["rows"]
        # Exact 4 importer rows, ZERO manufacturer noise rows!
        assert len(rows) == 4, f"Expected exact 4 rows, got {len(rows)} for {rewrite_queries}"
        for code in ("PPWR-OBL-028", "PPWR-OBL-029", "PPWR-OBL-030", "PPWR-OBL-031"):
            assert any(code in r for r in rows), f"Missing {code} for {rewrite_queries}"
        assert not any("制造商义务" in r for r in rows), "Manufacturer noise leaked into 合规义务评估"

        # 1-hop cross-sheet join should automatically pull linked Art.16/18/19/44 rows in 章节解读
        interp_hits = [h for h in dd["hits"] if "章节解读" in h["section"]]
        assert len(interp_hits) == 1
        interp_joined_text = "\n".join(interp_hits[0]["rows"])
        for art in ("Art.16", "Art.18", "Art.19", "Art.44"):
            assert art in interp_joined_text

        # Highest-relevance 合规义务评估 sheet must come FIRST in evidence_blocks
        assert "Sheet: 合规义务评估" in dd["evidence_blocks"][0]


def test_query_context_packs_excel_importer_rows_even_when_top_wiki_is_pdf_only(tmp_path: Path):
    """Even when Top-6 retrieved Wiki pages cite ONLY the official EU PDF, active Excel importer rows must be drilled and packed first."""
    (tmp_path / "raw").mkdir(parents=True, exist_ok=True)
    (tmp_path / "wiki" / "concepts").mkdir(parents=True, exist_ok=True)

    pdf_rel = "raw/20261209-oj-eu-2025-40.md"
    xlsx_rel = "raw/20261209-ppwr-eval.md"
    (tmp_path / pdf_rel).write_text(_build_eu_ppwr_pdf_raw_md(), encoding="utf-8")
    (tmp_path / xlsx_rel).write_text(_build_ppwr_excel_raw_md(), encoding="utf-8")

    # 6 Wiki pages that ONLY reference the official PDF (none reference the Excel!)
    candidates = []
    for i in range(1, 7):
        w_rel = f"wiki/concepts/pdf-page-{i}.md"
        (tmp_path / w_rel).write_text(
            f"---\ntitle: PPWR官方条款页{i}\nsources:\n  - {pdf_rel}\nstatus: active\n---\n# PPWR官方条款页{i}\n欧盟官方公报关于经济经营者与进口商的一般规定。\n",
            encoding="utf-8",
        )
        candidates.append(
            {
                "path": w_rel,
                "title": f"PPWR官方条款页{i}",
                "sources": [pdf_rel],
                "status": "active",
            }
        )

    rewrite_info = {
        "normalized_intent": "查询欧盟PPWR法规下进口商的合规义务",
        "search_queries": [
            "进口商合规义务有哪些？",
            "PPWR 欧盟包装和包装废弃物法规 进口商义务 Article 18",
            "经济经营者 包装 合规要求",
        ],
        "selected_titles": ["PPWR官方条款页1"],
    }

    # Test with tight budget (2200 tokens) to ensure PDF prose cannot starve Excel table evidence
    prep = _drilldown_and_pack_context_sync(
        vault_root=tmp_path,
        question="进口商合规义务有哪些？",
        rewrite_info=rewrite_info,
        candidates=candidates,
        budget=2200,
        t_prep_start=0.0,
        rewrite_ms=10.0,
        search_ms=5.0,
    )

    assert not prep["empty"]
    prompt = prep["user_prompt"]
    for code in ("PPWR-OBL-028", "PPWR-OBL-029", "PPWR-OBL-030", "PPWR-OBL-031"):
        assert code in prompt, f"Expected {code} packed into user_prompt even under tight budget"
    assert "Sheet: 合规义务评估" in prompt
    # Excel table hit should appear BEFORE long PDF prose in drilldown hits
    assert prep["drilldown"]["hits"][0]["kind"] == "table"
    assert "合规义务评估" in prep["drilldown"]["hits"][0]["section"]


def test_cross_regulation_clause_query_does_not_leak_unrelated_excel(tmp_path: Path):
    """Explicit clause queries for Battery Regulation Art.7 must not pull unrelated PPWR Excel Art.7 rows."""
    (tmp_path / "raw").mkdir(parents=True, exist_ok=True)
    (tmp_path / "wiki" / "entities").mkdir(parents=True, exist_ok=True)

    bat_pdf = "raw/20261209-eu-battery-2023-1542.md"
    ppwr_xlsx = "raw/20261209-ppwr-eval.md"
    (tmp_path / bat_pdf).write_text(
        "---\ntitle: EU Battery Regulation 2023/1542\nfile_type: pdf\noriginal_filename: battery_2023_1542.pdf\nversion_status: active\ncompiled: true\n---\n"
        "## [Page 12]\nArticle 7\nCarbon footprint of electric vehicle batteries\n"
        + ("Electric vehicle batteries shall be accompanied by a carbon footprint declaration. " * 10),
        encoding="utf-8",
    )
    (tmp_path / ppwr_xlsx).write_text(_build_ppwr_excel_raw_md(), encoding="utf-8")

    w_rel = "wiki/entities/eu-battery.md"
    (tmp_path / w_rel).write_text(
        f"---\ntitle: 欧盟新电池法（EU 2023/1542）\nsources:\n  - {bat_pdf}\nstatus: active\n---\n# 欧盟新电池法\n第7条规定了电动汽车电池碳足迹声明要求。\n",
        encoding="utf-8",
    )
    candidates = [{"path": w_rel, "title": "欧盟新电池法（EU 2023/1542）", "sources": [bat_pdf], "status": "active"}]

    prep = _drilldown_and_pack_context_sync(
        vault_root=tmp_path,
        question="欧盟新电池法第7条有哪些碳足迹要求？",
        rewrite_info={
            "normalized_intent": "欧盟新电池法第7条碳足迹要求",
            "search_queries": ["欧盟新电池法第7条有哪些碳足迹要求？", "EU 2023/1542 Art.7 carbon footprint"],
            "selected_titles": ["欧盟新电池法（EU 2023/1542）"],
        },
        candidates=candidates,
        budget=12000,
        t_prep_start=0.0,
        rewrite_ms=5.0,
        search_ms=5.0,
    )

    hit_paths = {h["raw_path"] for h in prep["drilldown"]["hits"]}
    assert bat_pdf in hit_paths
    assert ppwr_xlsx not in hit_paths


def test_multisheet_excel_compile_digest_preserves_middle_obligations_sheet_and_categories():
    """Large >35k-char 4-sheet Excel compile digest must preserve 合规义务评估 and its 进口商义务 category summary."""
    large_raw = _build_ppwr_excel_raw_md(extra_interp_rows=105, long_interp_padding=True)
    # Strip frontmatter as compiler_service passes raw_body
    _, _, raw_body = large_raw.partition("\n---\n")
    assert len(raw_body) > 35000

    digest = _build_smart_compile_excerpt(raw_body, max_chars=28000)
    assert len(digest) <= 28000
    assert "Sheet: 法规基础信息" in digest
    assert "Sheet: 合规义务评估" in digest
    assert "Sheet: 里程碑" in digest
    assert "进口商义务(4行)" in digest
    assert "制造商义务(27行)" in digest
    assert "PPWR-OBL-028" in digest
    assert "PPWR-OBL-031" in digest


def test_yiwu_dalei_column_3_importer_rows_recall_and_compile_summary(tmp_path: Path):
    """Real-world column header '义务大类' with 3 '进口商义务' rows must be 3/3 recalled AND summarized during compile."""
    (tmp_path / "raw").mkdir(parents=True, exist_ok=True)
    raw_md = _build_ppwr_excel_raw_md(extra_interp_rows=95, long_interp_padding=True)
    # Replace header '合规义务分类' with '义务大类' and keep exact 3 importer rows
    raw_md = raw_md.replace("| 行号 | 合规义务分类 |", "| 行号 | 义务大类 |")
    raw_md = "\n".join(ln for ln in raw_md.splitlines() if "PPWR-OBL-031" not in ln)
    raw_rel = "raw/20261209-ppwr-yiwu-dalei.md"
    (tmp_path / raw_rel).write_text(raw_md, encoding="utf-8")

    # 1) Runtime search drilldown with realistic LLM rewrite traps
    dd = drilldown_raw_sources(
        tmp_path,
        [raw_rel],
        question="进口商合规义务有哪些？",
        rewrite_queries=[
            "进口商合规义务有哪些？",
            "PPWR 进口商义务 Article 18 欧盟包装和包装废弃物法规",
            "PPWR-OBL 经济经营者 包装 合规要求",
        ],
    )
    obl_hits = [h for h in dd["hits"] if "合规义务评估" in h["section"]]
    assert len(obl_hits) == 1
    rows = obl_hits[0]["rows"]
    assert len(rows) == 3, f"Expected exact 3 rows for 义务大类=进口商义务, got {len(rows)}"
    for code in ("PPWR-OBL-028", "PPWR-OBL-029", "PPWR-OBL-030"):
        assert any(code in r for r in rows), f"Missing {code}"
    assert not any("制造商义务" in r for r in rows)
    interp_hits = [h for h in dd["hits"] if "章节解读" in h["section"]]
    assert len(interp_hits) == 1
    assert "Art.18" in "\n".join(interp_hits[0]["rows"])

    # 2) Compile-time multi-sheet digest must explicitly summarize '义务大类' with '进口商义务(3行)'
    _, _, raw_body = raw_md.partition("\n---\n")
    assert len(raw_body) > 35000
    digest = _build_smart_compile_excerpt(raw_body, max_chars=28000)
    assert "【义务大类 全量分类分布】" in digest
    assert "进口商义务(3行)" in digest


def test_generic_sheet1_arbitrary_header_statistical_discovery_and_1hop_join(tmp_path: Path):
    """Zero-hint Excel (Sheet1/Sheet2 + header '适用对象' + trivial boolean col '是否适用') must still recall 3/3, 1-hop join Sheet2, and summarize '适用对象'."""
    (tmp_path / "raw").mkdir(parents=True, exist_ok=True)
    pad = " 需核验产品包装合规技术文档与全生命周期追溯台账并按年度抽检归档。" * 10
    lines = [
        "---",
        "title: 通用台账泛化验证",
        "slug: 20261210-generic-sheet1",
        "kind: ref",
        "file_type: xlsx",
        "original_filename: generic_ledger.xlsx",
        "external_path: raw/files/generic_ledger.xlsx",
        "version_status: active",
        "compiled: true",
        "---",
        "# 通用台账泛化验证",
        "",
        "## Sheet: Sheet2",
        "| 行号 | 编号 | 条文 | 详情 |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for idx in range(1, 95):
        lines.append(f"| Row {idx + 1} | REF-{idx:03d} | Art.{idx} | 第{idx}条详细说明内容。{pad} |")

    lines.extend(
        [
            "",
            "## Sheet: Sheet1",
            "| 行号 | 是否适用 | 适用对象 | 具体事项 | 关联条文 | 编号 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for idx in range(1, 25):
        yn = "是" if idx % 2 == 0 else "否"
        lines.append(f"| Row {idx + 1} | {yn} | 制造商 | 开展欧盟包装设计与合规核验任务{idx} | Art.{idx} | GEN-{idx:03d} |")
    lines.extend(
        [
            "| Row 26 | 是 | 进口商 | 投放市场前核验非欧盟生产方技术档案 | Art.16 | GEN-101 |",
            "| Row 27 | 是 | 进口商 | 包装标识进口商名称及邮政电子联系地址 | Art.18 | GEN-102 |",
            "| Row 28 | 是 | 进口商 | 留存符合性声明并配合市场监管纠偏 | Art.19 | GEN-103 |",
        ]
    )

    raw_md = "\n".join(lines)
    raw_rel = "raw/20261210-generic-sheet1.md"
    (tmp_path / raw_rel).write_text(raw_md, encoding="utf-8")

    # 1) Runtime drilldown: 3/3 exact recall in Sheet1 + automatic 1-hop join into Sheet2 (zero sheet-name hints!)
    dd = drilldown_raw_sources(
        tmp_path,
        [raw_rel],
        question="进口商合规义务有哪些？",
        rewrite_queries=["进口商合规义务有哪些？", "欧盟包装 进口商 Article 18 事项"],
    )
    s1_hits = [h for h in dd["hits"] if "Sheet1" in h["section"]]
    assert len(s1_hits) == 1
    s1_rows = s1_hits[0]["rows"]
    assert len(s1_rows) == 3
    for code in ("GEN-101", "GEN-102", "GEN-103"):
        assert any(code in r for r in s1_rows)
    assert not any("制造商" in r for r in s1_rows)

    s2_hits = [h for h in dd["hits"] if "Sheet2" in h["section"]]
    assert len(s2_hits) == 1
    s2_text = "\n".join(s2_hits[0]["rows"])
    for art in ("Art.16", "Art.18", "Art.19"):
        assert art in s2_text

    # 2) Compile-time digest: statistically discover '适用对象' while filtering out trivial boolean '是否适用'
    _, _, raw_body = raw_md.partition("\n---\n")
    assert len(raw_body) > 35000
    digest = _build_smart_compile_excerpt(raw_body, max_chars=28000)
    assert "【适用对象 全量分类分布】" in digest
    assert "进口商(3行)" in digest
    assert "【是否适用 全量分类分布】" not in digest

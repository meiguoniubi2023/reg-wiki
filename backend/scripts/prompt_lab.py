"""
RegWiki 零侵入 Prompt & 模型参数 A/B 调优沙盒脚本 (backend/scripts/prompt_lab.py)
================================================================================
特点：
  1. 100% 不修改 backend/app/ 与 frontend/ 任何线上代码，不污染 vault/ 数据，自动绕过 10 分钟缓存；
  2. 支持在同一份真实检索上下文下，横向对比多套 System Prompt 与采样参数 (temperature / top_p / max_tokens)；
  3. 支持 --show-vectors 查看真实向量余弦相似度 Top 8，帮你精准调优「无效输入/向量阈值」；
  4. 支持 --dry-run（零回答模型费用）仅排查检索召回与喂料上下文；
  5. 自动在 logs/ 下生成 Markdown 对比报告（logs/ 已被 .gitignore 忽略，不会推到 GitHub）。

快速用法（在 PyCharm 右键 Run，或在根目录 / backend 目录执行）：
  # 1) 零费用查看 "666666" 的真实检索命中与向量相似度分布
  backend\\.venv\\Scripts\\python.exe backend\\scripts\\prompt_lab.py --q "666666" --show-vectors --dry-run

  # 2) 用同一份检索证据 A/B 对比「当前线上版」vs「严苛零废话版」
  backend\\.venv\\Scripts\\python.exe backend\\scripts\\prompt_lab.py --q "666666" --profiles baseline strict_concise --show-vectors

  # 3) 对比多个业务问题在「当前版 / 表格优先版 / 严苛版」下的输出差异并导出报告
  backend\\.venv\\Scripts\\python.exe backend\\scripts\\prompt_lab.py --profiles baseline strict_concise table_first
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional

import httpx
import numpy as np

# 自动将 backend/ 加入导入路径，兼容从项目根目录、backend 目录或 PyCharm 直接运行
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.clients.ark_client import _extract_responses_text, embedding_client, llm_client  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.repositories.vault_repo import list_wiki_pages  # noqa: E402
from app.services.query_service import (  # noqa: E402
    ANSWER_SYSTEM_PROMPT,
    _normalize_answer_wikilinks,
    _prepare_query_context,
)


# =============================================================================
# 一、在这里自由增删改你想测试的「Prompt 与模型参数方案 (PROFILES)」
# =============================================================================
PROFILES: Dict[str, Dict[str, Any]] = {
    "baseline": {
        "label": "对照组 · 当前线上默认 (temp=0.1)",
        "system_prompt": ANSWER_SYSTEM_PROMPT,
        "temperature": 0.1,
        "top_p": None,
        "max_tokens": 2048,
        "thinking": False,
    },
    "strict_concise": {
        "label": "实验组 A · 严苛拒答 + 零废话 (temp=0.0)",
        "system_prompt": """你是严谨的企业内部法规合规顾问，只依据下方提供的内部法规资料与原始台账作答。
严格规则：
1. 【无效/无关提问硬拒答】如果用户提问为无意义字符（如纯数字、乱码）或与下方检索到的内部法规资料无直接对应依据，**只输出下面这一句话并立即结束，严禁输出任何标题（不要写“核心结论”），严禁追加任何“建议您明确以下方向”等发散引导**：
   当前企业内部法规知识库暂未收录与该问题直接相关的依据，请输入具体的法规名称、条款号或合规业务问题。
2. 【有依据时精炼作答】严格基于证据列出结论与条款明细，禁止编造未出现的数据或日期，禁止输出系统内部字段名。
3. 【强制出处】关键结论后直接用白名单中的 [[资料标题]] 标注出处（不加反引号）。""",
        "temperature": 0.0,
        "top_p": 0.3,
        "max_tokens": 1500,
        "thinking": False,
    },
    "table_first": {
        "label": "实验组 B · 合规表格优先版 (temp=0.0)",
        "system_prompt": """你是面向一线研发与供应链的企业合规速查助手，严格基于提供的内部法规证据作答。
输出规则：
1. 若问题无意义或资料无直接依据，仅回复一句：“当前知识库未收录直接依据，请补充具体法规或条款号。”并立即停止。
2. 有依据时必须严格按以下极简两段输出：
   - **一句话结论**（不超过 80 字）
   - **合规要求对照表**（使用标准 Markdown 表格，列：条款/编号｜核心要求｜生效/时间节点｜出处 [[资料标题]]）
3. 严禁编造缺失字段，缺失项统一填“原文未明确”。""",
        "temperature": 0.0,
        "top_p": 0.4,
        "max_tokens": 1800,
        "thinking": False,
    },
    "executive_brief": {
        "label": "实验组 C · 管理层 30 秒速览 (<=350字)",
        "system_prompt": """你是向管理层汇报的企业合规官，严格基于内部法规库作答，全文控制在 350 字以内。
规则：
1. 无依据直接回复：“内部法规库未收录该问题直接依据。”并结束，不废话。
2. 有依据时仅用 3~5 条短要点列出：核心红线、关键时间节点、潜在合规影响，每条末尾附 [[资料标题]]。""",
        "temperature": 0.0,
        "top_p": 0.3,
        "max_tokens": 900,
        "thinking": False,
    },
    "en_strict": {
        "label": "实验组 D · 英文严苛对照版 (temp=0.0)",
        "system_prompt": (
            "You are a rigorous enterprise regulatory compliance advisor. Answer strictly in clear English based ONLY on the provided internal regulatory materials. "
            "Cite sources using [[Exact Title From Provided Materials]]. "
            "If the user input is meaningless (e.g., random digits) or unrelated to the retrieved evidence, output ONLY: "
            "\"The current internal regulatory knowledge base does not contain direct evidence for this question.\" and STOP immediately."
        ),
        "temperature": 0.0,
        "top_p": 0.3,
        "max_tokens": 1800,
        "thinking": False,
    },
}

# =============================================================================
# 二、默认批量测试题（用 --q "你的问题" 可随时覆盖为单题快测）
# =============================================================================
DEFAULT_TEST_QUESTIONS: List[str] = [
    "666666",
    "PPWR 第12条对应哪些合规义务？",
    "欧盟包装标签和分类回收有哪些具体要求？",
    "公司员工年假怎么请假？",  # 典型“库外超纲问题”
]


async def inspect_vector_similarities(vault_root: Path, text: str, top_n: int = 8) -> List[Dict[str, Any]]:
    """计算输入文本与当前所有已向量化百科的真实余弦相似度（用于校准 0.25 阈值）。"""
    idx_dir = vault_root / ".index"
    vec_file = idx_dir / "vectors.npz"
    vec_meta_file = idx_dir / "vectors_meta.json"
    if not (vec_file.exists() and vec_meta_file.exists() and embedding_client.is_configured()):
        return []
    q_vec = await embedding_client.embed_text(text)
    if not q_vec:
        return []
    q_arr = np.array(q_vec, dtype=np.float32)
    q_norm = float(np.linalg.norm(q_arr))
    if q_norm <= 0:
        return []
    q_arr = q_arr / q_norm
    mat = np.load(vec_file)["embeddings"]
    paths = json.loads(vec_meta_file.read_text(encoding="utf-8")).get("paths") or []
    if len(paths) != mat.shape[0]:
        return []
    sims = mat @ q_arr
    pages_by_path = {p["path"]: p["title"] for p in list_wiki_pages(vault_root)}
    out: List[Dict[str, Any]] = []
    for idx in np.argsort(-sims)[:top_n]:
        p = paths[int(idx)]
        out.append({"path": p, "title": pages_by_path.get(p, p), "cosine_sim": round(float(sims[int(idx)]), 4)})
    return out


async def call_llm_experiment(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.1,
    top_p: Optional[float] = None,
    max_tokens: int = 2048,
    thinking: bool = False,
) -> Dict[str, Any]:
    """独立直连上游模型网关，支持自由传 temperature / top_p / max_tokens / thinking 而不修改正式客户端。"""
    api_key = settings.resolved_llm_api_key
    if not api_key:
        raise RuntimeError("未检测到系统环境变量 ARK_API_KEY（或 LLM_API_KEY）。")

    url = llm_client._endpoint_url()
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    if url.endswith("/chat/completions"):
        payload: Dict[str, Any] = {
            "model": settings.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
    else:
        payload = {
            "model": settings.llm_model,
            "instructions": system_prompt,
            "input": [
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": user_prompt}],
                }
            ],
            "temperature": temperature,
            "max_output_tokens": max_tokens,
            "thinking": {"type": "enabled" if thinking else "disabled"},
        }

    if top_p is not None:
        payload["top_p"] = float(top_p)

    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=180.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code == 400 and "thinking" in payload:
            payload.pop("thinking", None)
            resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:320]}")
        data = resp.json()
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    text = _extract_responses_text(data)
    usage = data.get("usage") or {}
    return {
        "text": text,
        "elapsed_ms": elapsed_ms,
        "usage": usage,
    }


async def run_lab(args: argparse.Namespace) -> None:
    vault_root = settings.vault_path
    questions = args.q if args.q else DEFAULT_TEST_QUESTIONS
    profile_keys = args.profiles if args.profiles else ["baseline", "strict_concise"]

    for pk in profile_keys:
        if pk not in PROFILES:
            raise SystemExit(f"未知实验组 '{pk}'，可选：{', '.join(PROFILES.keys())}")

    all_pages = list_wiki_pages(vault_root)
    report_lines: List[str] = [
        "# RegWiki Prompt & 模型参数 A/B 调优对比报告",
        "",
        f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | 知识库：`{vault_root}`（共 {len(all_pages)} 篇百科）",
        f"> 对比实验组：{', '.join(profile_keys)} | Dry-Run：{args.dry_run}",
        "",
    ]

    for q_idx, q in enumerate(questions, start=1):
        print("=" * 88)
        print(f"[测试题 {q_idx}/{len(questions)}] {q}")
        print("=" * 88)
        report_lines.append(f"## 测试题 {q_idx}：{q}")
        report_lines.append("")

        # 1) 真实向量余弦相似度排查（可选，极适合评估 "666666" 这类无关输入）
        if args.show_vectors:
            sims = await inspect_vector_similarities(vault_root, q, top_n=8)
            if sims:
                print("\n[向量余弦相似度 Top 8]（当前线上拦截门槛 = 0.25）")
                report_lines.append("### 向量余弦相似度 Top 8（线上门槛 `> 0.25`）")
                for s in sims:
                    flag = "PASS(>0.25)" if s["cosine_sim"] > 0.25 else "DROP"
                    print(f"  - {s['cosine_sim']:.4f} [{flag}] {s['title']}")
                    report_lines.append(f"- `{s['cosine_sim']:.4f}` ({flag}) — {s['title']}")
                report_lines.append("")
            else:
                print("\n[向量余弦相似度] 未启用或未构建向量索引")

        # 2) 执行 1 次真实的检索与下钻（所有实验组共享同一份 prep 上下文，保证绝对公平对比）
        prep = await _prepare_query_context(
            vault_root=vault_root,
            question=q,
            include_repealed=args.include_repealed,
            budget=args.token_budget or settings.token_budget,
        )
        rw = prep["rewrite"]
        print(f"\n[Step 1 改写路由] normalized_intent = {rw.get('normalized_intent')}")
        print(f"                 search_queries    = {rw.get('search_queries')}")
        print(f"                 selected_titles   = {rw.get('selected_titles')}")
        print(
            f"[Step 2 检索下钻] empty={prep['empty']} | 命中百科={len(prep['packed_pages'])} 篇 "
            f"| 原始下钻={len(prep['drilldown']['hits'])} 组 | 喂料≈{prep['used_tokens']} tokens"
        )
        for p in prep["packed_pages"]:
            diag = p.get("diagnostics") or {}
            print(
                f"  - {p['title']} (rrf={p.get('rrf_score')}, bm25={diag.get('bm25_rank')}, "
                f"vec={diag.get('vector_rank')}, routed={diag.get('index_routed')}, hop={diag.get('graph_hop')})"
            )

        report_lines.extend(
            [
                "### 检索与喂料诊断",
                f"- 改写意图：`{rw.get('normalized_intent')}`",
                f"- 检索词：`{rw.get('search_queries')}`",
                f"- 路由标题：`{rw.get('selected_titles')}`",
                f"- 命中百科：**{len(prep['packed_pages'])} 篇** | 原始下钻：**{len(prep['drilldown']['hits'])} 组** | 喂料估算：**{prep['used_tokens']} tokens** | 触发空结果短路：**{prep['empty']}**",
                "",
            ]
        )

        if args.show_context and prep["user_prompt"]:
            print("\n[实际送给回答模型的 user_prompt 前 800 字预览]")
            print(prep["user_prompt"][:800])
            print("...(已截断)...")

        if args.dry_run:
            print("\n[dry-run 模式] 已跳过回答模型调用（0 回答 Token 消耗）。\n")
            continue

        if prep["empty"]:
            print("\n[空结果短路触发] 未命中任何百科与原始证据，线上直接返回零成本固定拒答文案，不调用回答模型。\n")
            report_lines.append("> 触发 `empty=True` 零成本短路，未调用回答模型。\n")
            continue

        # 3) 同一份证据下，逐个运行所选实验组并对比输出
        for pk in profile_keys:
            prof = PROFILES[pk]
            print(f"\n--- [{pk}] {prof['label']} (temp={prof['temperature']}, top_p={prof['top_p']}, max_tokens={prof['max_tokens']}) ---")
            try:
                res = await call_llm_experiment(
                    system_prompt=prof["system_prompt"],
                    user_prompt=prep["user_prompt"],
                    temperature=prof["temperature"],
                    top_p=prof["top_p"],
                    max_tokens=prof["max_tokens"],
                    thinking=prof["thinking"],
                )
                fixed_md, cited = _normalize_answer_wikilinks(res["text"], prep["packed_pages"], all_pages)
                cited_titles = [c["title"] for c in cited]
                print(f"[耗时 {res['elapsed_ms']} ms | 字数 {len(fixed_md)} | 实际引用 {len(cited_titles)} 篇: {cited_titles}]")
                print(fixed_md)

                report_lines.extend(
                    [
                        f"### 方案 `{pk}` — {prof['label']}",
                        f"- 参数：`temperature={prof['temperature']}` | `top_p={prof['top_p']}` | `max_tokens={prof['max_tokens']}`",
                        f"- 结果：耗时 `{res['elapsed_ms']} ms` | 字数 `{len(fixed_md)}` | 有效引用 `{len(cited_titles)}` 篇（{', '.join(cited_titles) or '无'}）",
                        "",
                        fixed_md,
                        "",
                    ]
                )
            except Exception as exc:
                print(f"[调用失败] {exc}")
                report_lines.append(f"### 方案 `{pk}` 调用失败\n> `{exc}`\n")

    if args.out and not args.no_report:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = PROJECT_ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n".join(report_lines), encoding="utf-8")
        print(f"\n✓ A/B 对比报告已保存至：{out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="RegWiki 零侵入 Prompt & 模型参数 A/B 调优沙盒")
    parser.add_argument("--q", action="append", help="指定测试问题（可重复传入多次，如 --q '666666' --q 'PPWR 第12条'）")
    parser.add_argument(
        "--profiles",
        nargs="+",
        help=f"指定参与对比的实验组，默认 baseline strict_concise；可选：{' '.join(PROFILES.keys())}",
    )
    parser.add_argument("--show-vectors", action="store_true", help="打印输入文本与百科的真实向量余弦相似度 Top 8")
    parser.add_argument("--show-context", action="store_true", help="打印实际喂给回答模型的 user_prompt 前 800 字")
    parser.add_argument("--dry-run", action="store_true", help="仅运行检索与向量诊断，不调用回答模型（省 Token）")
    parser.add_argument("--include-repealed", action="store_true", help="检索时包含已废止法规")
    parser.add_argument("--token-budget", type=int, default=None, help="覆盖默认上下文 token_budget")
    parser.add_argument(
        "--out",
        default="logs/prompt_lab_report.md",
        help="Markdown 对比报告输出路径（默认 logs/prompt_lab_report.md）",
    )
    parser.add_argument("--no-report", action="store_true", help="仅终端打印，不写出 Markdown 报告文件")
    args = parser.parse_args()
    asyncio.run(run_lab(args))


if __name__ == "__main__":
    main()

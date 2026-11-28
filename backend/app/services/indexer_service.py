from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import jieba
import numpy as np
from rank_bm25 import BM25Plus

from app.clients.ark_client import embedding_client
from app.repositories.vault_repo import append_daily_log, list_wiki_pages, now_timestamp

STOP_RE = re.compile(r"^[\s\W_]+$")


def tokenize_zh(text: str) -> List[str]:
    tokens = []
    for tok in jieba.cut_for_search(text.lower()):
        t = tok.strip()
        if not t or STOP_RE.match(t):
            continue
        tokens.append(t)
    return tokens


def compute_page_embed_hash(page: Dict[str, Any]) -> str:
    """Deterministic fingerprint of a wiki page's semantic content for staleness detection."""
    payload = (
        f"{page.get('title', '')}\n"
        f"{'、'.join(page.get('aliases') or [])}\n"
        f"{page.get('category', '')}\n"
        f"{(page.get('body') or '')[:3500]}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def get_index_sync_stats(vault_root: Path, pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compare current wiki pages against .index/bm25.json and vectors_meta.json."""
    idx_dir = vault_root / ".index"
    current_paths = {p["path"] for p in pages}
    current_hashes = {p["path"]: compute_page_embed_hash(p) for p in pages}

    bm25_indexed_paths: Set[str] = set()
    bm25_file = idx_dir / "bm25.json"
    if bm25_file.exists():
        try:
            bm25_data = json.loads(bm25_file.read_text(encoding="utf-8"))
            bm25_indexed_paths = {
                d["path"] for d in (bm25_data.get("docs") or []) if d.get("path") in current_paths
            }
        except Exception:
            pass

    vec_synced_paths: Set[str] = set()
    vec_built_at = ""
    vec_file = idx_dir / "vectors.npz"
    vec_meta_file = idx_dir / "vectors_meta.json"
    if vec_file.exists() and vec_meta_file.exists():
        try:
            vmeta = json.loads(vec_meta_file.read_text(encoding="utf-8"))
            vec_built_at = str(vmeta.get("built_at") or "")
            stored_paths = vmeta.get("paths") or []
            stored_hashes = vmeta.get("path_hashes") or {}
            for p in stored_paths:
                if p not in current_paths:
                    continue
                if stored_hashes:
                    if stored_hashes.get(p) == current_hashes.get(p):
                        vec_synced_paths.add(p)
                else:
                    vec_synced_paths.add(p)
        except Exception:
            pass

    vector_pending = max(0, len(current_paths) - len(vec_synced_paths))
    return {
        "bm25_indexed_count": len(bm25_indexed_paths),
        "vector_indexed_count": len(vec_synced_paths),
        "vector_pending_count": vector_pending,
        "vector_built_at": vec_built_at,
    }


def _prune_stale_vectors(vault_root: Path, valid_paths: Set[str]) -> None:
    """Keep vectors.npz in sync when wiki pages are deleted, avoiding ghost vector matches."""
    idx_dir = vault_root / ".index"
    vec_file = idx_dir / "vectors.npz"
    vec_meta_file = idx_dir / "vectors_meta.json"
    if not vec_file.exists() or not vec_meta_file.exists():
        return
    try:
        meta = json.loads(vec_meta_file.read_text(encoding="utf-8"))
        paths = meta.get("paths") or []
        stored_hashes = meta.get("path_hashes") or {}
        if not valid_paths or not paths:
            vec_file.unlink(missing_ok=True)
            vec_meta_file.unlink(missing_ok=True)
            return
        keep_indices = [i for i, p in enumerate(paths) if p in valid_paths]
        if len(keep_indices) == len(paths):
            return
        if not keep_indices:
            vec_file.unlink(missing_ok=True)
            vec_meta_file.unlink(missing_ok=True)
            return
        mat = np.load(vec_file)["embeddings"]
        if mat.shape[0] != len(paths):
            return
        pruned_mat = mat[keep_indices]
        pruned_paths = [paths[i] for i in keep_indices]
        pruned_hashes = {p: stored_hashes[p] for p in pruned_paths if p in stored_hashes}
        np.savez_compressed(vec_file, embeddings=pruned_mat)
        vec_meta_file.write_text(
            json.dumps(
                {"built_at": meta.get("built_at") or now_timestamp(), "paths": pruned_paths, "path_hashes": pruned_hashes},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass


def refresh_lightweight_index(vault_root: Path, log_event: bool = False) -> Dict[str, Any]:
    """Fast deterministic sync of BM25 + 2-hop Wikilink graph (zero LLM/network cost, ~20ms)."""
    pages = list_wiki_pages(vault_root)
    idx_dir = vault_root / ".index"
    idx_dir.mkdir(parents=True, exist_ok=True)

    bm25_docs = []
    for p in pages:
        boosted_text = " ".join(
            [p["title"]] * 3 + p["aliases"] * 3 + [p["summary"], p["body"]]
        )
        bm25_docs.append(
            {
                "path": p["path"],
                "title": p["title"],
                "category": p["category"],
                "status": p["status"],
                "aliases": p["aliases"],
                "tokens": tokenize_zh(boosted_text),
            }
        )

    (idx_dir / "bm25.json").write_text(
        json.dumps({"built_at": now_timestamp(), "docs": bm25_docs}, ensure_ascii=False),
        encoding="utf-8",
    )

    title_to_path = {p["title"]: p["path"] for p in pages}
    nodes = {}
    outbound: Dict[str, List[str]] = defaultdict(list)
    inbound: Dict[str, List[str]] = defaultdict(list)
    edges = []

    for p in pages:
        nodes[p["path"]] = {
            "path": p["path"],
            "title": p["title"],
            "category": p["category"],
            "type": p["type"],
            "subtype": p["subtype"],
            "status": p["status"],
            "confidence": p["confidence"],
            "contested": p["contested"],
            "aliases": p["aliases"],
            "sources": p["sources"],
            "summary": p["summary"],
        }
        seen_targets: Set[str] = set()
        for target_title in p["links"]:
            target_path = title_to_path.get(target_title)
            if target_path and target_path != p["path"] and target_path not in seen_targets:
                seen_targets.add(target_path)
                outbound[p["path"]].append(target_path)
                inbound[target_path].append(p["path"])
                edges.append({"source": p["path"], "target": target_path})

    (idx_dir / "graph.json").write_text(
        json.dumps(
            {
                "built_at": now_timestamp(),
                "nodes": nodes,
                "edges": edges,
                "outbound": dict(outbound),
                "inbound": dict(inbound),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    _prune_stale_vectors(vault_root, set(nodes.keys()))

    if log_event:
        append_daily_log(
            vault_root,
            action="index",
            title="自动同步轻量检索索引 (BM25 + 关联图谱)",
            details=[f"当前百科页面：{len(pages)} 篇 | 知识关联边：{len(edges)} 条"],
        )

    return {"pages": pages, "page_count": len(pages), "edge_count": len(edges)}


async def build_index(vault_root: Path, include_vectors: bool = True) -> Dict[str, Any]:
    """Step 4: Build hybrid index strictly on top of compiled wiki/ pages."""
    light = refresh_lightweight_index(vault_root, log_event=False)
    pages = light["pages"]
    edge_count = light["edge_count"]
    idx_dir = vault_root / ".index"

    vector_count = 0
    vector_note = "未启用或未检测到 ARK_API_KEY，已跳过（使用 BM25 + 2跳图检索）"
    vec_file = idx_dir / "vectors.npz"
    vec_meta_file = idx_dir / "vectors_meta.json"

    if not pages:
        vec_file.unlink(missing_ok=True)
        vec_meta_file.unlink(missing_ok=True)

    if include_vectors and embedding_client.is_configured() and pages:
        # 增量语义向量同步：加载既有向量矩阵与哈希，仅对新增或内容改动的百科调用 Embedding API
        cached_vectors: Dict[str, np.ndarray] = {}
        cached_hashes: Dict[str, str] = {}
        if vec_file.exists() and vec_meta_file.exists():
            try:
                old_meta = json.loads(vec_meta_file.read_text(encoding="utf-8"))
                old_paths = old_meta.get("paths") or []
                old_hashes = old_meta.get("path_hashes") or {}
                old_mat = np.load(vec_file)["embeddings"]
                if old_mat.shape[0] == len(old_paths):
                    for idx_i, p_path in enumerate(old_paths):
                        cached_vectors[p_path] = old_mat[idx_i]
                        if p_path in old_hashes:
                            cached_hashes[p_path] = old_hashes[p_path]
            except Exception:
                cached_vectors.clear()
                cached_hashes.clear()

        vectors: List[np.ndarray] = []
        paths_indexed: List[str] = []
        new_hashes: Dict[str, str] = {}
        reused_count = 0
        computed_count = 0
        errors: List[str] = []

        for p in pages:
            p_path = p["path"]
            cur_hash = compute_page_embed_hash(p)
            # 若内容指纹一致且已有缓存向量，直接复用（零 API 消耗）
            if p_path in cached_vectors and cached_hashes.get(p_path) == cur_hash:
                vectors.append(cached_vectors[p_path])
                paths_indexed.append(p_path)
                new_hashes[p_path] = cur_hash
                reused_count += 1
                continue

            embed_input = (
                f"标题：{p['title']}\n"
                f"别名：{'、'.join(p['aliases'])}\n"
                f"分类：{p['category']}\n\n"
                f"{p['body'][:3500]}"
            )
            try:
                vec = await embedding_client.embed_text(embed_input)
                if vec:
                    arr_1 = np.array(vec, dtype=np.float32)
                    norm_1 = float(np.linalg.norm(arr_1))
                    if norm_1 > 0:
                        arr_1 = arr_1 / norm_1
                    vectors.append(arr_1)
                    paths_indexed.append(p_path)
                    new_hashes[p_path] = cur_hash
                    computed_count += 1
            except Exception as e:
                errors.append(f"{p['title']}: {e}")
                if len(errors) >= 2 and computed_count == 0 and reused_count == 0:
                    break

        if vectors:
            arr = np.vstack(vectors).astype(np.float32)
            norms = np.linalg.norm(arr, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            arr = arr / norms
            np.savez_compressed(vec_file, embeddings=arr)
            vec_meta_file.write_text(
                json.dumps(
                    {"built_at": now_timestamp(), "paths": paths_indexed, "path_hashes": new_hashes},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            vector_count = len(paths_indexed)
            if computed_count == 0 and reused_count > 0:
                vector_note = f"全部 {vector_count} 篇语义向量均为最新（直接复用，0 次模型调用，dim={arr.shape[1]}）"
            elif reused_count > 0:
                vector_note = f"增量同步完成：新增/更新 {computed_count} 篇，复用已有 {reused_count} 篇（共 {vector_count} 篇，dim={arr.shape[1]}）"
            else:
                vector_note = f"已构建 {vector_count} 篇百科语义向量（dim={arr.shape[1]}）"
            if errors:
                vector_note += f"，另有 {len(errors)} 篇跳过"
        elif errors:
            vector_note = f"向量构建失败，已降级为关键词 + 关联检索（{errors[0][:120]}）"

    append_daily_log(
        vault_root,
        action="index",
        title="重建 Wiki 混合检索索引",
        details=[
            f"Wiki 页面数：{len(pages)} 篇 | Wikilink 边数：{edge_count} 条",
            f"BM25 索引：已更新 | 向量索引：{vector_note}",
        ],
    )

    return {
        "page_count": len(pages),
        "edge_count": edge_count,
        "vector_count": vector_count,
        "vector_note": vector_note,
        "built_at": now_timestamp(),
    }


def load_graph(vault_root: Path) -> Dict[str, Any]:
    g_file = vault_root / ".index" / "graph.json"
    if not g_file.exists():
        return {"nodes": {}, "edges": [], "outbound": {}, "inbound": {}}
    return json.loads(g_file.read_text(encoding="utf-8"))


async def hybrid_search(
    vault_root: Path,
    queries: List[str],
    index_routed_titles: Optional[List[str]] = None,
    top_k: int = 8,
    include_repealed: bool = False,
) -> List[Dict[str, Any]]:
    idx_dir = vault_root / ".index"
    bm25_file = idx_dir / "bm25.json"
    graph_file = idx_dir / "graph.json"

    if not bm25_file.exists() or not graph_file.exists():
        await build_index(vault_root, include_vectors=False)

    bm25_data = json.loads(bm25_file.read_text(encoding="utf-8"))
    graph_data = json.loads(graph_file.read_text(encoding="utf-8"))
    docs = bm25_data.get("docs") or []
    if not docs:
        return []

    # 过滤掉磁盘上已不存在的幽灵页面，防索引漂移
    docs = [d for d in docs if (vault_root / d["path"]).exists()]
    if not docs:
        return []

    nodes = {p: info for p, info in (graph_data.get("nodes") or {}).items() if (vault_root / p).exists()}
    outbound = graph_data.get("outbound") or {}
    inbound = graph_data.get("inbound") or {}

    # 使用 BM25Plus（IDF 恒为正），彻底解决 1~2 篇小语料冷启动时 BM25Okapi 负分零召回问题
    bm25 = BM25Plus([d["tokens"] or ["empty"] for d in docs])
    bm25_scores = np.zeros(len(docs), dtype=np.float64)
    query_token_set: Set[str] = set()
    for q in queries:
        q_tokens = tokenize_zh(q)
        if q_tokens:
            query_token_set.update(q_tokens)
            bm25_scores += np.array(bm25.get_scores(q_tokens), dtype=np.float64)

    # BM25Plus 有常数基线分 delta=1.0，仅保留至少命中 1 个查询词的文档，避免无关文档因基线分误入选
    bm25_order = []
    for i in np.argsort(-bm25_scores):
        if bm25_scores[i] <= 0:
            continue
        doc_tokens = set(docs[i].get("tokens") or [])
        if query_token_set and (doc_tokens & query_token_set):
            bm25_order.append((docs[i]["path"], float(bm25_scores[i])))

    vec_order: List[Tuple[str, float]] = []
    vec_file = idx_dir / "vectors.npz"
    vec_meta_file = idx_dir / "vectors_meta.json"
    if vec_file.exists() and vec_meta_file.exists() and embedding_client.is_configured():
        try:
            q_vec = await embedding_client.embed_text(" ".join(queries))
            if q_vec:
                q_arr = np.array(q_vec, dtype=np.float32)
                q_norm = np.linalg.norm(q_arr)
                if q_norm > 0:
                    q_arr = q_arr / q_norm
                    mat = np.load(vec_file)["embeddings"]
                    vec_paths = json.loads(vec_meta_file.read_text(encoding="utf-8")).get("paths") or []
                    if len(vec_paths) == mat.shape[0]:
                        sims = mat @ q_arr
                        vec_order = [
                            (vec_paths[i], float(sims[i]))
                            for i in np.argsort(-sims)
                            if sims[i] > 0.25
                        ]
        except Exception:
            pass

    title_to_path = {info["title"]: path for path, info in nodes.items()}
    routed_paths: List[str] = []
    for t in (index_routed_titles or []):
        p = title_to_path.get(t)
        if p and p not in routed_paths:
            routed_paths.append(p)

    rrf_k = 60.0
    scores: Dict[str, float] = defaultdict(float)
    diag: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"bm25_rank": None, "vector_rank": None, "index_routed": False, "graph_hop": 0}
    )

    for rank, (path, _) in enumerate(bm25_order[:15], start=1):
        scores[path] += 1.0 / (rrf_k + rank)
        diag[path]["bm25_rank"] = rank

    for rank, (path, _) in enumerate(vec_order[:15], start=1):
        scores[path] += 1.0 / (rrf_k + rank)
        diag[path]["vector_rank"] = rank

    for rank, path in enumerate(routed_paths[:10], start=1):
        scores[path] += 1.5 / (rrf_k + rank)
        diag[path]["index_routed"] = True

    seeds = sorted(scores.items(), key=lambda x: -x[1])[:4]
    for seed_path, seed_score in seeds:
        neighbors_1 = set(outbound.get(seed_path, [])) | set(inbound.get(seed_path, []))
        for n1 in neighbors_1:
            if n1 == seed_path:
                continue
            scores[n1] += seed_score * 0.6
            if diag[n1]["graph_hop"] == 0:
                diag[n1]["graph_hop"] = 1
            neighbors_2 = set(outbound.get(n1, [])) | set(inbound.get(n1, []))
            for n2 in neighbors_2:
                if n2 in (seed_path, n1):
                    continue
                scores[n2] += seed_score * 0.3
                if diag[n2]["graph_hop"] == 0:
                    diag[n2]["graph_hop"] = 2

    results: List[Dict[str, Any]] = []
    for path, sc in sorted(scores.items(), key=lambda x: -x[1]):
        node = nodes.get(path)
        if not node:
            continue
        if not include_repealed and node.get("status") == "repealed":
            continue
        results.append({**node, "rrf_score": round(sc, 5), "diagnostics": diag[path]})
        if len(results) >= top_k:
            break

    return results

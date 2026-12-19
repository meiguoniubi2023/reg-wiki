from __future__ import annotations

import asyncio
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import jieba
import numpy as np
from rank_bm25 import BM25Plus

from app.clients.ark_client import embedding_client
from app.core.config import settings
from app.repositories.vault_repo import (
    append_daily_log,
    list_wiki_pages,
    normalize_timestamp_iso,
    now_timestamp,
)

STOP_RE = re.compile(r"^[\s\W_]+$")

# ---------------------------------------------------------------------------
# 进程级检索索引内存常驻缓存（按文件 mtime_ns + size 自动热更新）
# 彻底消除高并发前台搜索时重复读盘、反复解析 JSON 与重建 BM25Plus 的开销
# ---------------------------------------------------------------------------
_INDEX_CACHE_LOCK = threading.Lock()
_INDEX_MEM_CACHE: Dict[str, Dict[str, Any]] = {}

# Query Embedding 短期 LRU 缓存（减少热点/重复检索词的向量 API 重复调用）
_QUERY_EMBED_CACHE_MAX = 256
_QUERY_EMBED_CACHE_TTL_SEC = 600.0
_QUERY_EMBED_CACHE: "OrderedDict[Tuple[str, str], Tuple[float, np.ndarray]]" = OrderedDict()


def _file_sig(path: Path) -> Optional[Tuple[int, int]]:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def invalidate_index_cache(vault_root: Optional[Path] = None) -> None:
    """Clear cached in-memory BM25/graph/vector structures (for index rebuilds or tests)."""
    with _INDEX_CACHE_LOCK:
        if vault_root is None:
            _INDEX_MEM_CACHE.clear()
            _QUERY_EMBED_CACHE.clear()
        else:
            _INDEX_MEM_CACHE.pop(str(vault_root.resolve()), None)


def _get_or_reload_index_bundle(vault_root: Path) -> Dict[str, Any]:
    """Load BM25Plus, graph, and vector matrix into memory; hot-reload automatically on mtime change."""
    vkey = str(vault_root.resolve())
    idx_dir = vault_root / ".index"
    bm25_file = idx_dir / "bm25.json"
    graph_file = idx_dir / "graph.json"
    vec_file = idx_dir / "vectors.npz"
    vec_meta_file = idx_dir / "vectors_meta.json"

    bm25_sig = _file_sig(bm25_file)
    graph_sig = _file_sig(graph_file)
    vec_f_sig = _file_sig(vec_file)
    vec_m_sig = _file_sig(vec_meta_file)
    vec_sig = (vec_f_sig, vec_m_sig) if (vec_f_sig and vec_m_sig) else None

    with _INDEX_CACHE_LOCK:
        entry = _INDEX_MEM_CACHE.get(vkey)
        if entry is None:
            entry = {}
            _INDEX_MEM_CACHE[vkey] = entry

        # Snapshot existing cached parts to avoid holding lock across disk I/O
        need_bm25 = entry.get("bm25_sig") != bm25_sig
        need_graph = entry.get("graph_sig") != graph_sig
        need_vec = entry.get("vec_sig") != vec_sig
        if not (need_bm25 or need_graph or need_vec):
            return dict(entry)

    # Disk I/O & BM25Plus build outside the lock so concurrent readers of other vaults aren't blocked
    new_bm25_part: Optional[Dict[str, Any]] = None
    if need_bm25:
        if bm25_sig is not None:
            bm25_data = json.loads(bm25_file.read_text(encoding="utf-8"))
            docs = bm25_data.get("docs") or []
            bm25_obj = BM25Plus([d["tokens"] or ["empty"] for d in docs]) if docs else None
            doc_token_sets = [frozenset(d.get("tokens") or []) for d in docs]
            new_bm25_part = {
                "bm25_sig": bm25_sig,
                "docs": docs,
                "bm25_obj": bm25_obj,
                "doc_token_sets": doc_token_sets,
            }
        else:
            new_bm25_part = {
                "bm25_sig": None,
                "docs": [],
                "bm25_obj": None,
                "doc_token_sets": [],
            }

    new_graph_part: Optional[Dict[str, Any]] = None
    if need_graph:
        if graph_sig is not None:
            graph_data = json.loads(graph_file.read_text(encoding="utf-8"))
            nodes = graph_data.get("nodes") or {}
            title_to_path = {info["title"]: path for path, info in nodes.items() if info.get("title")}
            new_graph_part = {
                "graph_sig": graph_sig,
                "graph_data": graph_data,
                "nodes": nodes,
                "outbound": graph_data.get("outbound") or {},
                "inbound": graph_data.get("inbound") or {},
                "title_to_path": title_to_path,
            }
        else:
            new_graph_part = {
                "graph_sig": None,
                "graph_data": {"nodes": {}, "edges": [], "outbound": {}, "inbound": {}},
                "nodes": {},
                "outbound": {},
                "inbound": {},
                "title_to_path": {},
            }

    new_vec_part: Optional[Dict[str, Any]] = None
    if need_vec:
        if vec_sig is not None:
            try:
                vmeta = json.loads(vec_meta_file.read_text(encoding="utf-8"))
                with np.load(vec_file) as npz:
                    mat = np.array(npz["embeddings"], dtype=np.float32, copy=True)
                new_vec_part = {
                    "vec_sig": vec_sig,
                    "vec_mat": mat,
                    "vec_paths": vmeta.get("paths") or [],
                    "vec_model": str(vmeta.get("embedding_model") or "").strip(),
                }
            except Exception:
                new_vec_part = {
                    "vec_sig": None,
                    "vec_mat": None,
                    "vec_paths": [],
                    "vec_model": "",
                }
        else:
            new_vec_part = {
                "vec_sig": None,
                "vec_mat": None,
                "vec_paths": [],
                "vec_model": "",
            }

    with _INDEX_CACHE_LOCK:
        entry = _INDEX_MEM_CACHE.setdefault(vkey, {})
        if new_bm25_part is not None:
            entry.update(new_bm25_part)
        if new_graph_part is not None:
            entry.update(new_graph_part)
        if new_vec_part is not None:
            entry.update(new_vec_part)
        return dict(entry)


def warm_index_cache(vault_root: Path) -> None:
    """Pre-load BM25/graph/vector indexes into memory at startup so first search has zero cold-load cost."""
    try:
        idx_dir = vault_root / ".index"
        if (idx_dir / "bm25.json").exists() or (idx_dir / "graph.json").exists():
            _get_or_reload_index_bundle(vault_root)
    except Exception:
        pass


def _get_cached_query_embedding(model_name: str, query_text: str) -> Optional[np.ndarray]:
    key = (model_name, re.sub(r"\s+", " ", query_text.strip().lower()))
    now = time.monotonic()
    with _INDEX_CACHE_LOCK:
        hit = _QUERY_EMBED_CACHE.get(key)
        if not hit:
            return None
        ts, vec = hit
        if (now - ts) > _QUERY_EMBED_CACHE_TTL_SEC:
            _QUERY_EMBED_CACHE.pop(key, None)
            return None
        _QUERY_EMBED_CACHE.move_to_end(key)
        return vec


def _put_cached_query_embedding(model_name: str, query_text: str, vec: np.ndarray) -> None:
    key = (model_name, re.sub(r"\s+", " ", query_text.strip().lower()))
    with _INDEX_CACHE_LOCK:
        _QUERY_EMBED_CACHE[key] = (time.monotonic(), vec)
        _QUERY_EMBED_CACHE.move_to_end(key)
        while len(_QUERY_EMBED_CACHE) > _QUERY_EMBED_CACHE_MAX:
            _QUERY_EMBED_CACHE.popitem(last=False)


def _current_embedding_model() -> str:
    return settings.embedding_model.strip()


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
    if "body" not in page and page.get("embed_hash"):
        return str(page["embed_hash"])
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
            vec_built_at = normalize_timestamp_iso(vmeta.get("built_at") or "")
            stored_model = str(vmeta.get("embedding_model") or "").strip()
            cur_model = _current_embedding_model()
            model_mismatch = bool(stored_model and cur_model and stored_model != cur_model)
            if not model_mismatch:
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
        pruned_payload: Dict[str, Any] = {
            "built_at": meta.get("built_at") or now_timestamp(),
            "paths": pruned_paths,
            "path_hashes": pruned_hashes,
        }
        if meta.get("embedding_model"):
            pruned_payload["embedding_model"] = str(meta["embedding_model"])
        vec_meta_file.write_text(
            json.dumps(pruned_payload, ensure_ascii=False),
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

    bm25_tmp = idx_dir / "bm25.json.tmp"
    bm25_tmp.write_text(
        json.dumps({"built_at": now_timestamp(), "docs": bm25_docs}, ensure_ascii=False),
        encoding="utf-8",
    )
    bm25_tmp.replace(idx_dir / "bm25.json")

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

    graph_tmp = idx_dir / "graph.json.tmp"
    graph_tmp.write_text(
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
    graph_tmp.replace(idx_dir / "graph.json")

    _prune_stale_vectors(vault_root, set(nodes.keys()))
    invalidate_index_cache(vault_root)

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
        # 增量语义向量同步：加载既有向量矩阵与哈希，仅对新增或内容改动的百科调用 Embedding API；
        # 若检测到切换了不同向量模型（embedding_model 变化），自动放弃旧空间向量并全量重建。
        cur_model = _current_embedding_model()
        cached_vectors: Dict[str, np.ndarray] = {}
        cached_hashes: Dict[str, str] = {}
        switched_from_model = ""
        if vec_file.exists() and vec_meta_file.exists():
            try:
                old_meta = json.loads(vec_meta_file.read_text(encoding="utf-8"))
                stored_model = str(old_meta.get("embedding_model") or "").strip()
                if stored_model and cur_model and stored_model != cur_model:
                    switched_from_model = stored_model
                else:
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

        async def _compute_vectors(use_cache: bool) -> Tuple[List[np.ndarray], List[str], Dict[str, str], int, int, List[str], bool]:
            vecs: List[np.ndarray] = []
            p_indexed: List[str] = []
            n_hashes: Dict[str, str] = {}
            reused = 0
            computed = 0
            errs: List[str] = []
            expected_dim: Optional[int] = None
            dim_mismatch = False

            for p in pages:
                p_path = p["path"]
                cur_hash = compute_page_embed_hash(p)
                if use_cache and p_path in cached_vectors and cached_hashes.get(p_path) == cur_hash:
                    c_vec = cached_vectors[p_path]
                    if expected_dim is None:
                        expected_dim = int(c_vec.shape[0])
                    elif int(c_vec.shape[0]) != expected_dim:
                        dim_mismatch = True
                        break
                    vecs.append(c_vec)
                    p_indexed.append(p_path)
                    n_hashes[p_path] = cur_hash
                    reused += 1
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
                        if expected_dim is None:
                            expected_dim = int(arr_1.shape[0])
                        elif int(arr_1.shape[0]) != expected_dim:
                            dim_mismatch = True
                            break
                        norm_1 = float(np.linalg.norm(arr_1))
                        if norm_1 > 0:
                            arr_1 = arr_1 / norm_1
                        vecs.append(arr_1)
                        p_indexed.append(p_path)
                        n_hashes[p_path] = cur_hash
                        computed += 1
                except Exception as e:
                    errs.append(f"{p['title']}: {e}")
                    if len(errs) >= 2 and computed == 0 and reused == 0:
                        break
            return vecs, p_indexed, n_hashes, reused, computed, errs, dim_mismatch

        vectors, paths_indexed, new_hashes, reused_count, computed_count, errors, dim_mismatch = await _compute_vectors(
            use_cache=bool(cached_vectors)
        )
        # 兼容历史无 embedding_model 标记的旧缓存：若新旧模型维度冲突，自动清缓存全量重算
        if dim_mismatch and cached_vectors:
            switched_from_model = switched_from_model or "旧向量维度"
            vectors, paths_indexed, new_hashes, reused_count, computed_count, errors, _ = await _compute_vectors(
                use_cache=False
            )

        if vectors:
            arr = np.vstack(vectors).astype(np.float32)
            norms = np.linalg.norm(arr, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            arr = arr / norms
            np.savez_compressed(vec_file, embeddings=arr)
            vec_meta_tmp = idx_dir / "vectors_meta.json.tmp"
            vec_meta_tmp.write_text(
                json.dumps(
                    {
                        "built_at": now_timestamp(),
                        "embedding_model": cur_model,
                        "paths": paths_indexed,
                        "path_hashes": new_hashes,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            vec_meta_tmp.replace(vec_meta_file)
            invalidate_index_cache(vault_root)
            vector_count = len(paths_indexed)
            if switched_from_model:
                vector_note = f"检测到向量模型变更（{switched_from_model} -> {cur_model}），已全量重建 {vector_count} 篇语义向量（dim={arr.shape[1]}）"
            elif computed_count == 0 and reused_count > 0:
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


async def upsert_single_page_vector(vault_root: Path, rel_path: str) -> Dict[str, Any]:
    """
    Incrementally compute and upsert the embedding vector for ONLY the specified single wiki page.
    Leaves any other pending/un-synced pages untouched so single-page writeback never triggers
    unexpected bulk embedding calls across the rest of the vault.
    """
    norm_rel = rel_path.replace("\\", "/").lstrip("/")
    if not embedding_client.is_configured():
        return {"synced": False, "computed": 0, "reason": "embedding_not_configured"}

    pages = list_wiki_pages(vault_root)
    target_page = next((p for p in pages if p["path"] == norm_rel), None)
    if not target_page:
        return {"synced": False, "computed": 0, "reason": "page_not_found"}

    idx_dir = vault_root / ".index"
    idx_dir.mkdir(parents=True, exist_ok=True)
    vec_file = idx_dir / "vectors.npz"
    vec_meta_file = idx_dir / "vectors_meta.json"
    cur_model = _current_embedding_model()

    existing_paths: List[str] = []
    existing_hashes: Dict[str, str] = {}
    existing_mat: Optional[np.ndarray] = None

    if vec_file.exists() and vec_meta_file.exists():
        try:
            old_meta = json.loads(vec_meta_file.read_text(encoding="utf-8"))
            stored_model = str(old_meta.get("embedding_model") or "").strip()
            if stored_model and cur_model and stored_model != cur_model:
                return {"synced": False, "computed": 0, "reason": "embedding_model_mismatch"}
            loaded_paths = list(old_meta.get("paths") or [])
            loaded_hashes = dict(old_meta.get("path_hashes") or {})
            loaded_mat = np.load(vec_file)["embeddings"]
            if loaded_mat.ndim == 2 and loaded_mat.shape[0] == len(loaded_paths):
                existing_paths = loaded_paths
                existing_hashes = loaded_hashes
                existing_mat = loaded_mat
        except Exception:
            existing_paths = []
            existing_hashes = {}
            existing_mat = None

    embed_input = (
        f"标题：{target_page['title']}\n"
        f"别名：{'、'.join(target_page['aliases'])}\n"
        f"分类：{target_page['category']}\n\n"
        f"{target_page['body'][:3500]}"
    )
    vec = await embedding_client.embed_text(embed_input)
    if not vec:
        return {"synced": False, "computed": 0, "reason": "empty_embedding"}

    arr = np.array(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm > 0:
        arr = arr / norm

    cur_hash = compute_page_embed_hash(target_page)
    if existing_mat is not None and existing_mat.shape[0] > 0:
        if int(existing_mat.shape[1]) != int(arr.shape[0]):
            return {"synced": False, "computed": 0, "reason": "dimension_mismatch"}
        if norm_rel in existing_paths:
            idx = existing_paths.index(norm_rel)
            new_mat = existing_mat.copy()
            new_mat[idx] = arr
            new_paths = existing_paths
        else:
            new_mat = np.vstack([existing_mat, arr.reshape(1, -1)])
            new_paths = existing_paths + [norm_rel]
    else:
        new_mat = arr.reshape(1, -1)
        new_paths = [norm_rel]

    existing_hashes[norm_rel] = cur_hash
    # Filter hashes strictly to paths stored in matrix
    new_hashes = {p: existing_hashes[p] for p in new_paths if p in existing_hashes}

    np.savez_compressed(vec_file, embeddings=new_mat)
    vec_meta_payload: Dict[str, Any] = {
        "built_at": now_timestamp(),
        "paths": new_paths,
        "path_hashes": new_hashes,
    }
    if cur_model:
        vec_meta_payload["embedding_model"] = cur_model
    vec_meta_tmp = idx_dir / "vectors_meta.json.tmp"
    vec_meta_tmp.write_text(json.dumps(vec_meta_payload, ensure_ascii=False), encoding="utf-8")
    vec_meta_tmp.replace(vec_meta_file)
    invalidate_index_cache(vault_root)
    return {
        "synced": True,
        "computed": 1,
        "reused": max(0, len(new_paths) - 1),
        "vector_count": len(new_paths),
    }


def load_graph(vault_root: Path) -> Dict[str, Any]:
    bundle = _get_or_reload_index_bundle(vault_root)
    return bundle.get("graph_data") or {"nodes": {}, "edges": [], "outbound": {}, "inbound": {}}


def _hybrid_search_bm25_sync(
    vault_root: Path,
    queries: List[str],
) -> Tuple[Dict[str, Any], List[Tuple[str, float]]]:
    """Thread-pool worker: load/reuse in-memory index bundle and compute BM25 rankings."""
    bundle = _get_or_reload_index_bundle(vault_root)
    docs = bundle.get("docs") or []
    bm25 = bundle.get("bm25_obj")
    doc_token_sets = bundle.get("doc_token_sets") or []
    if not docs or bm25 is None:
        return bundle, []

    bm25_scores = np.zeros(len(docs), dtype=np.float64)
    query_token_set: Set[str] = set()
    for q in queries:
        q_tokens = tokenize_zh(q)
        if q_tokens:
            query_token_set.update(q_tokens)
            bm25_scores += np.array(bm25.get_scores(q_tokens), dtype=np.float64)

    # BM25Plus 有常数基线分 delta=1.0，仅保留至少命中 1 个查询词的文档，避免无关文档因基线分误入选
    bm25_order: List[Tuple[str, float]] = []
    if query_token_set:
        for i in np.argsort(-bm25_scores):
            if bm25_scores[i] <= 0:
                continue
            if doc_token_sets[i] & query_token_set:
                bm25_order.append((docs[i]["path"], float(bm25_scores[i])))
    return bundle, bm25_order


def _hybrid_search_fuse_sync(
    vault_root: Path,
    bundle: Dict[str, Any],
    bm25_order: List[Tuple[str, float]],
    q_arr: Optional[np.ndarray],
    index_routed_titles: Optional[List[str]],
    top_k: int,
    include_repealed: bool,
    min_vector_sim: Optional[float],
) -> List[Dict[str, Any]]:
    """Thread-pool worker: vector dot-product + RRF fusion + 2-hop graph expansion + ghost-page guard."""
    nodes = bundle.get("nodes") or {}
    outbound = bundle.get("outbound") or {}
    inbound = bundle.get("inbound") or {}
    title_to_path = bundle.get("title_to_path") or {}

    vec_order: List[Tuple[str, float]] = []
    mat = bundle.get("vec_mat")
    vec_paths = bundle.get("vec_paths") or []
    if (
        q_arr is not None
        and mat is not None
        and mat.ndim == 2
        and len(vec_paths) == mat.shape[0]
        and mat.shape[1] == q_arr.shape[0]
    ):
        raw_sim_thr = settings.query_min_vector_sim if min_vector_sim is None else min_vector_sim
        sim_thr = max(0.25, min(0.65, float(raw_sim_thr)))
        sims = mat @ q_arr
        vec_order = [
            (vec_paths[i], float(sims[i]))
            for i in np.argsort(-sims)
            if sims[i] >= sim_thr
        ]

    routed_paths: List[str] = []
    for t in (index_routed_titles or []):
        p = title_to_path.get(t)
        if p and p not in routed_paths:
            routed_paths.append(p)

    rrf_k = 60.0
    scores: Dict[str, float] = defaultdict(float)
    diag: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"bm25_rank": None, "vector_rank": None, "vector_sim": None, "index_routed": False, "graph_hop": 0}
    )

    for rank, (path, _) in enumerate(bm25_order[:15], start=1):
        scores[path] += 1.0 / (rrf_k + rank)
        diag[path]["bm25_rank"] = rank

    for rank, (path, sim_val) in enumerate(vec_order[:15], start=1):
        scores[path] += 1.0 / (rrf_k + rank)
        diag[path]["vector_rank"] = rank
        diag[path]["vector_sim"] = round(sim_val, 4)

    for rank, path in enumerate(routed_paths[:10], start=1):
        scores[path] += 1.5 / (rrf_k + rank)
        diag[path]["index_routed"] = True

    direct_scores = dict(scores)
    seeds = sorted(direct_scores.items(), key=lambda x: -x[1])[:4]
    if getattr(settings, "query_graph_legacy_scoring", False):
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
    else:
        # Bounded, path-deduplicated graph expansion:
        # 1) Each neighbor is scored at most once per seed (never compounded across duplicate 2-hop paths).
        # 2) Per-node graph bonus is capped relative to the strongest direct hit so dense legacy hub pages
        #    can never crowd out a newly published / directly matched top-ranked page.
        max_direct = max(direct_scores.values()) if direct_scores else 0.0
        graph_cap = max_direct * 0.35
        graph_bonus: Dict[str, float] = defaultdict(float)
        for seed_path, seed_score in seeds:
            n1_set = (set(outbound.get(seed_path, [])) | set(inbound.get(seed_path, []))) - {seed_path}
            n2_set: Set[str] = set()
            for n1 in n1_set:
                graph_bonus[n1] += seed_score * 0.25
                if diag[n1]["graph_hop"] == 0:
                    diag[n1]["graph_hop"] = 1
                n2_set.update(outbound.get(n1, []))
                n2_set.update(inbound.get(n1, []))
            n2_set.discard(seed_path)
            n2_set -= n1_set
            for n2 in n2_set:
                graph_bonus[n2] += seed_score * 0.10
                if diag[n2]["graph_hop"] == 0:
                    diag[n2]["graph_hop"] = 2
        for path, bonus in graph_bonus.items():
            d_sc = direct_scores.get(path, 0.0)
            capped_bonus = min(bonus, graph_cap)
            if max_direct > 0.0 and d_sc < max_direct:
                # Graph expansion boosts related neighbors into the candidate set,
                # but never lets a lower-direct hub leapfrog the strongest direct hit.
                scores[path] = min(d_sc + capped_bonus, max_direct * 0.95)
            else:
                scores[path] = d_sc + capped_bonus

    results: List[Dict[str, Any]] = []
    for path, sc in sorted(scores.items(), key=lambda x: (-x[1], -direct_scores.get(x[0], 0.0))):
        node = nodes.get(path)
        if not node:
            continue
        if not include_repealed and node.get("status") == "repealed":
            continue
        # 仅对最终入围的 Top-K 做轻量化磁盘存在性兜底（O(top_k) 替代 O(N)），防手工删页造成幽灵命中
        if not (vault_root / path).exists():
            continue
        results.append({**node, "rrf_score": round(sc, 5), "diagnostics": diag[path]})
        if len(results) >= top_k:
            break

    return results


async def hybrid_search(
    vault_root: Path,
    queries: List[str],
    index_routed_titles: Optional[List[str]] = None,
    top_k: int = 8,
    include_repealed: bool = False,
    min_vector_sim: Optional[float] = None,
) -> List[Dict[str, Any]]:
    idx_dir = vault_root / ".index"
    bm25_file = idx_dir / "bm25.json"
    graph_file = idx_dir / "graph.json"

    if not bm25_file.exists() or not graph_file.exists():
        await build_index(vault_root, include_vectors=False)

    bundle, bm25_order = await asyncio.to_thread(_hybrid_search_bm25_sync, vault_root, queries)
    if not (bundle.get("docs") or []):
        return []

    q_arr: Optional[np.ndarray] = None
    mat = bundle.get("vec_mat")
    stored_model = str(bundle.get("vec_model") or "").strip()
    cur_model = _current_embedding_model()
    if (
        mat is not None
        and embedding_client.is_configured()
        and not (stored_model and cur_model and stored_model != cur_model)
    ):
        try:
            q_text = " ".join(queries)
            q_arr = _get_cached_query_embedding(cur_model, q_text)
            if q_arr is None:
                q_vec = await embedding_client.embed_text(q_text)
                if q_vec:
                    arr_1 = np.array(q_vec, dtype=np.float32)
                    q_norm = float(np.linalg.norm(arr_1))
                    if q_norm > 0:
                        q_arr = arr_1 / q_norm
                        _put_cached_query_embedding(cur_model, q_text, q_arr)
        except Exception:
            q_arr = None

    return await asyncio.to_thread(
        _hybrid_search_fuse_sync,
        vault_root,
        bundle,
        bm25_order,
        q_arr,
        index_routed_titles,
        top_k,
        include_repealed,
        min_vector_sim,
    )

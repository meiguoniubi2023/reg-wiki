"""Pure-local, offline, lazy-loaded OCR service (RapidOCR ONNX) with table-layout reconstruction."""
from __future__ import annotations

import statistics
from typing import Any, Dict, List, Optional

from app.core.logging import logger

_OCR_ENGINE: Any = None
_OCR_LOAD_FAILED = False


def _get_ocr_engine() -> Optional[Any]:
    """Lazily initialize RapidOCR only on the first document that actually contains content images."""
    global _OCR_ENGINE, _OCR_LOAD_FAILED
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE
    if _OCR_LOAD_FAILED:
        return None
    try:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
        logger.info("Local offline RapidOCR engine initialized (lazy-loaded on demand).")
        return _OCR_ENGINE
    except Exception as exc:
        _OCR_LOAD_FAILED = True
        logger.warning("RapidOCR unavailable, image OCR skipped cleanly: %s", exc)
        return None


def _escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br/>").strip()


def _join_cell_parts(existing: str, extra: str) -> str:
    if not existing:
        return extra
    if not extra:
        return existing
    # 中英文无缝续行：若前后均为 ASCII 单词加空格，否则直接拼接
    if existing[-1].isascii() and existing[-1].isalnum() and extra[0].isascii() and extra[0].isalnum():
        return f"{existing} {extra}"
    return f"{existing}{extra}"


def _reconstruct_markdown(ocr_items: List[Dict[str, Any]]) -> str:
    """Reconstruct OCR text boxes into a Markdown table (for milestone/tabular screenshots) or clean lines."""
    if not ocr_items:
        return ""

    heights = [it["h"] for it in ocr_items if it["h"] > 0]
    median_h = statistics.median(heights) if heights else 20.0
    row_tol = max(10.0, median_h * 0.65)

    # 1. 按 Y 中心聚类为视觉行
    sorted_items = sorted(ocr_items, key=lambda x: (x["y_mid"], x["x_left"]))
    visual_rows: List[List[Dict[str, Any]]] = []
    row_y_mids: List[float] = []

    for it in sorted_items:
        placed = False
        for idx in range(len(visual_rows) - 1, -1, -1):
            if abs(it["y_mid"] - row_y_mids[idx]) <= row_tol:
                visual_rows[idx].append(it)
                row_y_mids[idx] = statistics.mean(x["y_mid"] for x in visual_rows[idx])
                placed = True
                break
        if not placed:
            visual_rows.append([it])
            row_y_mids.append(it["y_mid"])

    for row in visual_rows:
        row.sort(key=lambda x: x["x_left"])

    # 2. 尝试识别规整多列表格（扫描前 3 行找表头行，要求 2~8 列且列间距清晰）
    header_idx = -1
    for idx in range(min(3, len(visual_rows))):
        r = visual_rows[idx]
        if 2 <= len(r) <= 8:
            header_idx = idx
            break

    if header_idx != -1 and len(visual_rows) > header_idx + 1:
        header_row = visual_rows[header_idx]
        num_cols = len(header_row)

        # 构建列左边界区间（兼容表头短、数据列宽的里程碑截图）
        bounds: List[float] = [0.0]
        for c in range(1, num_cols):
            prev_right = header_row[c - 1]["x_right"]
            cur_left = header_row[c]["x_left"]
            if cur_left > prev_right + 8.0:
                bounds.append(max(prev_right + 4.0, cur_left - 24.0))
            else:
                bounds.append((header_row[c - 1]["x_left"] + cur_left) / 2.0)
        bounds.append(1e9)

        def _col_of(x_left: float) -> int:
            for c in range(num_cols):
                if bounds[c] <= x_left < bounds[c + 1]:
                    return c
            return num_cols - 1

        prefix_notes = [
            " ".join(b["text"] for b in visual_rows[i]).strip()
            for i in range(header_idx)
        ]
        headers = [_escape_cell(b["text"]) for b in header_row]
        data_rows: List[List[str]] = []

        for r in visual_rows[header_idx + 1 :]:
            cells = [""] * num_cols
            for b in r:
                c = _col_of(b["x_left"])
                cells[c] = _join_cell_parts(cells[c], b["text"])

            non_empty_cols = [c for c, val in enumerate(cells) if val.strip()]
            if not non_empty_cols:
                continue

            # 若第 1 列（如时间节点）为空且已有上一行数据，视为上一行单元格内的自动换行续写
            if data_rows and cells[0] == "" and all(c > 0 for c in non_empty_cols):
                for c in non_empty_cols:
                    data_rows[-1][c] = _join_cell_parts(data_rows[-1][c], cells[c])
            else:
                data_rows.append(cells)

        if data_rows:
            md_lines: List[str] = []
            for note in prefix_notes:
                if note:
                    md_lines.append(f"> {note}")
                    md_lines.append("")
            md_lines.append("| " + " | ".join(headers) + " |")
            md_lines.append("| " + " | ".join([":---"] * num_cols) + " |")
            for row_vals in data_rows:
                md_lines.append("| " + " | ".join(_escape_cell(v) for v in row_vals) + " |")
            return "\n".join(md_lines)

    # 3. 非表格类图片：按视觉行输出干净文本
    return "\n".join(" ".join(b["text"] for b in r).strip() for r in visual_rows if r).strip()


def ocr_image_to_markdown(image_bytes: bytes, min_score: float = 0.45) -> str:
    """Run pure-local CPU OCR on PNG/JPEG image bytes and return Markdown table or text."""
    engine = _get_ocr_engine()
    if engine is None:
        return ""

    try:
        result, _ = engine(image_bytes)
    except Exception as exc:
        logger.warning("RapidOCR failed on image: %s", exc)
        return ""

    if not result:
        return ""

    items: List[Dict[str, Any]] = []
    for entry in result:
        if not entry or len(entry) < 3:
            continue
        box, text, score = entry[0], str(entry[1] or "").strip(), float(entry[2] or 0.0)
        if not text or score < min_score:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        x_left, x_right = min(xs), max(xs)
        y_top, y_bottom = min(ys), max(ys)
        items.append(
            {
                "text": text,
                "score": score,
                "x_left": x_left,
                "x_right": x_right,
                "y_top": y_top,
                "y_bottom": y_bottom,
                "y_mid": (y_top + y_bottom) / 2.0,
                "h": max(1.0, y_bottom - y_top),
            }
        )

    return _reconstruct_markdown(items)

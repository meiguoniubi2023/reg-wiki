from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any, Dict, List, Tuple

import openpyxl
import pymupdf
from PIL import Image
from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from pptx import Presentation

from app.core.exceptions import BadRequestError
from app.repositories.vault_repo import (
    append_daily_log,
    dump_frontmatter,
    now_timestamp,
    parse_frontmatter,
    safe_filename,
    today_compact,
)
from app.services.init_service import init_vault
from app.services.ocr_service import ocr_image_to_markdown

SUPPORTED_EXTENSIONS = {".xlsx", ".docx", ".pdf", ".pptx", ".md", ".txt"}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _escape_md_cell(val: Any) -> str:
    if val is None:
        return ""
    return str(val).replace("\r\n", "\n").replace("\n", "<br/>").replace("|", "\\|").strip()


def _extract_xlsx(file_path: Path) -> Dict[str, Any]:
    wb = openpyxl.load_workbook(file_path, data_only=True)
    sections: List[str] = []
    detected_sheets: List[Dict[str, Any]] = []

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        merged_values: Dict[tuple, Any] = {}
        for mrange in ws.merged_cells.ranges:
            top_left = ws.cell(mrange.min_row, mrange.min_col).value
            for r in range(mrange.min_row, mrange.max_row + 1):
                for c in range(mrange.min_col, mrange.max_col + 1):
                    merged_values[(r, c)] = top_left

        max_row = ws.max_row or 0
        max_col = ws.max_column or 0
        rows_data: List[tuple[int, List[Any]]] = []

        for r in range(1, max_row + 1):
            row_vals = [merged_values.get((r, c), ws.cell(r, c).value) for c in range(1, max_col + 1)]
            if any(v is not None and str(v).strip() != "" for v in row_vals):
                rows_data.append((r, row_vals))

        if not rows_data:
            continue

        # 智能表头探测：跳过企业 Excel 常见的首行合并标题横幅（整行仅 1 个有效去重值，且后续行具备多列真实表头）
        header_pos = 0
        banner_notes: List[str] = []
        scan_limit = min(5, len(rows_data) - 1)
        for idx in range(scan_limit):
            _, candidate_vals = rows_data[idx]
            non_empty_distinct = list(
                dict.fromkeys(
                    str(v).strip()
                    for v in candidate_vals
                    if v is not None and str(v).strip() != ""
                )
            )
            _, next_vals = rows_data[idx + 1]
            next_distinct = list(
                dict.fromkeys(
                    str(v).strip()
                    for v in next_vals
                    if v is not None and str(v).strip() != ""
                )
            )
            if len(non_empty_distinct) == 1 and len(next_distinct) >= 2:
                banner_notes.append(non_empty_distinct[0])
                header_pos = idx + 1
            else:
                break

        header_row_idx, raw_headers = rows_data[header_pos]
        table_rows_slice = rows_data[header_pos:]
        headers = [
            _escape_md_cell(h) if (h is not None and str(h).strip()) else f"列{idx + 1}"
            for idx, h in enumerate(raw_headers)
        ]
        last_non_empty = len(headers)
        while last_non_empty > 0 and all(
            (r_vals[last_non_empty - 1] is None or str(r_vals[last_non_empty - 1]).strip() == "")
            for _, r_vals in table_rows_slice
        ):
            last_non_empty -= 1
        headers = headers[:last_non_empty]

        data_rows = rows_data[header_pos + 1 :]
        detected_sheets.append(
            {"sheet": sheet_name, "columns": headers, "row_count": len(data_rows)}
        )

        lines = [
            f"## Sheet: {sheet_name}",
            "",
        ]
        if banner_notes:
            lines.append(f"> 表格标题：{' / '.join(banner_notes)}")
            lines.append("")
        lines.extend(
            [
                f"- 识别到的动态列 ({len(headers)} 列)：`{'`、`'.join(headers)}`",
                f"- 有效数据行数：{len(data_rows)} 行（表头位于第 {header_row_idx} 行）",
                "",
                "| 行号 | " + " | ".join(headers) + " |",
                "| :--- | " + " | ".join([":---"] * len(headers)) + " |",
            ]
        )
        for orig_row_num, r_vals in data_rows:
            cells = [_escape_md_cell(r_vals[i] if i < len(r_vals) else "") for i in range(len(headers))]
            lines.append(f"| Row {orig_row_num} | " + " | ".join(cells) + " |")
        lines.append("")
        sections.append("\n".join(lines))

    wb.close()
    return {
        "body": "\n".join(sections).strip() or "_Excel 文件无有效数据行_",
        "extra_meta": {"excel_sheets": detected_sheets},
    }


_DOCX_MIN_IMG_W = 160
_DOCX_MIN_IMG_H = 60
_DOCX_MIN_IMG_AREA = 18000
_DOCX_MAX_VISION_SLOTS = 10


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _extract_element_image_blobs(el: Any, doc_part: Any) -> List[bytes]:
    """Extract embedded image bytes from a Word XML paragraph/table element in document order."""
    blobs: List[bytes] = []
    seen_rids: List[str] = []
    for node in el.iter():
        lt = _local_tag(str(node.tag))
        rid = None
        if lt == "blip":
            for k, v in node.attrib.items():
                if _local_tag(k) == "embed":
                    rid = v
                    break
        elif lt == "imagedata":
            for k, v in node.attrib.items():
                if _local_tag(k) == "id":
                    rid = v
                    break
        if rid and rid in doc_part.related_parts:
            # 同一段落内按顺序提取，允许不同位置复用同一 rId（如多次插入）
            part = doc_part.related_parts[rid]
            blob = getattr(part, "blob", None)
            if isinstance(blob, (bytes, bytearray)) and len(blob) > 0:
                blobs.append(bytes(blob))
                seen_rids.append(rid)
    return blobs


def _open_valid_content_image(img_bytes: bytes) -> Tuple[Image.Image, int, int] | None:
    """Open image bytes onto a clean white RGB canvas; filter out small logos/icons/dividers."""
    try:
        im = Image.open(io.BytesIO(img_bytes))
        im.load()
        w, h = im.size
        if w < _DOCX_MIN_IMG_W or h < _DOCX_MIN_IMG_H or (w * h) < _DOCX_MIN_IMG_AREA:
            return None
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            bg = Image.new("RGB", (w, h), (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            rgb = bg
        else:
            rgb = im.convert("RGB")
        return rgb, w, h
    except Exception:
        return None


def _stitch_vertical_images(images: List[Tuple[Image.Image, int, int]]) -> Tuple[bytes, int, int]:
    """Vertically stitch consecutive same-width Word screenshot slices into one seamless PNG."""
    max_w = max(w for _, w, _ in images)
    total_h = sum(h for _, _, h in images)
    canvas = Image.new("RGB", (max_w, total_h), (255, 255, 255))
    y = 0
    for im, w, h in images:
        x = (max_w - w) // 2
        canvas.paste(im, (x, y))
        y += h

    # 安全等比缩放防止超长拼接图超过视觉接口体积上限
    if canvas.width > 1800:
        ratio = 1800 / canvas.width
        canvas = canvas.resize((1800, max(1, int(canvas.height * ratio))), Image.Resampling.LANCZOS)
    if canvas.height > 6000:
        ratio = 6000 / canvas.height
        canvas = canvas.resize((max(1, int(canvas.width * ratio)), 6000), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    canvas.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), canvas.width, canvas.height


def _extract_textbox_lines(el: Any) -> List[str]:
    """Extract text inside embedded Word textboxes (w:txbxContent) without losing callout boxes."""
    lines: List[str] = []
    for node in el.iter():
        if _local_tag(str(node.tag)) == "txbxContent":
            for p_node in node.iter():
                if _local_tag(str(p_node.tag)) == "p":
                    txt = "".join(t.text or "" for t in p_node.iter() if _local_tag(str(t.tag)) == "t").strip()
                    if txt:
                        lines.append(txt)
    return lines


def _extract_docx_cell_text(cell: Any) -> str:
    """Extract paragraph text + recursively flatten any nested sub-tables inside a Word table cell."""
    parts: List[str] = []
    for p in cell.paragraphs:
        t = p.text.strip()
        if t:
            parts.append(t)
    for sub_tbl in cell.tables:
        sub_rows = []
        for srow in sub_tbl.rows:
            vals = []
            seen_tc = set()
            for sc in srow.cells:
                if id(sc._tc) in seen_tc:
                    continue
                seen_tc.add(id(sc._tc))
                st = sc.text.strip().replace("\n", " ")
                if st:
                    vals.append(st)
            if vals:
                sub_rows.append(" | ".join(vals))
        if sub_rows:
            parts.append(" / ".join(sub_rows))
    return _escape_md_cell("\n".join(parts))


def _render_docx_table(tbl: Table) -> str:
    """Render a Word table cleanly with merged-cell banner detection and nested sub-table support."""
    raw_rows: List[List[str]] = []
    for row in tbl.rows:
        cells_text: List[str] = []
        for cell in row.cells:
            cells_text.append(_extract_docx_cell_text(cell))
        if any(c.strip() for c in cells_text):
            raw_rows.append(cells_text)
    if not raw_rows:
        return ""

    # 若首行因横向合并所有单元格内容完全一致，且次行有多列不同表头，则提取为表格标题说明
    header_pos = 0
    banner_title = ""
    if len(raw_rows) >= 2:
        r0_distinct = list(dict.fromkeys(c.strip() for c in raw_rows[0] if c.strip()))
        r1_distinct = list(dict.fromkeys(c.strip() for c in raw_rows[1] if c.strip()))
        if len(r0_distinct) == 1 and len(r1_distinct) >= 2:
            banner_title = r0_distinct[0]
            header_pos = 1

    table_rows = raw_rows[header_pos:]
    col_n = max(len(r) for r in table_rows)
    norm_rows = [r + [""] * (col_n - len(r)) for r in table_rows]

    md_lines: List[str] = []
    if banner_title:
        md_lines.append(f"> 表格标题：{banner_title}")
        md_lines.append("")
    md_lines.append("| " + " | ".join(norm_rows[0]) + " |")
    md_lines.append("| " + " | ".join([":---"] * col_n) + " |")
    for r in norm_rows[1:]:
        md_lines.append("| " + " | ".join(r) + " |")
    return "\n".join(md_lines)


def _extract_docx(file_path: Path) -> Dict[str, Any]:
    """Enhanced Word extractor: Chinese headings, textboxes, headers, nested tables & vertical slice stitching."""
    doc = DocxDocument(str(file_path))
    blocks: List[str] = []
    para_count = 0
    table_count = 0
    vision_slots: List[Dict[str, Any]] = []
    pending_slices: List[Tuple[Image.Image, int, int]] = []
    stitched_groups = 0
    total_valid_images = 0

    # 提取非空页眉关键信息（如文号/版本，去重）
    header_notes: List[str] = []
    for sec in doc.sections:
        try:
            htxt = " ".join(p.text.strip() for p in sec.header.paragraphs if p.text.strip())
            if htxt and htxt not in header_notes:
                header_notes.append(htxt)
        except Exception:
            pass
    if header_notes:
        blocks.append(f"> 文档页眉：{' / '.join(header_notes)}")

    def _flush_pending_slices() -> None:
        nonlocal stitched_groups
        if not pending_slices:
            return
        # 将连续同宽度（±5%）切片合并为一组，不同宽度的独立插图各自成组
        groups: List[List[Tuple[Image.Image, int, int]]] = []
        for item in pending_slices:
            if not groups:
                groups.append([item])
                continue
            prev_w = groups[-1][-1][1]
            cur_w = item[1]
            if max(prev_w, cur_w) > 0 and abs(cur_w - prev_w) / max(prev_w, cur_w) <= 0.05:
                groups[-1].append(item)
            else:
                groups.append([item])
        pending_slices.clear()

        for grp in groups:
            if len(vision_slots) >= _DOCX_MAX_VISION_SLOTS:
                break
            png_bytes, out_w, out_h = _stitch_vertical_images(grp)
            slot_idx = len(vision_slots) + 1
            if len(grp) > 1:
                stitched_groups += 1
            placeholder = f"<!--DOCX_IMG_SLOT_{slot_idx}-->"
            blocks.append(placeholder)
            vision_slots.append(
                {
                    "index": slot_idx,
                    "placeholder": placeholder,
                    "png_bytes": png_bytes,
                    "slice_count": len(grp),
                    "width": out_w,
                    "height": out_h,
                }
            )

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            p = Paragraph(child, doc)
            text = p.text.strip()
            tb_lines = _extract_textbox_lines(child)
            img_blobs = _extract_element_image_blobs(child, doc.part)

            if text or tb_lines:
                _flush_pending_slices()
                if text:
                    para_count += 1
                    style_name = (p.style.name or "").lower() if p.style else ""
                    if "heading 1" in style_name or "标题 1" in style_name or style_name in ("title", "标题"):
                        blocks.append(f"## {text}")
                    elif "heading 2" in style_name or "标题 2" in style_name:
                        blocks.append(f"### {text}")
                    elif "heading 3" in style_name or "标题 3" in style_name:
                        blocks.append(f"#### {text}")
                    else:
                        blocks.append(text)
                for tb in tb_lines:
                    if tb and tb != text:
                        para_count += 1
                        blocks.append(f"> {tb}")

            for blob in img_blobs:
                parsed_img = _open_valid_content_image(blob)
                if parsed_img is not None:
                    total_valid_images += 1
                    pending_slices.append(parsed_img)

        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            md_tbl = _render_docx_table(tbl)
            tbl_imgs = _extract_element_image_blobs(child, doc.part)
            if md_tbl:
                _flush_pending_slices()
                table_count += 1
                blocks.append(md_tbl)
            for blob in tbl_imgs:
                parsed_img = _open_valid_content_image(blob)
                if parsed_img is not None:
                    total_valid_images += 1
                    pending_slices.append(parsed_img)

    _flush_pending_slices()

    return {
        "body": "\n\n".join(blocks).strip() or "_Word 文档无提取文本_",
        "extra_meta": {
            "paragraphs": para_count,
            "tables": table_count,
            "extracted_images": total_valid_images,
            "stitched_image_groups": stitched_groups,
        },
        "vision_slots": vision_slots,
    }


def _extract_pdf(file_path: Path) -> Dict[str, Any]:
    doc = pymupdf.open(str(file_path))
    pages_md: List[str] = []
    for idx, page in enumerate(doc, start=1):
        txt = (page.get_text("text") or "").strip()
        if not txt:
            pages_md.append(f"## [Page {idx}]\n\n_（本页无可选中文本，可能为扫描件或纯图页）_")
        else:
            pages_md.append(f"## [Page {idx}]\n\n{txt}")
    page_count = len(doc)
    doc.close()
    return {
        "body": "\n\n".join(pages_md).strip() or "_PDF 无提取文本_",
        "extra_meta": {"page_count": page_count},
    }


def _extract_pptx(file_path: Path) -> Dict[str, Any]:
    prs = Presentation(str(file_path))
    slides_md: List[str] = []

    for idx, slide in enumerate(prs.slides, start=1):
        lines: List[str] = [f"## [Slide {idx}]"]
        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = "\n".join(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip())
                if txt:
                    lines.append(txt)
            if shape.has_table:
                tbl = shape.table
                rows = [[_escape_md_cell(cell.text) for cell in row.cells] for row in tbl.rows]
                if rows:
                    col_n = max(len(r) for r in rows)
                    norm_rows = [r + [""] * (col_n - len(r)) for r in rows]
                    md_tbl = [
                        "| " + " | ".join(norm_rows[0]) + " |",
                        "| " + " | ".join([":---"] * col_n) + " |",
                    ]
                    for r in norm_rows[1:]:
                        md_tbl.append("| " + " | ".join(r) + " |")
                    lines.append("\n".join(md_tbl))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"\n> **演讲者备注**：{notes}")
        slides_md.append("\n\n".join(lines))

    return {
        "body": "\n\n".join(slides_md).strip() or "_PPT 无提取文本_",
        "extra_meta": {"slide_count": len(prs.slides)},
    }


def _finalize_ingest_record(
    vault_root: Path,
    orig_path: Path,
    ext: str,
    file_hash: str,
    stem_safe: str,
    slug: str,
    stored_binary_name: str,
    extracted: Dict[str, Any],
    uploaded_by: str = "",
) -> Dict[str, Any]:
    raw_dir = vault_root / "raw"
    external_rel = f"raw/files/{stored_binary_name}"
    raw_md_path = raw_dir / f"{slug}.md"
    clean_uploader = (uploaded_by or "").strip()[:64]

    meta: Dict[str, Any] = {
        "title": stem_safe,
        "slug": slug,
        "kind": "ref",
        "file_type": ext.lstrip("."),
        "original_filename": orig_path.name,
        "external_path": external_rel,
        "sha256": file_hash,
        "ingested_at": now_timestamp(),
        "compiled": False,
    }
    if clean_uploader:
        meta["uploaded_by"] = clean_uploader
    meta.update(extracted.get("extra_meta", {}))

    raw_md_path.write_text(
        dump_frontmatter(meta, f"# {stem_safe}\n\n{extracted['body']}"),
        encoding="utf-8",
    )

    raw_rel = raw_md_path.relative_to(vault_root).as_posix()
    log_details = [
        f"规范化来源：`{raw_rel}`",
        f"原件指针 (`kind: ref`)：`{external_rel}`",
        f"文件类型：`{ext.lstrip('.')}` | SHA256：`{file_hash[:12]}...`",
    ]
    if clean_uploader:
        log_details.append(f"上传人：`{clean_uploader}`")
    append_daily_log(
        vault_root,
        action="ingest",
        title=f"摄入原始资料：{orig_path.name}",
        details=log_details,
    )

    return {
        "duplicate": False,
        "raw_path": raw_rel,
        "external_path": external_rel,
        "slug": slug,
        "title": stem_safe,
        "original_filename": orig_path.name,
        "file_type": ext.lstrip("."),
        "sha256": file_hash,
        "uploaded_by": clean_uploader,
        "compiled": False,
        "extra_meta": extracted.get("extra_meta", {}),
    }


def _prepare_and_extract_sync(vault_root: Path, filename: str, content: bytes) -> Tuple[Dict[str, Any] | None, Dict[str, Any]]:
    init_vault(vault_root)

    orig_path = Path(filename)
    ext = orig_path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise BadRequestError(
            f"暂不支持的文件格式：{ext}（支持：{', '.join(sorted(SUPPORTED_EXTENSIONS))}）"
        )
    if not content or len(content) == 0:
        raise BadRequestError(f"文件内容为空（0 字节），已拒绝入库：{filename}")

    file_hash = _sha256_bytes(content)
    raw_dir = vault_root / "raw"
    files_dir = raw_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    for existing_md in raw_dir.glob("*.md"):
        meta, _ = parse_frontmatter(existing_md.read_text(encoding="utf-8"))
        if meta.get("sha256") == file_hash:
            return (
                {
                    "duplicate": True,
                    "raw_path": existing_md.relative_to(vault_root).as_posix(),
                    "external_path": meta.get("external_path"),
                    "slug": meta.get("slug") or existing_md.stem,
                    "title": meta.get("title") or orig_path.stem,
                    "file_type": ext.lstrip("."),
                    "sha256": file_hash,
                    "compiled": bool(meta.get("compiled", False)),
                },
                {},
            )

    stem_safe = safe_filename(orig_path.stem)
    base_slug = f"{today_compact()}-{safe_filename(orig_path.stem, lowercase=True)}"
    slug = base_slug
    if (raw_dir / f"{slug}.md").exists() or (files_dir / f"{slug}{ext}").exists():
        slug = f"{base_slug}-{file_hash[:6]}"
    stored_binary_name = f"{slug}{ext}"
    stored_binary_path = files_dir / stored_binary_name
    stored_binary_path.write_bytes(content)

    try:
        if ext == ".xlsx":
            extracted = _extract_xlsx(stored_binary_path)
        elif ext == ".docx":
            extracted = _extract_docx(stored_binary_path)
        elif ext == ".pdf":
            extracted = _extract_pdf(stored_binary_path)
        elif ext == ".pptx":
            extracted = _extract_pptx(stored_binary_path)
        else:
            decoded = content.decode("utf-8", errors="replace").strip()
            if not decoded:
                raise BadRequestError(f"文本文件不包含有效正文内容（空白文件），已拒绝入库：{filename}")
            extracted = {"body": decoded, "extra_meta": {}}
    except Exception:
        if stored_binary_path.exists():
            try:
                stored_binary_path.unlink()
            except OSError:
                pass
        raise

    return None, {
        "orig_path": orig_path,
        "ext": ext,
        "file_hash": file_hash,
        "stem_safe": stem_safe,
        "slug": slug,
        "stored_binary_name": stored_binary_name,
        "extracted": extracted,
    }


def ingest_file_bytes(
    vault_root: Path,
    filename: str,
    content: bytes,
    uploaded_by: str = "",
) -> Dict[str, Any]:
    """Step 2: Pure-local deterministic ingest (zero LLM, schema-free Excel, enhanced Word, SHA256 dedup)."""
    dup, ctx = _prepare_and_extract_sync(vault_root, filename, content)
    if dup is not None:
        return dup

    extracted = ctx["extracted"]
    vision_slots = extracted.get("vision_slots") or []
    body = extracted["body"]

    if vision_slots:
        img_dir = vault_root / "raw" / "files" / f"{ctx['slug']}_images"
        img_dir.mkdir(parents=True, exist_ok=True)
        ocr_recognized = 0
        for slot in vision_slots:
            img_file = img_dir / f"img_{slot['index']:02d}.png"
            img_file.write_bytes(slot["png_bytes"])
            slice_note = (
                f"（由 {slot['slice_count']} 张切片自动纵向拼接，{slot['width']}×{slot['height']}px）"
                if slot["slice_count"] > 1
                else f"（{slot['width']}×{slot['height']}px）"
            )
            ocr_md = ocr_image_to_markdown(slot["png_bytes"])
            if ocr_md:
                ocr_recognized += 1
                replacement = f"### 图片离线 OCR 识别还原 #{slot['index']}{slice_note}\n\n{ocr_md}"
            else:
                replacement = f"> **[内嵌图片 #{slot['index']}]**{slice_note}（原图已拼接留档）"
            body = body.replace(slot["placeholder"], replacement)
        extracted["extra_meta"]["ocr_recognized_images"] = ocr_recognized
        extracted["body"] = body

    return _finalize_ingest_record(
        vault_root,
        ctx["orig_path"],
        ctx["ext"],
        ctx["file_hash"],
        ctx["stem_safe"],
        ctx["slug"],
        ctx["stored_binary_name"],
        extracted,
        uploaded_by=uploaded_by,
    )

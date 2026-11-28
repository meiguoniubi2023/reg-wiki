from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from app.repositories.vault_repo import (
    STANDARD_CATEGORIES,
    append_daily_log,
    rebuild_index_md,
)

DEFAULT_SCHEMA_MD = """# 企业法规 LLMWiki 行为契约 (SCHEMA.md)

> 本文档是 **Layer 3（规范层）核心契约**。每次执行 `compile`、`query`、`lint` 操作前，LLM Agent 必须先通读本契约与 `wiki/index.md`，严格遵守所有目录、命名、Frontmatter 与链接纪律。

---

## 1. 范围声明 (Scope)

- **收录范围**：本企业内部收录的 ≤200 条核心法规、内部合规义务台账（Excel 导出）、内部法规解读报告（Word）、配套附件材料与培训材料（PDF/PPT），以及内部/行业合规整改案例。
- **排除范围**：严禁凭大模型通用训练记忆编造未出现在 `raw/` 中的法规文号、条款序号或内部处罚标准；若内部库未收录相关依据，问答阶段必须诚实声明未收录。
- **三层隔离铁律**：
  - `raw/`（Layer 1）：绝对只读事实基准，LLM 仅可读、严禁修改或删除。
  - `wiki/`（Layer 2）：LLM 唯一可写维护的知识复利层。
  - `SCHEMA.md`（Layer 3）：行为契约，仅由人工管理员修订。

---

## 2. 标准五类页面与命名约定

| 目录 | type 值 | 命名规范 | 企业法规域职责 |
| :--- | :--- | :--- | :--- |
| `wiki/summaries/` | `summary` | 来源 slug 的 `kebab-case`（如 `summary-2026q2-obligations.md`） | 每份 `raw/` 原始资料对应 1 篇来源摘要，作为溯源锚点 |
| `wiki/entities/` | `entity` | 专有名词（如 `中华人民共和国数据安全法.md`、`CASE-015-外包脱敏整改案.md`） | 具体某部法规、监管机构、内部部门、具体案例（用 `subtype` 区分） |
| `wiki/concepts/` | `concept` | 名词短语（如 `去标识化与匿名化.md`、`过失性辞退.md`） | 抽象合规概念、核心法定义务、业务红线与口语场景主题 |
| `wiki/comparisons/` | `comparison` | 维度化对比名（如 `新旧数据外发规范对比.md`） | 两个及以上实体/概念/新旧条款的维度化对比分析 |
| `wiki/syntheses/` | `synthesis` | 专题综合名（如 `外部测试数据共享合规指南.md`） | 跨多部法规与多来源的高阶业务实操指南与问答沉淀 |

---

## 3. YAML Frontmatter 规范（所有 Wiki 页面必填）

```yaml
---
title: "页面标准名称"
type: entity                      # summary | entity | concept | comparison | synthesis
subtype: regulation               # 可选：regulation | case | org | obligation | guide
aliases: ["业务口语俗称1", "简称2"] # 关键：承接一线员工口语化提问别名
status: active                    # active(现行有效) | upcoming | revised | repealed(已废止)
sources:                          # 必须精确引用 raw/ 下的来源文件路径
  - "raw/example-source.md"
confidence: medium                # high(多来源交叉验证) | medium(单一来源) | low(待复核)
contested: false                  # 跨来源存在未解决口径矛盾时必须设为 true
updated: "YYYY-MM-DD"
---
```

---

## 4. 链接纪律 (`[[Wikilink]]`)

1. 必须使用精确的 `[[Page Title]]`（与目标页 `frontmatter.title` 完全一致，大小写敏感），禁止随意改写目标名导致断链。
2. **过度链接抑制**：同一实体/概念在单篇文章正文中**最多出现 2 次** `[[Page Title]]`，其余提及使用纯文本，避免稀释图结构信号。
3. **复利更新原则**：新来源摄入时，不仅生成 `summaries/`，还必须检查 `wiki/index.md` 中已存在的 `entities/`、`concepts/`、`comparisons/`、`syntheses/`，将新信息增量合并并建立双向链接；若发现与既有页面存在口径矛盾，必须标记 `contested: true` 并在正文注明冲突来源。

---

## 5. 操作原语与日志规范

- 支持标准原语：`init`、`ingest`、`compile`、`index`、`query`、`lint`。
- 所有对 `raw/` 或 `wiki/` 的写操作必须向 `wiki/log/YYYYMMDD.md` 追加结构化日志。
- 结构校验与语义校验发现的断链、孤立页、Frontmatter 违规与口径冲突必须写入 `wiki/error_book.md`，形成“编译 → 校验 → 修复”闭环。
"""

DEFAULT_ERROR_BOOK_MD = """# LLMWiki 校验错误本 (error_book.md)

> 尚未发现结构或语义错误。每次执行 `compile` 或 `lint` 后系统会自动更新本文件。
"""


def init_vault(vault_root: Path, force_schema: bool = False) -> Dict[str, object]:
    """Step 1: Idempotently initialize standard 3-layer LLMWiki vault directory & control files."""
    created: List[str] = []

    dirs = [
        vault_root,
        vault_root / "raw",
        vault_root / "raw" / "files",
        vault_root / "wiki",
        vault_root / "wiki" / "log",
        vault_root / ".index",
    ] + [vault_root / "wiki" / cat for cat in STANDARD_CATEGORIES]

    for d in dirs:
        if not d.exists():
            d.mkdir(parents=True, exist_ok=True)
            created.append(d.relative_to(vault_root).as_posix() + "/")

    schema_path = vault_root / "SCHEMA.md"
    if force_schema or not schema_path.exists():
        schema_path.write_text(DEFAULT_SCHEMA_MD.strip() + "\n", encoding="utf-8")
        created.append("SCHEMA.md")

    error_book_path = vault_root / "wiki" / "error_book.md"
    if not error_book_path.exists():
        error_book_path.write_text(DEFAULT_ERROR_BOOK_MD.strip() + "\n", encoding="utf-8")
        created.append("wiki/error_book.md")

    index_path = vault_root / "wiki" / "index.md"
    if not index_path.exists():
        rebuild_index_md(vault_root)
        created.append("wiki/index.md")

    log_rel = ""
    if created:
        log_rel = append_daily_log(
            vault_root,
            action="init",
            title="初始化标准 LLMWiki 三层目录骨架",
            details=[
                f"Vault 路径：`{vault_root}`",
                f"本次新创建项：{len(created)} 个 ({', '.join(created[:8])})",
            ],
        )

    return {
        "vault_path": str(vault_root),
        "created": created,
        "log_file": log_rel,
        "initialized": True,
    }

# 欧盟官方法规与公开案例本地下载指南

> 由于 `eur-lex.europa.eu`（返回 HTTP 202 反自动化校验）与 `echa.europa.eu`（返回 HTTP 403 WAF 防护）对脚本自动下载启用了反爬保护，请直接在你的**本机浏览器（Chrome / Edge）**中依次点击以下官方链接下载，保存到对应目录后即可直接上传至 RegWiki 后台「资料导入与生成」。

---

## 一、环保与产品合规核心法规（建议保存至 `sample_data/regulations/`）

| 法规 | 建议保存文件名 | 官方原版 PDF 直链（浏览器点击即下载） |
| :--- | :--- | :--- |
| **PPWR 包装与包装废弃物法规** `(EU) 2025/40` | `EU_2025_40_PPWR.pdf` | https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=OJ:L_202500040 |
| **EU Battery Reg 新电池法规** `(EU) 2023/1542` | `EU_2023_1542_Battery_Reg.pdf` | https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32023R1542 |
| **ESPR 生态设计法规** `(EU) 2024/1781` | `EU_2024_1781_ESPR.pdf` | https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32024R1781 |
| **GPSR 通用产品安全法规** `(EU) 2023/988` | `EU_2023_988_GPSR.pdf` | https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32023R0988 |

> 备选文档信息页（可切换德/法/西等其他语种或下载 HTML/PDF）：
> - PPWR: https://eur-lex.europa.eu/eli/reg/2025/40/oj
> - Battery Reg: https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32023R1542
> - ESPR: https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32024R1781
> - GPSR: https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32023R0988

---

## 二、公开执法与召回案例（建议保存至 `sample_data/cases/`）

1. **ECHA REF-10 欧盟消费品有害物质（REACH / RoHS / POPs）联合执法报告 PDF**
   - 官方 PDF 直链：https://echa.europa.eu/documents/10162/17086/ref-10_project_report_en.pdf/83661988-378d-6268-3f28-182da198e8ac
   - 备选官网目录页：https://echa.europa.eu/about-us/who-we-are/enforcement-forum/forum-enforcement-projects
2. **EU Safety Gate（原 RAPEX）真实违规产品召回案例 Excel**
   - 官方检索与导出页：https://ec.europa.eu/safety-gate-alerts/
   - **3 步导出 `.xlsx`**：打开页面 → 点击顶部 **Search alerts** → 按需勾选风险类型（如 *Chemical*、*Electric shock*、*Choking*）或选最近 1~2 周的 Weekly Report → 点击右上角 **Export to Excel (.xlsx)** 即可下载，直接上传进 RegWiki 即可做案例问答与精准表格下钻！

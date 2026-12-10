# RegWiki 智能搜索 — Vue 2 / 业务系统 Iframe 集成指南

本目录提供面向 Vue 2 业务系统与 **企业低代码平台（Vue 2 → JSON 元数据编译）** 的极简零依赖 **`<iframe>` 嵌入壳组件** [RegWikiIframePage.vue](./RegWikiIframePage.vue)。

- **零同步成本**：外部业务系统只托管约 3 KB 的极简纯 ES5 壳组件，RegWiki 服务端升级（如收录范围悬浮窗、推荐搜索、结论先行 + 极简数字角标、双语搜索、管理后台等）**自动实时生效，业务系统零发版**；
- **纯 ES5 低代码安全**：0 外部 `import`、0 ES6 语法、0 正则字面量、0 `>>>` 深度选择器，直接兼容老旧 Vue 2 与低代码平台编译；
- **自动识别中文登录人**：未显式传入 `:user-label` 时，自动调用 `this.$service.base.getUserInfoSync().userCN` 获取当前业务系统登录人，并通过 `/?embed=1&user=xxx` 及 `postMessage` 透传至 RegWiki；
- **全链路审计打通**：主站识别 `?embed=1` 后保留完整顶部栏（可查收录范围并直达「管理后台」），所有前台搜索、`👍/👎` 纠错及后台登录/退出/管理操作均自动附带 `X-RegWiki-Source: vue2_embed` 与中文 `X-RegWiki-User` 写入审计日志。

---

## 接入步骤

### 1. 复制壳组件到 Vue 2 业务系统 / 低代码平台
将 [RegWikiIframePage.vue](./RegWikiIframePage.vue) 导入页面并传入 RegWiki 主站访问地址（如未传 `:user-label` 将自动读取 `getUserInfoSync().userCN`）：

```html
<!-- 情况 1：HTTPS 业务系统（Nginx 同源代理 /regwiki -> RegWiki prod 单端口服务） -->
<RegWikiIframePage src-base="/regwiki" height="calc(100vh - 84px)" />

<!-- 情况 2：HTTP 内网直连（也支持手动显式传入 user-label） -->
<RegWikiIframePage src-base="http://192.168.0.108:18801" :user-label="currentUser.name" />
```

### 2. HTTPS 业务系统 Nginx 透传配置（代理 RegWiki `prod` 单端口站点）
```nginx
location /regwiki/ {
    proxy_pass http://192.168.0.108:18801/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

    # 关闭 SSE 流式缓冲，确保问答实时打字机输出流畅
    proxy_buffering off;
    proxy_cache off;
    chunked_transfer_encoding on;
    proxy_read_timeout 180s;
}
```
> 注：若 RegWiki 部署在子路径 `/regwiki/` 下，需同步确保 `/api/` 也能正确转发至 RegWiki 后端（或直接给 RegWiki 分配独立内网域名如 `https://regwiki.company.local/` 并填入 `src-base="https://regwiki.company.local"`）。

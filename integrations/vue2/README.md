# RegWiki 智能搜索 — Vue 2 / 华为灵雀低代码平台集成指南（v0.13.1）

本目录提供 **两套** 面向 Vue 2 业务系统与 **华为灵雀低代码平台（Vue 2 → JSON 元数据编译）** 的零依赖集成组件，均与 RegWiki 主站首页（[SearchPortalView.vue](file:///d:/AI/reg-wiki-Antigravity/frontend/src/views/SearchPortalView.vue)）1:1 保持功能一致：

| 方案 | 文件 | 适用场景 | 核心特性 |
| :--- | :--- | :--- | :--- |
| **方案 A：原生组件嵌入**（灵雀低代码 JSON 安全版） | [RegWikiSearchPage.vue](./RegWikiSearchPage.vue) | 灵雀平台允许 `v-html` 与 `window.fetch` 流式读取，追求原生 DOM 融为一体 | **0 正则字面量 `/.../`**、**0 `export default` 外部顶层代码**、**0 `>>>` 深度选择器**、**0 非空自闭合标签**、**0 `<svg>` / `<transition>` / 反引号 / NUL 控制符**、**纯 ES5（`var` + `function` + `Promise`）**，全套双语双策略徽标 + `👍/👎` 纠错回流 + `:user-label` 透传 |
| **方案 B：纯净 `<iframe>` 壳嵌入**（零语法/沙箱风险兜底） | [RegWikiIframePage.vue](./RegWikiIframePage.vue) + 主站 `/?embed=1&user=xxx` | 灵雀平台禁用 `v-html` / `ReadableStream`，或希望**永远 0 同步成本自动跟随主站升级** | 仅约 60 行极简 ES5 代码（无正则、无网络逻辑、无复杂样式）；主站识别 `?embed=1` 自动隐藏顶栏与后台入口，并通过 `?user=` 与 `postMessage` 自动把当前登录人记入审计与纠错看板 |

---

## 方案 A 接入步骤：原生组件（`RegWikiSearchPage.vue`）

### 1. 复制文件并配置后端地址
将 [RegWikiSearchPage.vue](./RegWikiSearchPage.vue) 导入灵雀平台或 Vue 2 业务系统（如 `src/views/RegWikiSearchPage.vue`）。默认 `apiBase` 为 `'/regwiki-api'`，可通过 prop 动态传入或直接修改 `props.apiBase.default`：

```html
<!-- 情况 1：HTTPS 业务系统（推荐 Nginx 反向代理 /regwiki-api -> RegWiki 后端，避免混合内容拦截） -->
<RegWikiSearchPage api-base="/regwiki-api" :user-label="currentUser.name" />

<!-- 情况 2：HTTP 内网直连（RegWiki 后端已放开 CORS 与 Chrome PNA 预检） -->
<RegWikiSearchPage api-base="http://192.168.0.108:8000" :user-label="currentUser.name" />
```

### 2. HTTPS 业务系统 Nginx 透传配置（方案 A：代理后端 API，务必关闭 SSE 缓冲）
```nginx
location /regwiki-api/ {
    proxy_pass http://192.168.0.108:8000/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

    # 关键：关闭 SSE 流式缓冲，确保 2~3 秒实时打字机输出不卡顿
    proxy_buffering off;
    proxy_cache off;
    chunked_transfer_encoding on;
    proxy_read_timeout 180s;
}
```

---

## 方案 B 接入步骤：零风险 `<iframe>` 壳（`RegWikiIframePage.vue`）

### 1. 复制壳组件到灵雀平台 / Vue 2 业务系统
将 [RegWikiIframePage.vue](./RegWikiIframePage.vue) 导入页面并传入 RegWiki 主站访问地址与当前登录人：

```html
<!-- 情况 1：HTTPS 业务系统（Nginx 同源代理 /regwiki -> RegWiki prod 单端口服务） -->
<RegWikiIframePage src-base="/regwiki" :user-label="currentUser.name" height="calc(100vh - 84px)" />

<!-- 情况 2：HTTP 内网直连 -->
<RegWikiIframePage src-base="http://192.168.0.108:8000" :user-label="currentUser.name" />
```

组件会自动打开 `<srcBase>/?embed=1&user=<登录人>`（并在加载后通过 `postMessage` 同步更新登录人）：
- RegWiki 主站检测到 `?embed=1` 后自动隐藏顶部导航栏、「已收录数量」与「管理后台」入口，界面 100% 纯净；
- 所有搜索与 `👍/👎` 纠错请求自动附带 `X-RegWiki-Source: vue2_embed` 与 `X-RegWiki-User`，后台「使用监控与审计」与「纠错看板」可直接看到具体使用人。

### 2. HTTPS 业务系统 Nginx 透传配置（方案 B：代理整个 RegWiki `prod` 站点）
```nginx
location /regwiki/ {
    proxy_pass http://192.168.0.108:8000/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_buffering off;
    proxy_cache off;
    chunked_transfer_encoding on;
    proxy_read_timeout 180s;
}
```
> 注：若 RegWiki 部署在子路径 `/regwiki/` 下，需同步确保 `/api/` 也能正确转发至 RegWiki 后端（或直接给 RegWiki 分配独立二级域名如 `https://regwiki.company.local/` 并填入 `src-base="https://regwiki.company.local"`）。

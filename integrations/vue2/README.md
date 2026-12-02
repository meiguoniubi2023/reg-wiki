# RegWiki 智能搜索 — Vue 2 零依赖单文件集成说明

本目录提供与 RegWiki 主站首页（[SearchPortalView.vue](file:///d:/AI/reg-wiki-Antigravity/frontend/src/views/SearchPortalView.vue)）**1:1 视觉与功能同步**的 **Vue 2 独立单页组件**：

- 文件：[RegWikiSearchPage.vue](./RegWikiSearchPage.vue)
- **零外部依赖**：不依赖 Element UI / Element Plus、不依赖 `marked` / `axios`、不引用本仓库其他任何文件、不使用 TypeScript / ES2020 可选链语法（直接兼容 Vue 2.6 / 2.7 与老版 Webpack）；
- **防网关拦截**：全部接口请求在组件内使用浏览器原生 `window.fetch(..., { mode: 'cors', credentials: 'omit' })`，彻底绕开业务系统的 Axios 拦截器与网关封装；
- **界面纯净**：已移除右上角「已收录数量」与「管理后台」入口，所有 CSS 均带 `scoped` 与 `.rw-` 前缀，可直接无缝嵌进业务系统路由。

---

## 接入步骤（只需 2 步）

### 1. 复制文件并修改后端地址
将 `RegWikiSearchPage.vue` 复制到 Vue 2 业务系统（如 `src/views/RegWikiSearchPage.vue`），打开文件修改顶部的 `DEFAULT_API_BASE`：

```js
// 情况 A：业务系统是 https://（推荐在业务系统 Nginx 配置一条透传代理，避免浏览器拦截 HTTPS -> HTTP 混合内容）
const DEFAULT_API_BASE = '/regwiki-api'

// 情况 B：业务系统是 http:// 内网直连（RegWiki 后端已完全放开 CORS 与 Chrome PNA 预检）
const DEFAULT_API_BASE = 'http://192.168.0.108:8000'
```

也支持在路由/父组件中通过 prop 动态覆盖（并可选透传当前业务系统登录人姓名/工号到 RegWiki 使用审计看板）：
```html
<!-- 仅指定地址（默认自动标记来源为 vue2_embed 并记录客户端 IP） -->
<RegWikiSearchPage api-base="/regwiki-api" />

<!-- 可选：透传当前登录人标识，管理后台「使用监控与审计」即可同屏展示“用户标识 + IP” -->
<RegWikiSearchPage api-base="/regwiki-api" :user-label="currentUser.name" />
```

### 2. HTTPS 业务系统的 Nginx 透传配置参考（务必关闭缓冲以保留打字机流式效果）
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

# RegWiki 智能搜索 — Vue 2 / 业务系统 Iframe 集成指南

本目录提供面向 Vue 2 业务系统与 **企业低代码平台（Vue 2 → JSON 元数据编译）** 的极简零依赖 **`<iframe>` 嵌入壳组件** [RegWikiIframePage.vue](./RegWikiIframePage.vue)。

- **零同步成本**：外部业务系统只托管约 3.5 KB 的极简纯 ES5 壳组件，RegWiki 服务端升级（如收录范围悬浮窗、前台多语言文案与试用版提示弹框、3 档回答风格 + 极简数字角标、双语搜索、智能宽表/常规流式表、管理后台等）**自动实时生效，业务系统零发版**；
- **纯 ES5 低代码安全**：0 外部 `import`、0 ES6 语法、0 正则字面量、0 `>>>` 深度选择器，直接兼容老旧 Vue 2 与低代码平台编译；
- **视口高度严格幂等自适应 + 双栏防穿透滚动（彻底告别多层滚动条与缩水循环）**：
  - 壳组件默认 `height="auto"`（配合 `bottomOffset=8`），在挂载、`activated`（兼容 `<keep-alive>`）、窗口缩放与 iframe 加载时按**严格幂等公式**（`window.innerHeight - naturalTop - 静态 paddingBottom - bottomOffset`，保底 `460px`，绝不监听父容器动态高度）精确贴合宿主剩余可视高度，既杜绝撑出业务系统外层第二条滚动条，也彻底免疫 `height: auto` 宿主容器的缩水循环；若宿主页面最底部另有固定版权栏，传 `:bottom-offset="版权栏高度 + 8"` 即可精准贴合；
  - 主站识别 `?embed=1` 后去掉冗余顶栏（避免与宿主左上角标题重复）：默认搜索首页居中展示、右下角悬浮「试用说明 / 管理后台」；搜索结果态切换为极简单行固定搜索栏（左上角 `← 返回主页`）+ 左右双栏独立平滑滚动（整页 0 滚动条、`overscroll-behavior: contain` 阻断穿透带滚外层、点击右侧目录左栏精准定位），并同步保留右下角悬浮「← 返回搜索主页」（底部预留 `84px` 留白零遮挡）；「复制结论」内置 `navigator.clipboard` + 隐藏 `<textarea>` `execCommand('copy')` 双通道，兼容 HTTP 内网与受限 iframe。
- **自动识别中文登录人 + 全链路审计**：未显式传入 `:user-label` 时，自动调用 `this.$service.base.getUserInfoSync().userCN` 获取当前业务系统登录人，并通过 `/?embed=1&user=xxx` 及 `postMessage` 透传至 RegWiki；所有前台搜索、`👍/👎` 纠错及后台操作均自动附带 `X-RegWiki-Source: vue2_embed` 与 `X-RegWiki-User` 写入审计日志。

---

## 接入步骤

### 1. 复制壳组件到 Vue 2 业务系统 / 低代码平台
将 [RegWikiIframePage.vue](./RegWikiIframePage.vue) 导入页面并传入 RegWiki 主站访问地址（如未传 `:user-label` 将自动读取 `getUserInfoSync().userCN`）：

```html
<!-- 情况 1：HTTPS 业务系统（Nginx 同源代理 /regwiki -> RegWiki prod 单端口服务，默认 height="auto" 自动贴合可视高度） -->
<RegWikiIframePage src-base="/regwiki" />

<!-- 情况 2：HTTP 内网直连（可按需传 user-label、bottom-offset 或手动固定 height；若宿主底部有 36px 版权栏可传 :bottom-offset="44"） -->
<RegWikiIframePage src-base="http://192.168.0.108:18801" :user-label="currentUser.name" :bottom-offset="8" />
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

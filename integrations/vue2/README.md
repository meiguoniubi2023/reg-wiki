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
<!-- 情况 1：业务系统同时支持 HTTP / HTTPS，且无权改业务系统网关（推荐：RegWiki 配公司内网 CA 证书启用 HTTPS） -->
<RegWikiIframePage src-base="https://10.x.x.x:18801" />

<!-- 情况 2：HTTPS 业务系统有网关反代权限（Nginx 同源代理 /regwiki/ -> RegWiki prod 单端口服务，前端已支持相对路径 ./assets 与 ./api） -->
<RegWikiIframePage src-base="/regwiki" />

<!-- 情况 3：证书切换过渡期（HTTP 宿主走 src-base，HTTPS 宿主自动切至 https-src-base） -->
<RegWikiIframePage
  src-base="http://10.x.x.x:18801"
  https-src-base="https://10.x.x.x:18801"
  :user-label="currentUser.name"
  :bottom-offset="8"
/>

<!-- 情况 4：RegWiki 暂未配证书且业务系统支持 HTTP/HTTPS 双入口（按浏览器实测探测，仅对打不开的浏览器提供同页切换 HTTP，不影响能正常显示的 HTTPS 浏览器） -->
<RegWikiIframePage
  src-base="http://10.x.x.x:18801"
  :allow-http-downgrade="true"
  :auto-downgrade-to-http="false"
  http-origin=""
/>
```

### 2. 业务系统 HTTPS 访问的接入方式

> **注意**：部分现代浏览器会拦截 `https://` 页面内嵌明文 `http://IP:端口` iframe（Active Mixed Content）。若保持全程在嵌入页内显示（不弹新窗口），请按需选择：

1. **方式 A（无需改业务系统网关，根治推荐）**：向公司 IT 申请一张由**公司内网根 CA 签发**的 PEM 服务器证书（SAN 写 RegWiki 服务器 IP 即可，无需域名；**切勿用自签名证书**），在 `backend/.env` 中配置 `SSL_CERTFILE` 与 `SSL_KEYFILE` 后热重启 RegWiki 服务，组件 `src-base` 统一改为 `https://<IP>:18801`（HTTP 与 HTTPS 业务系统页面均可直接原地内嵌）。
2. **方式 B（有业务系统 Nginx/网关权限，长期最优）**：加 1 条同源反代即可（RegWiki 前端已采用 `./assets` 与 `./api` 相对路径，绝不污染业务系统自己的 `/api/`）：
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
3. **方式 C（证书审批期间的过渡兜底 · 仅影响实际打不开的浏览器）**：
   - `RegWikiIframePage.vue` 始终先正常加载 `<iframe>`，并监听 RegWiki 发出的 `regwiki:ready` 跨源握手；**能正常显示的 HTTPS 浏览器零感知、零跳转**；
   - 仅当某个用户的浏览器被混合内容拦截、超过 `mixed-check-timeout`（默认 `3500` ms）仍未完成握手时，才在页内浮现提示卡与 **「切换至 HTTP 模式访问（当前页刷新）」** 按钮（默认 `allow-http-downgrade="true"`，若业务系统 HTTP 使用非 80 端口可传 `http-origin="http://host:端口"`）；
   - 如需对受限浏览器自动跳 HTTP，可传 `:auto-downgrade-to-http="true"`（内置 15 秒 `sessionStorage` 防死循环熔断，若被 HSTS 或 SSO 弹回 HTTPS 会自动停止跳转并提示原因）；
   - **部署顺序提醒**：启用方式 C 时，须**先更新 RegWiki 服务端的 `frontend/dist/`**（发送 `regwiki:ready` 握手），再更新业务系统的 `RegWikiIframePage.vue`。

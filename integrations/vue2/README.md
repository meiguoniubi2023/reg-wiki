# RegWiki 智能搜索 — Vue 2 / 业务系统 Iframe 集成指南

本目录提供面向 Vue 2 业务系统与 **企业低代码平台（Vue 2 → JSON 元数据编译）** 的极简零依赖 **`<iframe>` 嵌入壳组件** [RegWikiIframePage.vue](./RegWikiIframePage.vue)。

- **零同步成本**：外部业务系统只托管约 3.5 KB 的极简纯 ES5 壳组件，RegWiki 服务端升级（如收录范围悬浮窗、前台多语言文案与试用版提示弹框、3 档回答风格 + 极简数字角标、双语搜索、智能宽表/常规流式表、管理后台等）**自动实时生效，业务系统零发版**；
- **纯 ES5 低代码安全**：0 外部 `import`、0 ES6 语法、0 正则字面量、0 `>>>` 深度选择器，直接兼容老旧 Vue 2 与低代码平台编译；
- **视口高度严格幂等自适应 + 双栏防穿透滚动（彻底告别多层滚动条与缩水循环）**：
  - 壳组件默认 `height="auto"`（配合 `bottomOffset=8`），在挂载、`activated`（兼容 `<keep-alive>`）、窗口缩放与 iframe 加载时按**严格幂等公式**（`window.innerHeight - naturalTop - 静态 paddingBottom - bottomOffset`，保底 `460px`，绝不监听父容器动态高度）精确贴合宿主剩余可视高度，既杜绝撑出业务系统外层第二条滚动条，也彻底免疫 `height: auto` 宿主容器的缩水循环；若宿主页面最底部另有固定版权栏，传 `:bottom-offset="版权栏高度 + 8"` 即可精准贴合；
  - 主站识别 `?embed=1` 后去掉冗余顶栏（避免与宿主左上角标题重复）：默认搜索首页居中展示、右下角悬浮「试用说明 / 管理后台 ↗」；点击嵌入页中的「管理后台 ↗」会**先在当前页弹出管理员口令验证框**（普通员工误点不会弹出新标签页），口令验证通过后由后端签发 **60 秒单次有效换票码（服务端绑定当前操作人，URL 绝不携带任何用户信息）** 并自动在浏览器新标签页以全屏独立模式打开后台，换票完成后自动将地址栏清空为无参根路径（如 `/` 或 `/regwiki/`，后台态与操作人安全存于该页签 `sessionStorage`，刷新保持在后台）；若浏览器拦截自动弹窗，弹窗内会自动提供一键「打开全屏管理后台 ↗」按钮；搜索结果态切换为极简单行固定搜索栏（左上角 `← 返回主页`）+ 左右双栏独立平滑滚动（整页 0 滚动条、`overscroll-behavior: contain` 阻断穿透带滚外层、点击右侧目录左栏精准定位），并同步保留右下角悬浮「← 返回搜索主页」（底部预留 `84px` 留白零遮挡）；「复制结论」内置 `navigator.clipboard` + 隐藏 `<textarea>` `execCommand('copy')` 双通道，兼容 HTTP 内网与受限 iframe。
- **自动识别登录人（纯内存 `postMessage`，URL 零敏感信息）+ 全链路审计**：未显式传入 `:user-label` 时，自动调用 `this.$service.base.getUserInfoSync().userCN` 获取当前业务系统登录人，iframe 地址仅使用纯 `/?embed=1`（不再在 URL 中拼接明文 `user=` 参数，避免暴露在地址栏、F12 与网关日志中），改由 `postMessage`（`regwiki:ready` / `regwiki:set-user`）在内存中同步至 RegWiki；所有前台搜索、`👍/👎` 纠错及后台操作均自动附带 `X-RegWiki-Source: vue2_embed` 与 `X-RegWiki-User` 写入审计日志。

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

<!-- 情况 4：RegWiki 暂未配证书且业务系统支持 HTTP/HTTPS 双入口（组件默认安全不自动降级，被拦截时在顶部给出引导条；若双协议过渡期希望不支持的浏览器在当前页静默自动跳 1 次 HTTP，显式传 :auto-downgrade-to-http="true" 即可；不影响能正常显示的 HTTPS 浏览器） -->
<RegWikiIframePage
  src-base="http://10.x.x.x:18801"
  :auto-downgrade-to-http="true"
  http-origin=""
/>
```

> **若直接将 `RegWikiIframePage.vue` 复制到业务系统作为独立路由/子页面使用（无外层父组件传 props）**：直接修改复制到业务系统的那份文件中 `props.srcBase.default`（改为实际地址或 `/regwiki`）；若双协议过渡期需要自动切换 HTTP，将 `props.autoDowngradeToHttp.default` 临时改为 `true` 即可（后续切为反代或 HTTPS 时改回 `false`）。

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
3. **方式 C（证书审批期间的过渡兜底 · 默认安全不擅自降级，按需显式开启自动切 HTTP，绝不误伤正常浏览器）**：
   - `RegWikiIframePage.vue` 始终完整展示下方 `<iframe>`（绝不用全屏遮罩盖住页面），并监听 RegWiki `index.html` 首包毫秒级发出的 `regwiki:html-loaded` / `regwiki:ready` 跨源握手（纯字符串 `origin` 校验，兼容低代码 / 微前端 Proxy 沙箱）；**能正常显示的 HTTPS 浏览器零感知、零跳转、零提示条**；
   - **默认安全策略**（`auto-downgrade-to-http="false"`）：当超过 `mixed-check-timeout`（默认 `6000` ms）仍未收到首包握手时，不擅自整页降级宿主 HTTPS，而是在顶部展示可关闭（`×`）的明确引导条；若 `allow-http-downgrade="true"`（默认），提供手动「切换至 HTTP 访问」按钮；若传入 `:allow-http-downgrade="false"`，隐藏按钮并明确提示联系管理员配置 HTTPS 或同源反向代理；
   - **双协议过渡期自动切 HTTP**：若你的业务系统同时支持标准域名 HTTP/HTTPS 且希望不支持混合内容的浏览器自动在当前页静默切 1 次 HTTP，显式传入 `:auto-downgrade-to-http="true"` 即可（内置 `sessionStorage` 同标签页会话级 1 次锁，若被 HSTS 或 SSO 弹回 HTTPS 自动停止并提示，绝不死循环；非标准端口如 `:8443` 必须同时传 `http-origin="http://host:端口"` 才允许降级）；
   - **部署顺序提醒**：务必**先更新 RegWiki 服务端的 `backend/app/main.py`（禁用 `index.html` 缓存）与 `frontend/dist/`（含 `index.html` 首包握手）**，再同步业务系统的 `RegWikiIframePage.vue`。

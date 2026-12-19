<template>
  <div class="rw-iframe-host" :style="hostStyle">
    <div v-if="showAppLoadFailedBanner" class="rw-mixed-bar is-warn">
      <div class="rw-mixed-bar-text">
        <span>知识库页面脚本未能正常加载（可能因网络抖动或静态资源被拦截），请点击右侧重新加载。</span>
      </div>
      <div class="rw-mixed-bar-actions">
        <button type="button" class="rw-mixed-btn" @click="reloadIframe">
          重新加载
        </button>
        <button
          type="button"
          class="rw-mixed-close"
          title="关闭提示条"
          @click="dismissAppLoadBanner"
        >
          ×
        </button>
      </div>
    </div>
    <div v-else-if="showMixedBanner" class="rw-mixed-bar" :class="{ 'is-warn': downgradeLoopDetected || hasNonStandardPortBlock || !canSwitchToHttp }">
      <div class="rw-mixed-bar-text">
        <span v-if="downgradeLoopDetected">
          已尝试切换至 HTTP，但浏览器或网关自动跳回了 HTTPS（可能启用了 HSTS），请联系管理员为知识库配置 HTTPS 证书。
        </span>
        <span v-else-if="hasNonStandardPortBlock">
          当前业务系统使用自定义 HTTPS 端口且浏览器拦截了明文 HTTP 嵌入页；请联系管理员配置 http-origin 或为知识库启用 HTTPS。
        </span>
        <span v-else-if="!canSwitchToHttp">
          当前页面因 HTTPS 浏览器安全限制无法加载明文 HTTP 嵌入页，已禁止切换至 HTTP；请联系管理员为知识库配置 HTTPS 证书或同源反向代理。
        </span>
        <span v-else>
          若下方页面空白或无法加载（HTTPS 浏览器安全限制），可点击右侧切换至 HTTP 模式访问（当前页刷新，不弹新窗口）。
        </span>
      </div>
      <div class="rw-mixed-bar-actions">
        <button
          v-if="canSwitchToHttp && !downgradeLoopDetected"
          type="button"
          class="rw-mixed-btn"
          @click="switchToHttpMode"
        >
          切换至 HTTP 访问
        </button>
        <button
          type="button"
          class="rw-mixed-close"
          title="关闭提示条"
          @click="dismissMixedBanner"
        >
          ×
        </button>
      </div>
    </div>
    <iframe
      :key="iframeReloadKey"
      ref="frameRef"
      class="rw-iframe-el"
      :src="iframeSrc"
      :style="frameStyle"
      frameborder="0"
      allow="clipboard-write"
      title="企业法规智能搜索"
      @load="onFrameLoad"
    ></iframe>
  </div>
</template>

<script>
export default {
  name: 'RegWikiIframePage',
  props: {
    // RegWiki 主站访问根路径：推荐配为公司受信任 HTTPS 地址（如 'https://10.x.x.x:18801'）或同源反代路径 '/regwiki'；HTTP 内网可填 'http://服务器IP:18801'
    srcBase: {
      type: String,
      default: '/regwiki',
    },
    // 可选：当业务系统以 HTTPS 打开时优先使用的 HTTPS 地址（便于证书切换过渡期：HTTP 访问走 srcBase，HTTPS 访问自动走 httpsSrcBase）
    httpsSrcBase: {
      type: String,
      default: '',
    },
    // 可选：当前业务系统登录人姓名/工号，自动透传至 RegWiki 使用监控与纠错看板
    userLabel: {
      type: String,
      default: '',
    },
    // 容器高度：默认 'auto' 按视口剩余高度幂等计算（绝不依赖父容器动态高度，避免反馈缩水）；也可手动传固定 CSS 高度如 'calc(100vh - 110px)'
    height: {
      type: String,
      default: 'auto',
    },
    // 仅在 height='auto' 时生效：距浏览器底部的额外安全缓冲像素（若宿主底部有固定版权栏，可调大为版权栏高度 + 8）
    bottomOffset: {
      type: Number,
      default: 8,
    },
    // HTTPS 宿主内嵌 HTTP 目标时，等待 RegWiki 首包握手的超时毫秒数（默认 6000ms，兼容跨洲高延迟网络）
    mixedCheckTimeout: {
      type: Number,
      default: 6000,
    },
    // 是否在顶部展示混合内容轻量提示条（默认 false：静默无感，避免用户误以为系统报错；按需可传 true 显示提示条）
    showMixedNotice: {
      type: Boolean,
      default: false,
    },
    // 当 showMixedNotice=true 显示提示条时，是否在提示条中提供「切换至 HTTP 访问」手动按钮
    allowHttpDowngrade: {
      type: Boolean,
      default: true,
    },
    // 当检测到当前浏览器拦截混合内容（超时未握手）时，是否自动在当前页静默切换至 HTTP（默认 false：安全默认，绝不擅自把 HTTPS 业务系统整页降级；若双协议过渡期需自动跳转可显式传 true，内置同标签页会话级仅尝试 1 次防死循环锁）
    autoDowngradeToHttp: {
      type: Boolean,
      default: false,
    },
    // 可选：显式指定业务系统的 HTTP 源（如 'http://10.x.x.x:8080'）；留空则自动将当前地址的 https:// 替换为 http://
    httpOrigin: {
      type: String,
      default: '',
    },
  },
  data: function () {
    return {
      computedHeight: 'calc(100vh - 110px)',
      resizeTimer: null,
      initTimers: [],
      htmlLoaded: false,
      frameReady: false,
      appLoadFailed: false,
      appLoadBannerDismissed: false,
      mixedBlockedDetected: false,
      downgradeLoopDetected: false,
      bannerDismissed: false,
      mixedCheckTimer: null,
      appLoadTimer: null,
      iframeReloadKey: 0,
      lastSyncedUser: '',
    }
  },
  computed: {
    isHostHttps: function () {
      return typeof window !== 'undefined' && window.location && window.location.protocol === 'https:'
    },
    effectiveSrcBase: function () {
      var httpsBase = String(this.httpsSrcBase || '').trim()
      if (this.isHostHttps && httpsBase) {
        return httpsBase
      }
      return String(this.srcBase || '').trim()
    },
    isPotentialMixedContent: function () {
      if (!this.isHostHttps) return false
      var lower = this.effectiveSrcBase.toLowerCase()
      return lower.indexOf('http://') === 0
    },
    hasNonStandardHttpsPort: function () {
      if (!this.isHostHttps || typeof window === 'undefined' || !window.location) return false
      var port = String(window.location.port || '').trim()
      return Boolean(port && port !== '443')
    },
    hasNonStandardPortBlock: function () {
      return Boolean(this.hasNonStandardHttpsPort && !String(this.httpOrigin || '').trim())
    },
    showAppLoadFailedBanner: function () {
      return Boolean(this.appLoadFailed && !this.frameReady && !this.appLoadBannerDismissed)
    },
    showMixedBanner: function () {
      if (!this.isPotentialMixedContent || this.htmlLoaded || this.frameReady || !this.mixedBlockedDetected || this.bannerDismissed) {
        return false
      }
      return Boolean(
        this.showMixedNotice ||
          this.downgradeLoopDetected ||
          this.hasNonStandardPortBlock ||
          !this.allowHttpDowngrade ||
          !this.autoDowngradeToHttp
      )
    },
    httpFallbackUrl: function () {
      if (typeof window === 'undefined' || !window.location) return ''
      var customOrigin = String(this.httpOrigin || '').trim()
      while (customOrigin.length > 0 && customOrigin.charAt(customOrigin.length - 1) === String.fromCharCode(47)) {
        customOrigin = customOrigin.slice(0, customOrigin.length - 1)
      }
      if (customOrigin) {
        return (
          customOrigin +
          (window.location.pathname || String.fromCharCode(47)) +
          (window.location.search || '') +
          (window.location.hash || '')
        )
      }
      // 非标准 HTTPS 端口（如 :8443）在未显式提供 httpOrigin 时禁止盲目替换为 http://host:8443，避免整页跳入错误页
      if (this.hasNonStandardHttpsPort) {
        return ''
      }
      var href = String(window.location.href || '')
      if (href.toLowerCase().indexOf('https://') === 0) {
        return 'http://' + href.slice(8)
      }
      return ''
    },
    canSwitchToHttp: function () {
      return Boolean(this.allowHttpDowngrade && this.httpFallbackUrl)
    },
    iframeSrc: function () {
      var base = this.effectiveSrcBase
      while (base.length > 0 && base.charAt(base.length - 1) === String.fromCharCode(47)) {
        base = base.slice(0, base.length - 1)
      }
      // 不再在 iframe URL 中拼接明文 user 参数（避免出现在开发者工具与网关日志中），改由 postMessage 在内存中传递
      return base + String.fromCharCode(47) + '?embed=1'
    },
    effectiveHeight: function () {
      if (this.height && this.height !== 'auto') {
        return this.height
      }
      return this.computedHeight
    },
    hostStyle: function () {
      return {
        height: this.effectiveHeight,
      }
    },
    frameStyle: function () {
      return {
        height: '100%',
      }
    },
  },
  watch: {
    userLabel: function () {
      this.syncUserToFrame(true)
    },
    height: function () {
      this.updateFrameHeight()
    },
    bottomOffset: function () {
      this.updateFrameHeight()
    },
    iframeSrc: function () {
      this.startMixedProbe()
    },
    autoDowngradeToHttp: function (val) {
      if (
        val &&
        this.allowHttpDowngrade &&
        this.isPotentialMixedContent &&
        !this.htmlLoaded &&
        !this.frameReady &&
        this.mixedBlockedDetected
      ) {
        this.tryAutoDowngradeToHttp()
      }
    },
    showMixedNotice: function () {
      if (
        this.isPotentialMixedContent &&
        !this.htmlLoaded &&
        !this.frameReady &&
        !this.mixedBlockedDetected &&
        !this.mixedCheckTimer
      ) {
        this.startMixedProbe()
      }
    },
  },
  mounted: function () {
    var self = this
    this.updateFrameHeight()
    this.$nextTick(function () {
      self.updateFrameHeight()
    })
    // 仅做 2 次一次性延时校准（覆盖宿主顶栏/标签栏异步渲染），不使用 ResizeObserver 监听父元素以杜绝缩水死循环
    this.initTimers.push(
      setTimeout(function () {
        self.updateFrameHeight()
      }, 150)
    )
    this.initTimers.push(
      setTimeout(function () {
        self.updateFrameHeight()
      }, 500)
    )
    if (typeof window !== 'undefined' && window.addEventListener) {
      window.addEventListener('resize', this.scheduleHeightUpdate)
      window.addEventListener('message', this.handleWindowMessage)
    }
    this.startMixedProbe()
  },
  activated: function () {
    this.updateFrameHeight()
    this.syncUserToFrame(false)
    if (this.isPotentialMixedContent && !this.htmlLoaded && !this.frameReady) {
      this.pingFrame()
      if (!this.mixedBlockedDetected && !this.mixedCheckTimer) {
        this.startMixedProbe()
      }
    }
  },
  beforeDestroy: function () {
    if (typeof window !== 'undefined' && window.removeEventListener) {
      window.removeEventListener('resize', this.scheduleHeightUpdate)
      window.removeEventListener('message', this.handleWindowMessage)
    }
    if (this.resizeTimer) {
      clearTimeout(this.resizeTimer)
      this.resizeTimer = null
    }
    this.clearMixedCheckTimer()
    this.clearAppLoadTimer()
    for (var i = 0; i < this.initTimers.length; i++) {
      clearTimeout(this.initTimers[i])
    }
    this.initTimers = []
  },
  methods: {
    clearMixedCheckTimer: function () {
      if (this.mixedCheckTimer) {
        clearTimeout(this.mixedCheckTimer)
        this.mixedCheckTimer = null
      }
    },
    clearAppLoadTimer: function () {
      if (this.appLoadTimer) {
        clearTimeout(this.appLoadTimer)
        this.appLoadTimer = null
      }
    },
    startAppLoadTimer: function () {
      var self = this
      this.clearAppLoadTimer()
      if (this.frameReady) return
      this.appLoadTimer = setTimeout(function () {
        self.appLoadTimer = null
        if (!self.frameReady) {
          self.appLoadFailed = true
        }
      }, 10000)
    },
    dismissAppLoadBanner: function () {
      this.appLoadBannerDismissed = true
    },
    reloadIframe: function () {
      this.appLoadFailed = false
      this.appLoadBannerDismissed = false
      this.htmlLoaded = false
      this.frameReady = false
      this.iframeReloadKey = this.iframeReloadKey + 1
      this.startMixedProbe()
    },
    normalizeOrigin: function (rawUrl) {
      var s = String(rawUrl || '').trim().toLowerCase()
      if (!s) return ''
      var protoEnd = s.indexOf('://')
      if (protoEnd < 0) return ''
      var proto = s.slice(0, protoEnd)
      var rest = s.slice(protoEnd + 3)
      var slashIdx = rest.indexOf(String.fromCharCode(47))
      var hostPort = slashIdx >= 0 ? rest.slice(0, slashIdx) : rest
      if (!hostPort) return ''
      if (proto === 'http' && hostPort.slice(-3) === ':80') {
        hostPort = hostPort.slice(0, hostPort.length - 3)
      } else if (proto === 'https' && hostPort.slice(-4) === ':443') {
        hostPort = hostPort.slice(0, hostPort.length - 4)
      }
      return proto + '://' + hostPort
    },
    hasAttemptedDowngradeInSession: function () {
      try {
        if (typeof window === 'undefined' || !window.sessionStorage) return false
        return window.sessionStorage.getItem('rw_http_downgrade_tried') === '1'
      } catch (_e) {
        return false
      }
    },
    markDowngradeAttempt: function () {
      try {
        if (typeof window !== 'undefined' && window.sessionStorage) {
          window.sessionStorage.setItem('rw_http_downgrade_tried', '1')
        }
      } catch (_e) {
        // ignore storage quota or privacy restrictions
      }
    },
    startMixedProbe: function () {
      var self = this
      this.clearMixedCheckTimer()
      this.clearAppLoadTimer()
      this.htmlLoaded = false
      this.frameReady = false
      this.appLoadFailed = false
      this.appLoadBannerDismissed = false
      this.mixedBlockedDetected = false
      this.downgradeLoopDetected = false
      this.bannerDismissed = false
      if (!this.isPotentialMixedContent) return

      var ms = Number(this.mixedCheckTimeout)
      if (isNaN(ms) || ms < 500) {
        ms = 6000
      }
      this.mixedCheckTimer = setTimeout(function () {
        self.mixedCheckTimer = null
        if (self.htmlLoaded || self.frameReady || !self.isPotentialMixedContent) return
        self.mixedBlockedDetected = true
        if (self.hasAttemptedDowngradeInSession()) {
          self.downgradeLoopDetected = true
          return
        }
        if (self.allowHttpDowngrade && self.autoDowngradeToHttp) {
          self.tryAutoDowngradeToHttp()
        }
      }, ms)
    },
    handleWindowMessage: function (e) {
      if (!e || !e.data || typeof e.data !== 'object') return
      var msgType = e.data.type
      if (msgType !== 'regwiki:ready' && msgType !== 'regwiki:html-loaded' && msgType !== 'regwiki:copy') return
      // 使用纯字符串 origin 校验（避免低代码/微前端 Proxy 沙箱中 e.source !== frame.contentWindow 误判）
      var expectedOrigin = this.normalizeOrigin(this.effectiveSrcBase)
      var actualOrigin = this.normalizeOrigin(e.origin)
      if (expectedOrigin && actualOrigin && expectedOrigin !== actualOrigin) {
        return
      }
      if (msgType === 'regwiki:copy') {
        this.handleHostCopyRequest(e)
        return
      }
      if (msgType === 'regwiki:html-loaded') {
        // HTML 首包已到达：说明浏览器未拦截混合内容，立刻取消整页 HTTP 降级；继续等待 Vue 应用真正挂载
        this.htmlLoaded = true
        this.mixedBlockedDetected = false
        this.downgradeLoopDetected = false
        this.clearMixedCheckTimer()
        if (!this.frameReady) {
          this.startAppLoadTimer()
        }
        return
      }
      this.htmlLoaded = true
      this.frameReady = true
      this.appLoadFailed = false
      this.mixedBlockedDetected = false
      this.downgradeLoopDetected = false
      this.clearMixedCheckTimer()
      this.clearAppLoadTimer()
      this.syncUserToFrame(false)
    },
    handleHostCopyRequest: function (e) {
      var text = typeof e.data.text === 'string' ? e.data.text : ''
      var reqId = e.data.requestId
      var replyTarget = e.source || (this.$refs.frameRef && this.$refs.frameRef.contentWindow)
      var reply = function (ok) {
        if (!replyTarget || !replyTarget.postMessage) return
        try {
          replyTarget.postMessage({ type: 'regwiki:copy-result', requestId: reqId, ok: Boolean(ok) }, '*')
        } catch (_err) {
          // ignore postMessage errors
        }
      }
      if (!text) {
        reply(false)
        return
      }
      var syncCopy = function (str) {
        if (typeof document === 'undefined' || !document.body) return false
        var ta = document.createElement('textarea')
        ta.value = str
        ta.style.position = 'fixed'
        ta.style.top = '0'
        ta.style.left = '0'
        ta.style.width = '1px'
        ta.style.height = '1px'
        ta.style.opacity = '0'
        document.body.appendChild(ta)
        var ok = false
        try {
          ta.focus()
          ta.select()
          ta.setSelectionRange(0, str.length)
          ok = typeof document.execCommand === 'function' && document.execCommand('copy')
        } catch (_err) {
          ok = false
        }
        document.body.removeChild(ta)
        return ok
      }
      if (syncCopy(text)) {
        reply(true)
        return
      }
      if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(
          function () {
            reply(true)
          },
          function () {
            reply(false)
          }
        )
        return
      }
      reply(false)
    },
    dismissMixedBanner: function () {
      this.bannerDismissed = true
    },
    pingFrame: function () {
      var frame = this.$refs.frameRef
      if (!frame || !frame.contentWindow || !frame.contentWindow.postMessage) return
      try {
        frame.contentWindow.postMessage({ type: 'regwiki:ping' }, '*')
      } catch (_e) {
        // ignore cross-origin postMessage restrictions
      }
    },
    tryAutoDowngradeToHttp: function () {
      if (!this.allowHttpDowngrade) return
      var targetUrl = this.httpFallbackUrl
      if (!targetUrl) return
      if (this.hasAttemptedDowngradeInSession()) {
        this.downgradeLoopDetected = true
        return
      }
      this.markDowngradeAttempt()
      try {
        window.location.replace(targetUrl)
      } catch (_e) {
        window.location.href = targetUrl
      }
    },
    switchToHttpMode: function () {
      var targetUrl = this.httpFallbackUrl
      if (!targetUrl) return
      this.markDowngradeAttempt()
      try {
        window.location.replace(targetUrl)
      } catch (_e) {
        window.location.href = targetUrl
      }
    },
    resolveUserLabel: function () {
      var u = String(this.userLabel || '').trim()
      if (!u) {
        try {
          if (
            this.$service &&
            this.$service.base &&
            typeof this.$service.base.getUserInfoSync === 'function'
          ) {
            var info = this.$service.base.getUserInfoSync()
            var hostName = info && (info.userCN || info.userName || info.name)
            u = String(hostName || '').trim()
          }
        } catch (_e) {
          // ignore if host platform $service is unavailable
        }
      }
      return u.slice(0, 64)
    },
    findScrollContainer: function (el) {
      if (!el || typeof window === 'undefined' || !window.getComputedStyle) return null
      var cur = el.parentElement
      while (cur && cur !== document.body && cur !== document.documentElement) {
        var style = window.getComputedStyle(cur)
        var oy = style ? style.overflowY : ''
        if (oy === 'auto' || oy === 'scroll' || oy === 'overlay') {
          return cur
        }
        cur = cur.parentElement
      }
      return null
    },
    scheduleHeightUpdate: function () {
      var self = this
      if (this.resizeTimer) {
        clearTimeout(this.resizeTimer)
      }
      this.resizeTimer = setTimeout(function () {
        self.resizeTimer = null
        self.updateFrameHeight()
      }, 60)
    },
    updateFrameHeight: function () {
      if (this.height && this.height !== 'auto') {
        this.computedHeight = this.height
        return
      }
      if (typeof window === 'undefined') return
      var el = this.$el
      if (!el || typeof el.getBoundingClientRect !== 'function') return

      var rect = el.getBoundingClientRect()
      var gap = Number(this.bottomOffset)
      if (isNaN(gap) || gap < 0) {
        gap = 8
      }

      // 仅读取宿主滚动容器的静态 paddingBottom 与当前 scrollTop，绝不读取父容器动态 clientHeight，保证计算严格幂等、永不自反馈缩水
      var scrollParent = this.findScrollContainer(el)
      var padBottom = 0
      var parentScrollTop = 0
      if (scrollParent && window.getComputedStyle) {
        var pStyle = window.getComputedStyle(scrollParent)
        padBottom = pStyle ? parseFloat(pStyle.paddingBottom) || 0 : 0
        parentScrollTop = scrollParent.scrollTop || 0
      }

      var rawTop = rect && typeof rect.top === 'number' ? rect.top + parentScrollTop : 0
      var naturalTop = Math.max(0, Math.ceil(rawTop))
      var avail = Math.floor(window.innerHeight - naturalTop - padBottom - gap)
      this.computedHeight = Math.max(460, avail) + 'px'
    },
    onFrameLoad: function () {
      this.updateFrameHeight()
      this.syncUserToFrame(false)
      this.pingFrame()
      if (!this.frameReady) {
        this.startAppLoadTimer()
      }
    },
    syncUserToFrame: function (forceEmpty) {
      var frame = this.$refs.frameRef
      if (!frame || !frame.contentWindow || !frame.contentWindow.postMessage) return
      var u = this.resolveUserLabel()
      // 若用户从已登录态切换/退出为空值，必须显式发送空字符串清空子页上下文（防止审计串记上一位用户）
      if (!u && !forceEmpty && !this.lastSyncedUser) return
      try {
        frame.contentWindow.postMessage(
          {
            type: 'regwiki:set-user',
            userLabel: u,
          },
          '*'
        )
        this.lastSyncedUser = u
      } catch (_e) {
        // ignore cross-origin postMessage restrictions
      }
    },
  },
}
</script>

<style>
.rw-iframe-host {
  display: flex;
  flex-direction: column;
  width: 100%;
  min-height: 460px;
  box-sizing: border-box;
  overflow: hidden;
  background: #f8fafc;
}
.rw-iframe-host .rw-iframe-el {
  flex: 1 1 auto;
  min-height: 0;
  display: block;
  width: 100%;
  height: 100%;
  border: 0;
  background: transparent;
}
.rw-iframe-host .rw-mixed-bar {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 14px;
  background: #eff6ff;
  border-bottom: 1px solid #bfdbfe;
  color: #1e3a8a;
  font-size: 13px;
  line-height: 1.5;
  box-sizing: border-box;
}
.rw-iframe-host .rw-mixed-bar.is-warn {
  background: #fef2f2;
  border-bottom-color: #fecaca;
  color: #991b1b;
}
.rw-iframe-host .rw-mixed-bar-text {
  flex: 1 1 auto;
  min-width: 0;
}
.rw-iframe-host .rw-mixed-bar-actions {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 8px;
}
.rw-iframe-host .rw-mixed-btn {
  display: inline-block;
  padding: 5px 12px;
  border: 0;
  border-radius: 6px;
  background: #2563eb;
  color: #ffffff;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.rw-iframe-host .rw-mixed-btn:hover {
  background: #1d4ed8;
}
.rw-iframe-host .rw-mixed-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: #64748b;
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}
.rw-iframe-host .rw-mixed-close:hover {
  background: rgba(15, 23, 42, 0.08);
  color: #0f172a;
}
</style>

<template>
  <div class="rw-iframe-host" :style="hostStyle">
    <iframe
      ref="frameRef"
      class="rw-iframe-el"
      :src="iframeSrc"
      :style="frameStyle"
      frameborder="0"
      allow="clipboard-write"
      title="企业法规智能搜索"
      @load="onFrameLoad"
    ></iframe>
    <div v-if="showMixedOverlay" class="rw-mixed-notice">
      <div class="rw-mixed-card">
        <div class="rw-mixed-title">当前浏览器暂无法在 HTTPS 下加载内嵌知识库</div>
        <div class="rw-mixed-desc">
          检测到当前业务系统通过 <strong>HTTPS</strong> 打开，而您的浏览器阻止了内嵌明文 <strong>HTTP</strong> 知识库地址（<code>{{ effectiveSrcBase }}</code>）。
        </div>
        <div v-if="downgradeLoopDetected" class="rw-mixed-warn">
          已尝试切换至 HTTP，但浏览器或业务网关自动跳回了 HTTPS（可能启用了 HSTS 或强制 HTTPS 策略），无法自动降级。
        </div>
        <div v-if="canSwitchToHttp" class="rw-mixed-actions">
          <button type="button" class="rw-mixed-btn" @click="switchToHttpMode">
            切换至 HTTP 模式访问（当前页刷新）
          </button>
          <div class="rw-mixed-action-note">
            将在当前窗口切换为 HTTP 地址（不弹新窗口），若提示重新登录属浏览器跨协议正常现象。
          </div>
        </div>
        <div class="rw-mixed-tip">
          长期建议：联系管理员为 RegWiki 配置公司内网受信任 CA 证书以启用 HTTPS（并将 <code>src-base</code> / <code>https-src-base</code> 更新为 HTTPS 地址）。
        </div>
      </div>
    </div>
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
    // HTTPS 宿主内嵌 HTTP 目标时，等待 RegWiki 握手确认的超时毫秒数（仅对实际被拦截打不开的浏览器生效）
    mixedCheckTimeout: {
      type: Number,
      default: 3500,
    },
    // 当检测到当前浏览器拦截混合内容时，是否显示「切换至 HTTP 模式访问」按钮
    allowHttpDowngrade: {
      type: Boolean,
      default: true,
    },
    // 可选：当检测到当前浏览器拦截混合内容时，是否自动在当前页跳转至 HTTP（内置 15 秒防死循环熔断，默认关闭以防打断未保存页面）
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
      frameReady: false,
      mixedBlockedDetected: false,
      downgradeLoopDetected: false,
      mixedCheckTimer: null,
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
    showMixedOverlay: function () {
      return Boolean(this.isPotentialMixedContent && !this.frameReady && this.mixedBlockedDetected)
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
      var query = '?embed=1'
      var u = this.resolveUserLabel()
      if (u) {
        query = query + '&user=' + encodeURIComponent(u)
      }
      return base + String.fromCharCode(47) + query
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
      this.syncUserToFrame()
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
      if (val && this.showMixedOverlay) {
        this.tryAutoDowngradeToHttp()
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
    if (this.isPotentialMixedContent && !this.frameReady) {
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
    isRecentlyAttemptedDowngrade: function () {
      try {
        if (typeof window === 'undefined' || !window.sessionStorage) return false
        var rawTs = window.sessionStorage.getItem('rw_http_downgrade_ts')
        if (!rawTs) return false
        var prev = Number(rawTs)
        if (isNaN(prev) || prev <= 0) return false
        var now = new Date().getTime()
        return now - prev >= 0 && now - prev < 15000
      } catch (_e) {
        return false
      }
    },
    markDowngradeAttempt: function () {
      try {
        if (typeof window !== 'undefined' && window.sessionStorage) {
          window.sessionStorage.setItem('rw_http_downgrade_ts', String(new Date().getTime()))
        }
      } catch (_e) {
        // ignore storage quota or privacy restrictions
      }
    },
    startMixedProbe: function () {
      var self = this
      this.clearMixedCheckTimer()
      this.frameReady = false
      this.mixedBlockedDetected = false
      this.downgradeLoopDetected = false
      if (!this.isPotentialMixedContent) return

      var ms = Number(this.mixedCheckTimeout)
      if (isNaN(ms) || ms < 500) {
        ms = 3500
      }
      this.mixedCheckTimer = setTimeout(function () {
        self.mixedCheckTimer = null
        if (self.frameReady || !self.isPotentialMixedContent) return
        self.mixedBlockedDetected = true
        if (self.isRecentlyAttemptedDowngrade()) {
          self.downgradeLoopDetected = true
          return
        }
        if (self.autoDowngradeToHttp) {
          self.tryAutoDowngradeToHttp()
        }
      }, ms)
    },
    handleWindowMessage: function (e) {
      if (!e || !e.data || typeof e.data !== 'object') return
      if (e.data.type !== 'regwiki:ready') return
      var frame = this.$refs.frameRef
      if (frame && frame.contentWindow && e.source && e.source !== frame.contentWindow) {
        return
      }
      this.frameReady = true
      this.mixedBlockedDetected = false
      this.downgradeLoopDetected = false
      this.clearMixedCheckTimer()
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
      var targetUrl = this.httpFallbackUrl
      if (!targetUrl) return
      if (this.isRecentlyAttemptedDowngrade()) {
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
      this.syncUserToFrame()
      this.pingFrame()
    },
    syncUserToFrame: function () {
      var frame = this.$refs.frameRef
      if (!frame || !frame.contentWindow || !frame.contentWindow.postMessage) return
      var u = this.resolveUserLabel()
      if (!u) return
      try {
        frame.contentWindow.postMessage(
          {
            type: 'regwiki:set-user',
            userLabel: u,
          },
          '*'
        )
      } catch (_e) {
        // ignore cross-origin postMessage restrictions
      }
    },
  },
}
</script>

<style>
.rw-iframe-host {
  position: relative;
  width: 100%;
  min-height: 460px;
  box-sizing: border-box;
  overflow: hidden;
  background: #f8fafc;
}
.rw-iframe-host .rw-iframe-el {
  display: block;
  width: 100%;
  height: 100%;
  border: 0;
  background: transparent;
}
.rw-iframe-host .rw-mixed-notice {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  box-sizing: border-box;
  background: #f8fafc;
}
.rw-iframe-host .rw-mixed-card {
  max-width: 560px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 24px 28px;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.05);
  color: #334155;
  line-height: 1.7;
  font-size: 13.5px;
}
.rw-iframe-host .rw-mixed-title {
  font-size: 16px;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 10px;
}
.rw-iframe-host .rw-mixed-desc {
  margin-bottom: 12px;
}
.rw-iframe-host .rw-mixed-warn {
  margin-bottom: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  font-size: 12.5px;
}
.rw-iframe-host .rw-mixed-actions {
  margin-bottom: 14px;
}
.rw-iframe-host .rw-mixed-btn {
  display: inline-block;
  padding: 9px 18px;
  border: 0;
  border-radius: 8px;
  background: #2563eb;
  color: #ffffff;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
}
.rw-iframe-host .rw-mixed-btn:hover {
  background: #1d4ed8;
}
.rw-iframe-host .rw-mixed-action-note {
  margin-top: 6px;
  font-size: 12px;
  color: #64748b;
}
.rw-iframe-host .rw-mixed-tip {
  font-size: 12.5px;
  color: #64748b;
  background: #f8fafc;
  border-radius: 8px;
  padding: 10px 12px;
}
</style>

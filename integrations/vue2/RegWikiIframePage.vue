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
  </div>
</template>

<script>
export default {
  name: 'RegWikiIframePage',
  props: {
    // RegWiki 主站访问根路径：HTTPS 业务系统建议由 Nginx 反向代理为 '/regwiki'；HTTP 内网可直接填 'http://服务器IP:18801'
    srcBase: {
      type: String,
      default: '/regwiki',
    },
    // 可选：当前业务系统登录人姓名/工号，自动透传至 RegWiki 使用监控与纠错看板
    userLabel: {
      type: String,
      default: '',
    },
    // 容器高度：默认 'auto' 自动精确贴合宿主滚动容器与当前可视区剩余高度（避免撑出宿主外层第二条滚动条）；也可手动传固定 CSS 高度
    height: {
      type: String,
      default: 'auto',
    },
    // 仅在 height='auto' 时生效：距容器底部的额外安全缓冲像素（默认 8px，容器自身 paddingBottom 会额外自动扣除）
    bottomOffset: {
      type: Number,
      default: 8,
    },
  },
  data: function () {
    return {
      computedHeight: 'calc(100vh - 110px)',
      resizeTimer: null,
      initTimers: [],
      resizeObserver: null,
    }
  },
  computed: {
    iframeSrc: function () {
      var base = String(this.srcBase || '')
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
  },
  mounted: function () {
    var self = this
    this.updateFrameHeight()
    this.$nextTick(function () {
      self.updateFrameHeight()
      self.setupResizeObserver()
    })
    // 覆盖宿主多标签栏、面包屑或异步通知条延迟撑开顶栏的场景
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
    }
  },
  activated: function () {
    this.updateFrameHeight()
  },
  beforeDestroy: function () {
    if (typeof window !== 'undefined' && window.removeEventListener) {
      window.removeEventListener('resize', this.scheduleHeightUpdate)
    }
    if (this.resizeTimer) {
      clearTimeout(this.resizeTimer)
      this.resizeTimer = null
    }
    for (var i = 0; i < this.initTimers.length; i++) {
      clearTimeout(this.initTimers[i])
    }
    this.initTimers = []
    if (this.resizeObserver && typeof this.resizeObserver.disconnect === 'function') {
      this.resizeObserver.disconnect()
      this.resizeObserver = null
    }
  },
  methods: {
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
    setupResizeObserver: function () {
      var self = this
      if (typeof window === 'undefined' || typeof window.ResizeObserver !== 'function') return
      var el = this.$el
      if (!el) return
      var target = this.findScrollContainer(el) || el.parentElement
      if (!target) return
      try {
        this.resizeObserver = new window.ResizeObserver(function () {
          self.scheduleHeightUpdate()
        })
        this.resizeObserver.observe(target)
      } catch (_e) {
        // ignore ResizeObserver errors on legacy environments
      }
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
      var top = rect && typeof rect.top === 'number' ? Math.max(0, Math.ceil(rect.top)) : 0
      var gap = Number(this.bottomOffset)
      if (isNaN(gap) || gap < 0) {
        gap = 8
      }

      // 1) 基于当前浏览器视口计算的可用高度
      var viewportAvail = Math.floor(window.innerHeight - top - gap)
      var finalAvail = viewportAvail

      // 2) 若外层存在独立滚动的业务系统内容容器，扣除容器内相对偏移与自身 paddingBottom 后取较小值，杜绝外层溢出（含底部 footer 场景）
      var scrollParent = this.findScrollContainer(el)
      if (scrollParent && typeof scrollParent.getBoundingClientRect === 'function') {
        var parentRect = scrollParent.getBoundingClientRect()
        var pStyle = window.getComputedStyle ? window.getComputedStyle(scrollParent) : null
        var padBottom = pStyle ? parseFloat(pStyle.paddingBottom) || 0 : 0
        var offsetInParent = Math.max(0, Math.ceil(rect.top - parentRect.top + (scrollParent.scrollTop || 0)))
        var parentAvail = Math.floor(scrollParent.clientHeight - offsetInParent - padBottom - gap)
        if (parentAvail > 0 && parentAvail < finalAvail) {
          finalAvail = parentAvail
        }
      }

      this.computedHeight = Math.max(360, finalAvail) + 'px'
    },
    onFrameLoad: function () {
      this.updateFrameHeight()
      this.syncUserToFrame()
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
  width: 100%;
  min-height: 360px;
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
</style>

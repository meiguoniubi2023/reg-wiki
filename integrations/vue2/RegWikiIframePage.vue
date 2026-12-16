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
  },
  data: function () {
    return {
      computedHeight: 'calc(100vh - 110px)',
      resizeTimer: null,
      initTimers: [],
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
</style>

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
    // 容器高度：默认 'auto' 自动精确贴合当前可视剩余高度（避免撑出宿主外层第二条滚动条）；也可手动传固定 CSS 高度如 'calc(100vh - 110px)'
    height: {
      type: String,
      default: 'auto',
    },
    // 仅在 height='auto' 时生效：距浏览器底部的安全缓冲像素，防止宿主容器 padding 触发外层滚动条
    bottomOffset: {
      type: Number,
      default: 16,
    },
  },
  data: function () {
    return {
      computedHeight: 'calc(100vh - 110px)',
      resizeTimer: null,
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
        gap = 16
      }
      var avail = Math.floor(window.innerHeight - top - gap)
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

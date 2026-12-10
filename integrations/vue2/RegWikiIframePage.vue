<template>
  <div class="rw-iframe-host">
    <iframe
      ref="frameRef"
      class="rw-iframe-el"
      :src="iframeSrc"
      :style="frameStyle"
      frameborder="0"
      allow="clipboard-write"
      title="企业法规智能搜索"
      @load="syncUserToFrame"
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
    // 容器高度，按业务系统头部导航高度微调
    height: {
      type: String,
      default: 'calc(100vh - 84px)',
    },
  },
  computed: {
    iframeSrc: function () {
      var base = String(this.srcBase || '')
      while (base.length > 0 && base.charAt(base.length - 1) === String.fromCharCode(47)) {
        base = base.slice(0, base.length - 1)
      }
      var query = '?embed=1'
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
      if (u) {
        query = query + '&user=' + encodeURIComponent(u.slice(0, 64))
      }
      return base + String.fromCharCode(47) + query
    },
    frameStyle: function () {
      return {
        height: this.height || 'calc(100vh - 84px)',
      }
    },
  },
  watch: {
    userLabel: function () {
      this.syncUserToFrame()
    },
  },
  methods: {
    syncUserToFrame: function () {
      var frame = this.$refs.frameRef
      if (!frame || !frame.contentWindow || !frame.contentWindow.postMessage) return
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
      u = u.slice(0, 64)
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
  height: 100%;
  min-height: 520px;
  box-sizing: border-box;
  background: #f8fafc;
}
.rw-iframe-host .rw-iframe-el {
  display: block;
  width: 100%;
  min-height: 520px;
  border: 0;
  background: transparent;
}
</style>

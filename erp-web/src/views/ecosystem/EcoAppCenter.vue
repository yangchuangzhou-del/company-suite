<template>
  <div class="eco-center-page">
    <a-card :bordered="false" class="eco-hero-card">
      <div class="eco-hero-head">
        <div>
          <span class="eco-badge">生态应用中心 · Enterprise App Hub</span>
          <h2 class="eco-title">连接企业核心 ERP 与多平台跨境扩展生态</h2>
          <p class="eco-desc">
            「生态应用中心」统一承载独立可插拔的业务应用与平台集成插件。各应用与景芯智 ERP 共享统一组织账号体系、物料档案、BOM 出厂价及多仓库存底座，支持独立工作台运行与局域网跨端协同。
          </p>
        </div>
        <a-button icon="reload" :loading="loading" @click="loadPlugins">刷新应用状态</a-button>
      </div>
    </a-card>

    <a-card :bordered="false" title="已接入生态应用" class="eco-section-card">
      <a-spin :spinning="loading">
        <a-row v-if="plugins.length > 0" :gutter="16">
          <a-col v-for="item in plugins" :key="item.id" :xs="24" :md="12" :lg="12" style="margin-bottom: 16px;">
            <div class="plugin-card">
              <div class="plugin-top">
                <div class="plugin-icon-box">🚀</div>
                <div class="plugin-head-info">
                  <div class="plugin-name-row">
                    <span class="plugin-name">{{ item.name || '速卖通全托管' }}</span>
                    <a-tag color="green">已激活</a-tag>
                    <a-tag v-if="item.version" color="blue">v{{ item.version }}</a-tag>
                  </div>
                  <div class="plugin-entry">工作台入口：<code>{{ item.entry || '/ae/' }}</code></div>
                </div>
              </div>

              <p class="plugin-desc">
                {{ item.description || '面向速卖通全托管（Managed）商家的跨境商业数据与真实利润核算系统，内置经营罗盘、商品货本台账、订单盈亏穿透、浏览器插件静默采集及与景芯智 ERP 的跨店 SKU 绑定/出厂价/库存协同能力。' }}
              </p>

              <div class="plugin-tags">
                <a-tag>经营数据罗盘</a-tag>
                <a-tag>商品货本台账</a-tag>
                <a-tag>订单真实盈亏</a-tag>
                <a-tag>浏览器插件采集</a-tag>
                <a-tag color="geekblue">ERP 跨店 N→1 协同</a-tag>
              </div>

              <div class="plugin-actions">
                <a-button type="primary" icon="export" @click="openPlugin(item)">进入应用工作台</a-button>
                <a-button icon="copy" @click="copyPluginUrl(item)">复制访问地址</a-button>
              </div>
            </div>
          </a-col>
        </a-row>

        <a-empty
          v-else-if="loadError"
          description="插件状态获取失败（可能是服务端正在重启或网络短暂波动），请重试"
          style="padding: 32px 0;"
        >
          <a-button type="primary" icon="reload" @click="loadPlugins">重新获取插件状态</a-button>
        </a-empty>

        <a-empty
          v-else
          description="当前为纯净版景芯智 ERP，暂未挂载外部生态应用插件"
          style="padding: 32px 0;"
        />
      </a-spin>
    </a-card>

    <a-card :bordered="false" title="生态底座与集成能力" class="eco-section-card">
      <a-row :gutter="16">
        <a-col :xs="24" :md="8" style="margin-bottom: 12px;">
          <div class="cap-item">
            <div class="cap-title">🔐 统一账号与店铺分权</div>
            <div class="cap-text">使用景芯智 ERP 管理员与员工账号体系单点通行，支持按员工分配可查看的跨境店铺与扩展插件权限。</div>
          </div>
        </a-col>
        <a-col :xs="24" :md="8" style="margin-bottom: 12px;">
          <div class="cap-item">
            <div class="cap-title">🔗 防腐层（ACL）数据协同</div>
            <div class="cap-text">ERP 唯一管理商品资料、BOM 理论成本与出厂价，通过跨系统映射表安全向渠道应用同步价格与出库扣减。</div>
          </div>
        </a-col>
        <a-col :xs="24" :md="8" style="margin-bottom: 12px;">
          <div class="cap-item">
            <div class="cap-title">🌐 局域网与桌面同构</div>
            <div class="cap-text">所有生态应用均支持桌面一体运行与局域网 IP + 端口直连访问，无需额外公网服务器。</div>
          </div>
        </a-col>
      </a-row>
    </a-card>
  </div>
</template>

<script>
export default {
  name: 'EcoAppCenter',
  data() {
    return {
      loading: false,
      loadError: false,
      plugins: []
    }
  },
  created() {
    this.loadPlugins()
  },
  activated() {
    if (this.loadError || this.plugins.length === 0) {
      this.loadPlugins()
    }
  },
  methods: {
    loadPlugins() {
      this.loading = true
      this.loadError = false
      window.fetch('/api/system/plugins', { cache: 'no-store' })
        .then(res => {
          if (!res.ok) {
            throw new Error(`HTTP ${res.status}`)
          }
          return res.json()
        })
        .then(data => {
          this.plugins = Array.isArray(data && data.plugins) ? data.plugins : []
        })
        .catch(() => {
          this.loadError = true
          this.plugins = []
        })
        .finally(() => {
          this.loading = false
        })
    },
    openPlugin(item) {
      const entry = (item && item.entry) || '/ae/'
      window.open(entry, '_blank', 'noopener,noreferrer')
    },
    copyPluginUrl(item) {
      const entry = (item && item.entry) || '/ae/'
      const fullUrl = entry.indexOf('http') === 0 ? entry : `${window.location.origin}${entry}`
      const okTip = () => this.$message.success(`已复制地址：${fullUrl}`)
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(fullUrl).then(okTip).catch(() => this.fallbackCopy(fullUrl))
      } else {
        this.fallbackCopy(fullUrl)
      }
    },
    fallbackCopy(text) {
      try {
        const ta = document.createElement('textarea')
        ta.value = text
        ta.setAttribute('readonly', '')
        ta.style.position = 'fixed'
        ta.style.top = '-9999px'
        document.body.appendChild(ta)
        ta.select()
        const ok = document.execCommand('copy')
        document.body.removeChild(ta)
        if (ok) this.$message.success(`已复制地址：${text}`)
        else this.$message.warning('复制失败，请手动复制')
      } catch (e) {
        this.$message.warning('复制失败，请手动复制')
      }
    }
  }
}
</script>

<style scoped>
.eco-center-page {
  margin: 12px;
}
.eco-hero-card,
.eco-section-card {
  border-radius: 6px;
  margin-bottom: 12px;
}
.eco-hero-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 12px;
}
.eco-badge {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 999px;
  background: #e6f7ff;
  color: #1890ff;
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 8px;
}
.eco-title {
  margin: 0 0 6px;
  font-size: 19px;
  font-weight: 600;
  color: #0f172a;
}
.eco-desc {
  margin: 0;
  font-size: 13px;
  color: #475569;
  max-width: 820px;
  line-height: 1.65;
}
.plugin-card {
  padding: 18px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fafcff;
  transition: border-color 0.2s, box-shadow 0.2s;
}
.plugin-card:hover {
  border-color: #91d5ff;
  box-shadow: 0 4px 12px rgba(24, 144, 255, 0.08);
}
.plugin-top {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 10px;
}
.plugin-icon-box {
  width: 44px;
  height: 44px;
  border-radius: 10px;
  background: linear-gradient(135deg, #1890ff, #36cfc9);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  flex-shrink: 0;
}
.plugin-head-info {
  flex: 1;
  min-width: 0;
}
.plugin-name-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.plugin-name {
  font-size: 16px;
  font-weight: 600;
  color: #0f172a;
}
.plugin-entry {
  font-size: 12px;
  color: #64748b;
  margin-top: 2px;
}
.plugin-desc {
  font-size: 13px;
  color: #475569;
  line-height: 1.6;
  margin-bottom: 10px;
}
.plugin-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 14px;
}
.plugin-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.cap-item {
  height: 100%;
  padding: 12px 14px;
  border-radius: 6px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}
.cap-title {
  font-size: 14px;
  font-weight: 600;
  color: #0f172a;
  margin-bottom: 4px;
}
.cap-text {
  font-size: 12px;
  color: #64748b;
  line-height: 1.6;
}
</style>

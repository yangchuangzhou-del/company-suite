<template>
  <div class="user-wrapper" :class="theme">
    <!-- update_begin author:zhaoxin date:20191129 for: 做头部菜单栏导航 -->
    <!-- update-begin author:sunjianlei date:20191@20 for: 解决全局样式冲突的问题 -->
    <span class="action" @click="showClick">
      <a-icon type="search"></a-icon>
    </span>
    <!-- update-begin author:sunjianlei date:20200219 for: 菜单搜索改为动态组件，在手机端呈现出弹出框 -->
    <component :is="searchMenuComp" v-show="searchMenuVisible || isMobile()" class="borders" :visible="searchMenuVisible" title="搜索菜单" :footer="null" @cancel="searchMenuVisible=false">
      <a-select
        class="search-input"
        showSearch
        :showArrow="false"
        placeholder="搜索菜单"
        optionFilterProp="children"
        :filterOption="filterOption"
        :open="isMobile()?true:null"
        :getPopupContainer="(node) => node.parentNode"
        :style="isMobile()?{width: '100%',marginBottom:'50px'}:{}"
        @change="searchMethods"
        @blur="hiddenClick"
      >
        <a-select-option v-for="(site,index) in searchMenuOptions" :key="index" :value="site.id">{{site.text}}</a-select-option>
      </a-select>
    </component>
    <!-- update-end author:sunjianlei date:20200219 for: 菜单搜索改为动态组件，在手机端呈现出弹出框 -->
    <!-- update-end author:sunjianlei date:20191220 for: 解决全局样式冲突的问题 -->
    <!-- update_end  author:zhaoxin date:20191129 for: 做头部菜单栏导航 -->
    <span class="action">
      <a-tooltip>
        <template slot="title">查看软件授权状态或激活卡密</template>
        <a href="javascript:;" class="ae-nav-btn" :class="{ 'lic-warn-btn': !licenseInfo.valid }" @click="openLicenseModal">
          <a-icon :type="licenseInfo.valid ? 'key' : 'lock'" style="font-size: 13px; margin-right: 4px;" />
          <span>{{ licenseBtnText }}</span>
        </a>
      </a-tooltip>
    </span>
    <header-notice class="action"/>
    <a-dropdown>
      <span v-if="isDesktop()" class="action ant-dropdown-link user-dropdown-menu">
        <a-icon type="down-circle"/>
        <span style="margin-left:4px">欢迎您，{{ nickname() }}</span>
      </span>
      <a-menu slot="overlay" class="user-dropdown-menu-wrapper">
        <a-menu-item key="3"  @click="systemSetting">
           <a-icon type="tool"/>
           <span>界面设置</span>
        </a-menu-item>
        <a-menu-item key="4" @click="updatePassword">
          <a-icon type="setting"/>
          <span>密码修改</span>
        </a-menu-item>
      </a-menu>
    </a-dropdown>
    <span class="action">
      <a class="logout_title" href="javascript:;" @click="handleLogout">
        <a-icon type="logout"/>
        <span>&nbsp;退出登录</span>
      </a>
    </span>
    <user-password ref="userPassword"></user-password>
    <depart-select ref="departSelect" :closable="true" title="部门切换"></depart-select>
    <setting-drawer ref="settingDrawer" :closable="true" title="系统设置"></setting-drawer>
    <erp-license-modal
      :visible.sync="licenseModalVisible"
      :license="licenseInfo"
      :loading="licenseLoading"
      @activated="onLicenseActivated"
    />
  </div>
</template>

<script>
  import HeaderNotice from './HeaderNotice'
  import UserPassword from './UserPassword'
  import SettingDrawer from "@/components/setting/SettingDrawer";
  import DepartSelect from './DepartSelect'
  import ErpLicenseModal from './ErpLicenseModal'
  import { mapActions, mapGetters,mapState } from 'vuex'
  import { mixinDevice } from '@/utils/mixin.js'
  import { getFileAccessHttpUrl,getAction } from "@/api/manage"
  import { getPlatformConfigByKey } from '@/api/api'

  export default {
    name: "UserMenu",
    mixins: [mixinDevice],
    data(){
      return{
        // update-begin author:sunjianlei date:20200219 for: 头部菜单搜索规范命名 --------------
        searchMenuOptions:[],
        searchMenuComp: 'span',
        searchMenuVisible: false,
        licenseModalVisible: false,
        licenseLoading: false,
        licenseInfo: { valid: true, status_code: 'LOADING', plan_name: '读取中' }
        // update-begin author:sunjianlei date:20200219 for: 头部菜单搜索规范命名 --------------
      }
    },
    components: {
      HeaderNotice,
      UserPassword,
      DepartSelect,
      SettingDrawer,
      ErpLicenseModal
    },
    props: {
      theme: {
        type: String,
        required: false,
        default: 'dark'
      }
    },
    /* update_begin author:zhaoxin date:20191129 for: 做头部菜单栏导航*/
    created() {
      let lists = []
      this.searchMenus(lists,this.permissionMenuList)
      this.searchMenuOptions=[...lists]
      this.loadLicenseStatus()
      this.$root.$on('open-erp-license-modal', this.openLicenseModal)
    },
    beforeDestroy() {
      this.$root.$off('open-erp-license-modal', this.openLicenseModal)
    },
    computed: {
      ...mapState({
        // 后台菜单
        permissionMenuList: state => state.user.permissionList

      }),
      licenseBtnText() {
        const lic = this.licenseInfo || {}
        if (lic.status_code === 'LOADING') return '授权检测'
        if (!lic.valid) return '未激活/已过期'
        if (lic.is_trial) return `试用剩${lic.days_remaining || 0}天`
        if ((lic.days_remaining || 0) >= 9999) return `${lic.plan_name || '永久版'}`
        return `${lic.plan_name || '已激活'}(${lic.days_remaining || 0}天)`
      }
    },
    /* update_end author:zhaoxin date:20191129 for: 做头部菜单栏导航*/
    watch: {
      // update-begin author:sunjianlei date:20200219 for: 菜单搜索改为动态组件，在手机端呈现出弹出框
      device: {
        immediate: true,
        handler() {
          this.searchMenuVisible = false
          this.searchMenuComp = this.isMobile() ? 'a-modal' : 'span'
        },
      },
      // update-end author:sunjianlei date:20200219 for: 菜单搜索改为动态组件，在手机端呈现出弹出框
    },
    methods: {
      /* update_begin author:zhaoxin date:20191129 for: 做头部菜单栏导航*/
      showClick() {
        this.searchMenuVisible = true
      },
      hiddenClick(){
        this.shows = false
      },
      /* update_end author:zhaoxin date:20191129 for: 做头部菜单栏导航*/
      ...mapActions(["Logout"]),
      ...mapGetters(["nickname","loginName","userInfo"]),
      // getAvatar(){
      //   return getFileAccessHttpUrl(this.avatar())
      // },
      handleLogout() {
        const that = this

        this.$confirm({
          title: '提示',
          content: '真的要退出登录吗 ?',
          onOk() {
            return that.Logout({}).then(() => {
                localStorage.removeItem('cs_access_token')
                localStorage.removeItem('cs_user_info')
                window.location.href="/";
              //window.location.reload()
            }).catch(err => {
              that.$message.error({
                title: '错误',
                description: err.message
              })
            })
          },
          onCancel() {
          },
        });
      },
      updatePassword(){
        let userId = this.userInfo().id
        this.$refs.userPassword.show(userId)
      },
      systemSetting(){
        this.$refs.settingDrawer.showDrawer()
      },
      readErpAccessToken() {
        try {
          if (this.$ls && typeof this.$ls.get === 'function') {
            const t = this.$ls.get('Access-Token')
            if (t) return t
          }
          const raw = localStorage.getItem('pro__Access-Token')
          if (raw) {
            const parsed = JSON.parse(raw)
            return (parsed && parsed.value) || parsed || ''
          }
        } catch (e) {}
        return localStorage.getItem('cs_access_token') || ''
      },
      openLicenseModal() {
        this.licenseModalVisible = true
        this.loadLicenseStatus(true)
      },
      loadLicenseStatus(skipAutoOpen = false) {
        this.licenseLoading = true
        window.fetch('/api/license/status')
          .then(res => (res.ok ? res.json() : null))
          .then(data => {
            if (data) {
              this.licenseInfo = data
              if (!skipAutoOpen && data.valid === false) {
                this.licenseModalVisible = true
              }
            }
          })
          .catch(() => {})
          .finally(() => {
            this.licenseLoading = false
          })
      },
      onLicenseActivated(data) {
        if (data) {
          this.licenseInfo = data
        }
        this.$root.$emit('erp-license-updated', data)
        window.location.reload()
      },
      /* update_begin author:zhaoxin date:20191129 for: 做头部菜单栏导航*/
      searchMenus(arr,menus){
        for(let i of menus){
          if("/layouts/RouteView"!==i.component && "/layouts/TabLayout"!==i.component){
            arr.push(i)
          }
          if(i.children&& i.children.length>0){
            this.searchMenus(arr,i.children)
          }
        }
      },
      filterOption(input, option) {
        if(option && option.componentOptions && option.componentOptions.children && option.componentOptions.children[0]) {
          return option.componentOptions.children[0].text.toLowerCase().indexOf(input.toLowerCase()) >= 0
        }
      },
      // update_begin author:sunjianlei date:20191230 for: 解决外部链接打开失败的问题
      searchMethods(value) {
        let route = this.searchMenuOptions.filter(item => item.id === value)[0]
        this.$emit("searchGlobalHeader",route.url, route.id, route.text, route.component)
        this.searchMenuVisible = false
      },
      // update_end author:sunjianlei date:20191230 for: 解决外部链接打开失败的问题
      /*update_end author:zhaoxin date:20191129 for: 做头部菜单栏导航*/
    }
  }
</script>

<style lang="less" scoped>
  /* update_begin author:zhaoxin date:20191129 for: 让搜索框颜色能随主题颜色变换*/
  /* update-begin author:sunjianlei date:20191220 for: 解决全局样式冲突问题 */
  .user-wrapper .search-input {
    width: 180px;
    color: inherit;

    /deep/ .ant-select-selection {
      background-color: inherit;
      border: 0;
      border-bottom: 1px solid white;
      &__placeholder, &__field__placeholder {
        color: inherit;
      }
    }
  }
  /* update-end author:sunjianlei date:20191220 for: 解决全局样式冲突问题 */
  /* update_end author:zhaoxin date:20191129 for: 让搜索框颜色能随主题颜色变换*/
</style>

<style scoped>
  .ad_title {
    color: yellow;
    text-decoration: none;
  }
  .logout_title {
    color: inherit;
    text-decoration: none;
  }
  .ae-nav-btn {
    display: inline-flex;
    align-items: center;
    padding: 0 10px;
    height: 28px;
    line-height: 28px;
    border-radius: 4px;
    background: rgba(255, 255, 255, 0.18);
    color: #fff;
    font-weight: 600;
    font-size: 13px;
    text-decoration: none;
    transition: background 0.2s;
  }
  .ae-nav-btn:hover {
    background: rgba(255, 255, 255, 0.3);
    color: #fff;
  }
  .access-link-btn {
    background: rgba(255, 255, 255, 0.14);
    font-weight: 500;
  }
  .lic-warn-btn {
    background: rgba(239, 68, 68, 0.85);
    color: #fff;
  }
  .access-proxy-alert {
    margin-bottom: 12px;
    padding: 8px 12px;
    background: #fef2f2;
    border: 1px solid #fecaca;
    border-radius: 6px;
    color: #dc2626;
    font-size: 12px;
    line-height: 1.6;
    font-weight: 500;
  }
  .access-proxy-strong {
    font-weight: 700;
    color: #b91c1c;
  }
  .access-section-title {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-bottom: 8px;
  }
  .access-section-tip {
    font-size: 12px;
    color: #64748b;
  }
  .access-proxy-warn {
    color: #dc2626;
    font-weight: 500;
  }
  .access-row {
    display: flex;
    align-items: center;
    gap: 10px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 6px 10px;
    margin-bottom: 6px;
  }
  .access-label {
    font-size: 12px;
    font-weight: 600;
    color: #334155;
    min-width: 72px;
  }
  .access-url {
    flex: 1;
    font-family: monospace;
    font-size: 12px;
    color: #1d4ed8;
    word-break: break-all;
  }
  .access-empty {
    font-size: 12px;
    color: #94a3b8;
    padding: 6px 0;
  }
</style>
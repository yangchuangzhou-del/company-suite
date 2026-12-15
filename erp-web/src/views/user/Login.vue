<!-- b y 7 5 2 7  1 8 9 2 0 -->
<template>
  <div class="main" :style="mainStyle">
    <a-form :form="form" class="user-layout-login" ref="formLogin" id="formLogin">
      <a-form-item>
        <a-input
          size="large"
          v-decorator="['loginName',{initialValue:'', rules: validatorRules.loginName.rules}]"
          type="text"
          placeholder="请输入用户名">
          <a-icon slot="prefix" type="user" :style="{ color: 'rgba(0,0,0,.25)' }"/>
        </a-input>
      </a-form-item>

      <a-form-item>
        <a-input-password
          v-decorator="['password',{initialValue:'', rules: validatorRules.password.rules}]"
          size="large"
          type="password"
          autocomplete="false"
          placeholder="请输入密码">
          <a-icon slot="prefix" type="lock" :style="{ color: 'rgba(0,0,0,.25)' }"/>
        </a-input-password>
      </a-form-item>

      <a-form-item>
        <a-checkbox :checked="checked" @change="handleChange">记住密码</a-checkbox>
        <router-link v-if="registerFlag==='1'" :to="{ name: 'register'}" class="forge-password" style="float: right;margin-right: 10px;" >
          注册租户
        </router-link>
      </a-form-item>

      <a-form-item :style="btnStyle">
        <a-button
          size="large"
          type="primary"
          htmlType="submit"
          class="login-button"
          :loading="loginBtn"
          @click.stop.prevent="handleSubmit"
          :disabled="loginBtn">登 录
        </a-button>
      </a-form-item>

      <div class="login-license-bar" :class="{ 'is-expired': licenseInfo.valid === false }">
        <span class="lic-status-txt">
          <template v-if="licenseInfo.status_code === 'LOADING'">正在校验授权状态...</template>
          <template v-else-if="licenseInfo.valid === false">🔒 {{ licenseInfo.status_text || '未激活或已过期' }}</template>
          <template v-else-if="licenseInfo.is_trial">⏳ {{ licenseInfo.plan_name }}（剩余 {{ licenseInfo.days_remaining || 0 }} 天）</template>
          <template v-else>✅ {{ licenseInfo.plan_name }}（{{ (licenseInfo.days_remaining || 0) >= 9999 ? '永久有效' : `剩余 ${licenseInfo.days_remaining} 天` }}）</template>
        </span>
        <a href="javascript:;" @click="openLicenseModal">🔑 激活卡密</a>
      </div>

      <erp-license-modal
        :visible.sync="licenseModalVisible"
        :license="licenseInfo"
        :loading="licenseLoading"
        @activated="onLicenseActivated"
      />

      <div class="login-copyright" v-if="device === 'mobile'">
        <a-row>
          <a-col>
            © 2026 景芯智ERP
          </a-col>
        </a-row>
      </div>
    </a-form>
  </div>
</template>
<!-- BY cao_yu_li -->
<script>
  import md5 from 'md5'
  import TwoStepCaptcha from '@/components/tools/TwoStepCaptcha'
  import ErpLicenseModal from '@/components/tools/ErpLicenseModal'
  import { mapActions } from 'vuex'
  import { timeFix } from '@/utils/util'
  import Vue from 'vue'
  import { getPlatformConfigByKey} from '@/api/api'
  import { ACCESS_TOKEN, ENCRYPTED_STRING } from '@/store/mutation-types'
  import { getAction } from '@/api/manage'
  import { getEncryptedString } from '@/utils/encryption/aesEncrypt'
  import { mixinDevice } from '@/utils/mixin.js'

  export default {
    components: {
      TwoStepCaptcha,
      ErpLicenseModal
    },
    mixins: [mixinDevice],
    data () {
      return {
        customActiveKey: "tab1",
        systemTitle: window.SYS_TITLE,
        systemUrl: window.SYS_URL,
        loginBtn: false,
        // login type: 0 email, 1 username, 2 telephone
        loginType: 0,
        requiredTwoStepCaptcha: false,
        stepCaptchaVisible: false,
        form: this.$form.createForm(this),
        encryptedString:{
          key:"",
          iv:"",
        },
        state: {
          time: 60,
          smsSendBtn: false,
        },
        validatorRules:{
          loginName:{rules: [{ required: true, message: '请输入用户名!'},{validator: this.handleLoginName}]},
          password:{rules: [{ required: true, message: '请输入密码!',validator: 'click'}]}
        },
        verifiedCode:"",
        inputCodeContent:"", //20200510 cfm: 为方便测试，不输入验证码可 ""-->"xxxx"
        inputCodeNull:true,
        departList:[],
        departVisible:false,
        departSelected:"",
        currentUsername:"",
        validate_status:"",
        currdatetime:'',
        uuid:'',
        randCodeImage:'',
        registerFlag:'',
        checkcodeFlag:'',
        mainStyle: '',
        btnStyle: 'margin-top:16px',
        requestCodeSuccess:false,
        checked: false,
        licenseModalVisible: false,
        licenseLoading: false,
        licenseInfo: { valid: true, status_code: 'LOADING', plan_name: '读取中' }
      }
    },
    created () {
      this.loadInfo()
      this.loadLicenseStatus()
      this.checkScreen()
      this.currdatetime = new Date().getTime();
      Vue.ls.remove(ACCESS_TOKEN)
      this.getRouterData()
      this.getRegisterFlag()
      this.checkcodeFlag = '0'
      this.mainStyle = 'padding-top:20px'
      this.btnStyle = 'margin-top:26px'
    },
    methods: {
      ...mapActions([ "Login", "Logout" ]),
      // handler
      loadInfo() {
        //仅记忆登录名，禁止明文密码写入 localStorage
        this.$nextTick(() => {
          Vue.ls.remove('cache_password')
          if(Vue.ls.get('cache_loginName')) {
            this.form.setFieldsValue({'loginName': Vue.ls.get('cache_loginName')})
            this.checked = true
          }
        })
        //从注册页面跳转过来，给登录名进行赋值
        if(this.$route.params.loginName) {
          this.$nextTick(() => {
            //先清空缓存
            Vue.ls.remove('cache_loginName')
            Vue.ls.remove('cache_password')
            this.form.setFieldsValue({'loginName':this.$route.params.loginName})
            this.form.setFieldsValue({'password': ''})
            this.checked = false
          })
        }
      },
      handleLoginName (rule, value, callback) {
        const regex = /^([a-zA-Z0-9_-])+@([a-zA-Z0-9_-])+((\.[a-zA-Z0-9_-]{2,3}){1,2})$/;
        if (regex.test(value)) {
          this.loginType = 0
        } else {
          this.loginType = 1
        }
        callback()
      },
      //切换勾选
      handleChange(e) {
        this.checked = e.target.checked
      },
      handleChangeCheckCode(){
        getAction('/user/randomImage').then(res=>{
          if(res.code == 200){
            this.uuid = res.data.uuid
            this.randCodeImage = res.data.base64
            this.requestCodeSuccess=true
          }else{
            this.$message.error(res.data)
            this.requestCodeSuccess=false
          }
        }).catch(()=>{
          this.requestCodeSuccess=false
        })
      },
      handleSubmit () {
        let that = this
        let loginParams = {};
        that.loginBtn = true;
        // 使用账户密码登陆
        if (that.customActiveKey === 'tab1') {
          that.form.validateFields([ 'loginName', 'password' ], { force: true }, (err, values) => {
            if (!err) {
              loginParams.loginName = values.loginName
              loginParams.password = md5(values.password)
              loginParams.code = ''
              loginParams.uuid = ''
              if(that.checked) {
                Vue.ls.set('cache_loginName', values.loginName)
                Vue.ls.remove('cache_password')
              } else {
                Vue.ls.remove('cache_loginName')
                Vue.ls.remove('cache_password')
              }
              that.Login(loginParams).then((res) => {
                this.departConfirm(res, loginParams.loginName)
              }).catch((err) => {
                that.requestFailed(err);
              })
            }else {
              that.loginBtn = false;
            }
          })
        }
      },
      loginSuccess (res) {
        let that = this
        this.$router.push({ path: "/dashboard/analysis" })
        this.$notification.success({
          message: '欢迎',
          description: `${timeFix()}，欢迎回来`,
        })
        if(res.data.pwdSimple) {
          setTimeout(function () {
            that.$notification.warning({
              message: '友情提醒',
              description: '密码过于简单，请尽快修改',
            })
          },3000)
        }
        if(res.data && res.data.user) {
          if(res.data.user.loginName === 'admin'){
            let desc = 'admin只是平台运维用户，真正的企业管理员主账号为 jsh，admin不能编辑任何业务数据，只能配置平台菜单和系统维护'
            this.$message.info(desc,30)
          } else {
            getPlatformConfigByKey({ "platformKey": "bill_excel_url" }).then((res) => {
              if (res && res.code === 200) {
                if(res.data.platformValue) {
                  Vue.ls.set('isShowExcel', true);
                } else {
                  Vue.ls.set('isShowExcel', false);
                }
              }
            })
            getAction("/user/infoWithTenant",{}).then(res=>{
              if(res && res.code === 200) {
                let currentTime = new Date(); //新建一个日期对象，默认现在的时间
                let expireTime = new Date(res.data.expireTime); //设置过去的一个时间点，"yyyy-MM-dd HH:mm:ss"格式化日期
                let type = res.data.type  //租户类型，0免费租户，1付费租户
                let difftime = expireTime - currentTime; //计算时间差
                let tipInfo = '您好，服务即将到期，请及时续费！'
                //0免费租户-如果距离到期还剩5天就进行提示续费
                if(type === '0' && difftime<86400000*5) {
                  this.$message.warning(tipInfo,8)
                }
                //1付费租户-如果距离到期还剩15天就进行提示续费
                if(type === '1' && difftime<86400000*15) {
                  this.$message.warning(tipInfo,8)
                }
              }
            })
          }
        }
        this.initMPropertyShort();
      },
      cmsFailed(err){
        this.$notification[ 'error' ]({
          message: "登录失败",
          description:err,
          duration: 4,
        });
      },
      requestFailed (err) {
        const respData = (err && err.response && err.response.data) || {}
        const msg = respData.message || respData.detail || (err && err.message) || ((err && err.data && err.data.message) || '请求出现错误，请稍后再试')
        this.$notification[ 'error' ]({
          message: '登录失败',
          description: msg,
          duration: 4,
        });
        this.loginBtn = false;
        if (respData.license_error) {
          this.loadLicenseStatus()
          this.licenseModalVisible = true
        }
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
      openLicenseModal() {
        this.licenseModalVisible = true
        this.loadLicenseStatus(true)
      },
      onLicenseActivated(data) {
        if (data) {
          this.licenseInfo = data
        }
      },
      generateCode(value){
        this.verifiedCode = value.toLowerCase()
      },
      departConfirm(res, loginName){
        if(res.code === 200){
          let err = {};
          if(res.data.msgTip === 'user can login'){
            this.loginSuccess(res)
          } else if(res.data.msgTip === 'user is not exist' || res.data.msgTip === 'user password error'){
            err.message = '账号或密码不正确';
            this.requestFailed(err)
            this.Logout();
          } else if(res.data.msgTip === 'user is black'){
            err.message = '用户被禁用';
            this.requestFailed(err)
            this.Logout();
          } else if(res.data.msgTip === 'tenant is black'){
            if(loginName === 'jsh') {
              err.message = '企业管理员账号 jsh 已被停用，请联系系统运维！';
            } else {
              err.message = '用户所属的企业租户被禁用';
            }
            this.requestFailed(err)
            this.Logout();
          } else if(res.data.msgTip === 'tenant is expire'){
            err.message = '试用或授权已到期，请激活正版卡密后登录';
            this.requestFailed(err)
            this.Logout();
            this.openLicenseModal();
          } else if(res.data.msgTip === 'access service error'){
            err.message = '查询服务异常';
            this.requestFailed(err)
            this.Logout();
          }
        } else{
          this.requestFailed(res)
          this.Logout();
        }
      },
      getRouterData(){
        this.$nextTick(() => {
          if (this.$route.params.username) {
            this.form.setFieldsValue({
              'username': this.$route.params.username
            });
          }
        })
      },
      getRegisterFlag(){
        getAction('/platformConfig/getPlatform/registerFlag').then((res) => {
          this.registerFlag = res + ''
        })
      },
      getCheckcodeFlag(){
        getAction('/platformConfig/getPlatform/checkcodeFlag').then((res) => {
          this.checkcodeFlag = res + ''
          if(this.checkcodeFlag === '1') {
            this.mainStyle = ''
            this.btnStyle = 'margin-top:16px'
          } else {
            this.mainStyle = 'padding-top:20px'
            this.btnStyle = 'margin-top:26px'
          }
        })
      },
      //获取密码加密规则
      getEncrypte(){
        var encryptedString = Vue.ls.get(ENCRYPTED_STRING);
        if(encryptedString == null){
          getEncryptedString().then((data) => {
            this.encryptedString = data
          });
        }else{
          this.encryptedString = encryptedString;
        }
      },
      //加载商品属性
      initMPropertyShort(){
        getAction('/materialProperty/getAllList').then((res) => {
          if(res && res.code === 200){
            if(res.data) {
              let thisRows = res.data; //属性列表
              Vue.ls.set('materialPropertyList', thisRows, 7 * 24 * 60 * 60 * 1000);
            }
          }
        })
      },
      checkScreen() {
        let percentage = '100%'
        let basicWidth = 1920
        const currentWidth = window.screen.width
        const currentHeight = window.screen.height
        //浏览器的当前比例
        const currentRatio = window.devicePixelRatio.toFixed(2)
        //浏览器需要调整的比例
        let needRatio = 1
        let ratio = currentWidth/basicWidth
        if(ratio>0.5 && ratio<0.67) {
          percentage = '50%'
          needRatio = 0.5
        } if(ratio>=0.67 && ratio<0.75) {
          percentage = '67%'
          needRatio = 0.67
        } else if(ratio>=0.75 && ratio<0.8) {
          percentage = '75%'
          needRatio = 0.75
        } else if(ratio>=0.8 && ratio<0.9) {
          percentage = '80%'
          needRatio = 0.8
        } else if(ratio>=1.1 && ratio<1.25) {
          percentage = '110%'
          needRatio = 1.1
        } else if(ratio>=1.25 && ratio<1.5) {
          percentage = '125%'
          needRatio = 1.25
        } else if(ratio>=1.5 && ratio<1.75) {
          percentage = '150%'
          needRatio = 1.5
        }
        //console.log(currentRatio)
        //console.log(needRatio)
        if(currentRatio-0 !== needRatio) {
          this.openNotificationWithIcon('warning', currentWidth, currentHeight, percentage)
        }
      },
      openNotificationWithIcon(type, currentWidth, currentHeight, percentage) {
        this.$notification[type]({
          message: '浏览器的缩放比例调整提示',
          description: '检测到您显示器的分辨率为：' + currentWidth + '*' + currentHeight + ' ，为了获得更好的操作体验，建议您将浏览器的缩放比例调整至' + percentage,
          duration: 10
        });
      },
    }
  }
</script>

<style lang="less" scoped>
  .user-layout-login {
    label {
      font-size: 14px;
    }

    .ant-form-item {
      margin-bottom: 16px;
    }

    .getCaptcha {
      display: block;
      width: 100%;
      height: 40px;
    }

    .forge-password {
      font-size: 14px;
      font-weight: bolder;
    }

    button.login-button {
      padding: 0 15px;
      font-size: 16px;
      height: 40px;
      width: 100%;
    }

    .user-login-other {
      text-align: left;
      margin-top: 24px;
      line-height: 22px;

      .item-icon {
        font-size: 24px;
        color: rgba(0,0,0,.2);
        margin-left: 16px;
        vertical-align: middle;
        cursor: pointer;
        transition: color .3s;

        &:hover {
          color: #1890ff;
        }
      }

      .register {
        float: right;
      }
    }

    .weixin {
      padding-left:10px;
      color: red;
      cursor:pointer
    }
  }

</style>
<style>
  .valid-error .ant-select-selection__placeholder{
    color: #f5222d;
  }
  .login-copyright {
    text-align: center;
    margin-top: 20px
  }
  .login-copyright, .login-copyright a {
    color: #666
  }
  .login-license-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-top: 8px;
    padding: 8px 12px;
    border-radius: 6px;
    background: #f0f9ff;
    border: 1px solid #bae6fd;
    font-size: 12px;
    color: #0369a1;
  }
  .login-license-bar.is-expired {
    background: #fef2f2;
    border-color: #fecaca;
    color: #dc2626;
  }
  .login-license-bar a {
    font-weight: 600;
    flex-shrink: 0;
    margin-left: 8px;
  }
</style>
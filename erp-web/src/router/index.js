import Vue from 'vue'
import Router from 'vue-router'
import { constantRouterMap } from '@/config/router.config'

function isChunkLoadError(err) {
  if (!err) return false
  const msg = String(err.message || err)
  return err.name === 'ChunkLoadError' || /Loading (css )?chunk [\w-]+ failed/i.test(msg)
}

function reloadOnStaleChunk(routerInstance, targetLocation) {
  try {
    const now = Date.now()
    const last = Number(window.sessionStorage.getItem('cs_chunk_reload_ts') || 0)
    if (now - last < 10000) return
    window.sessionStorage.setItem('cs_chunk_reload_ts', String(now))
    if (routerInstance && targetLocation) {
      const resolved = routerInstance.resolve(targetLocation)
      if (resolved && resolved.href) {
        const hashIdx = resolved.href.indexOf('#')
        if (hashIdx >= 0) {
          window.location.hash = resolved.href.slice(hashIdx)
        }
      }
    }
  } catch (e) {}
  window.location.reload()
}

let routerInstanceRef = null

//update-begin-author:taoyan date:20191011 for:TASK #3214 【优化】访问online功能测试 浏览器控制台抛出异常
try {
  const originalPush = Router.prototype.push
  Router.prototype.push = function push(location) {
    return originalPush.call(this, location).catch(err => {
      if (isChunkLoadError(err)) {
        reloadOnStaleChunk(routerInstanceRef, location)
      }
      return err
    })
  }
} catch (e) {
}
//update-end-author:taoyan date:20191011 for:TASK #3214 【优化】访问online功能测试 浏览器控制台抛出异常

Vue.use(Router)

const router = new Router({
  mode: 'hash',
  base: process.env.BASE_URL,
  scrollBehavior: () => ({ y: 0 }),
  routes: constantRouterMap
})
routerInstanceRef = router

router.onError((err) => {
  if (isChunkLoadError(err)) {
    reloadOnStaleChunk(router)
  }
})

export default router
import Vue from 'vue'
import AuditDecisionModal from '@/components/jeecgbiz/modal/AuditDecisionModal'

let instance = null

export function openAuditDecision(options = {}) {
  if (!instance) {
    const Constructor = Vue.extend(AuditDecisionModal)
    instance = new Constructor()
    instance.$mount(document.createElement('div'))
    document.body.appendChild(instance.$el)
  }
  instance.open(options)
  return instance
}

export default openAuditDecision

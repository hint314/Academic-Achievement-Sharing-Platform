import type { ObjectDirective } from 'vue'

type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement
type Validator = (value:string) => string

// 保留原有提示关联，浏览器阻止不合法提交时同步提供持久、可朗读的说明。
export const vFieldError: ObjectDirective<Control, Validator | undefined> = {
  mounted(el, binding) {
    const hint = el.getAttribute('aria-describedby')
    const message = document.createElement('span')
    message.id = el.id + '-validation'
    message.className = 'field-validation'
    message.setAttribute('aria-live','polite')
    const anchor = el.closest('label') || el
    anchor.after(message)
    const validate = () => el.setCustomValidity(binding.value?.(el.value) || '')
    const show = () => {
      message.textContent = el.validationMessage
      el.setAttribute('aria-invalid','true')
      el.setAttribute('aria-describedby',[hint,message.id].filter(Boolean).join(' '))
    }
    el.addEventListener('invalid',show)
    el.addEventListener('input',() => {
      validate()
      if (!el.validity.valid && message.textContent) return show()
      message.textContent = ''
      el.removeAttribute('aria-invalid')
      if (hint) el.setAttribute('aria-describedby',hint)
      else el.removeAttribute('aria-describedby')
    })
    validate()
  },
  beforeUnmount(el) {
    document.getElementById(el.id + '-validation')?.remove()
  },
}

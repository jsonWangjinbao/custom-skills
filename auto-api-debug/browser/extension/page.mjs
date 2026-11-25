// Runs in Chrome's isolated world. Keep the function self-contained.
export function pageStep(origin, operation, spec) {
  if (location.origin !== origin) throw new Error('页面已离开绑定来源');
  if (operation === 'build') {
    if (spec.kind === 'script')
      return [...document.scripts].some((script) => script.src === spec.expected);
    return document.querySelector('meta[name="app-build"]')?.content === spec.expected;
  }
  const nodes = [...document.querySelectorAll(spec.selector)].filter(
    (el) => el.checkVisibility() && el.getClientRects().length,
  );
  if (operation === 'assert') return nodes.length === 1 && nodes[0].innerText?.trim() === spec.text;
  if (nodes.length !== 1) throw new Error('操作元素缺失或匹配多个可见元素');
  const el = nodes[0];
  if (el.matches(':disabled,[aria-disabled="true"]')) throw new Error('操作元素已禁用');
  if (operation === 'click') {
    if (!el.matches('button,[role="button"],a[href],input[type="button"],input[type="submit"]'))
      throw new Error('需要可点击的业务控件');
    el.click();
  } else if (operation === 'fill') {
    if (
      !(el instanceof HTMLInputElement) ||
      !['text', 'search', 'number'].includes(el.type) ||
      el.readOnly ||
      /password|username|one-time-code|^cc-/i.test(el.autocomplete)
    )
      throw new Error('只能填写普通业务查询框');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, spec.value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  } else throw new Error('不支持的页面动作');
  return true;
}

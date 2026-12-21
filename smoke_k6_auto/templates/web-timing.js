async page => {
  // Replace both locators and the response predicate for the actual query.
  const button = page.getByRole('button', { name: '查询', exact: true });
  const result = page.getByText('TEST-001', { exact: true });
  if (await result.isVisible()) throw Error('需要使用能区分新旧结果的测试数据');
  await button.click({ trial: true, timeout: 5000 });
  const now = () => page.evaluate(() => performance.now());
  const start = await now();
  const [response] = await Promise.all([
    page.waitForResponse(r => new URL(r.url()).pathname === '/orders/query' &&
      r.request().method() === 'GET', { timeout: 10000 }),
    button.click({ timeout: 5000 }),
  ]);
  if (!response.ok()) throw Error('HTTP ' + response.status());
  await result.waitFor({ state: 'visible', timeout: 10000 });
  const visible = await now();
  const t = response.request().timing();
  return { actionToVisibleMs: visible - start,
    requestMs: t.responseEnd >= 0 ? t.responseEnd : null, status: response.status() };
}

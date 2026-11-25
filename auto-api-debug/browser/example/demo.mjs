import { createServer } from 'node:http';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
export function demo(serviceFile = fileURLToPath(new URL('./orders.mjs', import.meta.url))) {
  return createServer((req, res) => {
    const url = new URL(req.url, 'http://localhost');
    res.setHeader('Cache-Control', 'no-store');
    if (url.pathname === '/api/orders' || url.pathname === '/api/detail') {
      res.setHeader('Content-Type', 'application/json');
      const list = url.pathname === '/api/orders';
      const ok = list
        ? url.searchParams.get('storeId') === 'TEST-01'
        : url.searchParams.get('id') === 'ORDER-01';
      res.end(
        JSON.stringify(
          ok
            ? { code: 0, data: list ? [{ id: 'ORDER-01' }] : { status: '已发货' } }
            : { code: 4001, data: null },
        ),
      );
      return;
    }
    const source = readFileSync(serviceFile, 'utf8');
    if (url.pathname === '/orders.mjs') {
      res.setHeader('Content-Type', 'text/javascript');
      res.end(source);
      return;
    }
    if (url.pathname !== '/') {
      res.writeHead(404);
      res.end();
      return;
    }
    const build = createHash('sha256').update(source).digest('hex').slice(0, 12);
    res.setHeader('Content-Type', 'text/html; charset=utf-8');
    res.end(`<!doctype html><meta charset="utf-8"><meta name="app-build" content="${build}"><label>门店 <input id="store"></label><button id="query">查询</button><output id="result"></output><button id="detail" hidden>详情</button><output id="status"></output><script type="module">
      import {orderQuery} from './orders.mjs';
      const el = id => document.getElementById(id);
      el('query').onclick = async () => {
        const r = await (await fetch('/api/orders?' + orderQuery(el('store').value))).json();
        el('result').textContent = r.data?.[0]?.id || '查询失败'; el('detail').hidden = r.code !== 0;
      };
      el('detail').onclick = async () => {
        const r = await (await fetch('/api/detail?id=' + encodeURIComponent(el('result').textContent))).json(); el('status').textContent = r.data?.status || '查询失败';
      };</script>`);
  });
}
if (process.argv[1] === fileURLToPath(import.meta.url))
  demo(process.argv[2]).listen(4178, '127.0.0.1', () => console.log('http://127.0.0.1:4178'));

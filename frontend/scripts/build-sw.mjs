// 构建后生成 Service Worker：扫描 dist 内全部产物，按内容哈希生成缓存版本号并写入预缓存清单。
// 用法：vite build 之后执行（package.json 的 build 脚本已串联）
// 策略：
//   - 静态资源（壳 + 带 hash 的 assets + 图标 + KaTeX 字体）：预缓存，cache-first
//   - 页面导航：network-first，断网回退缓存的 /index.html
//   - /api/*：NetworkOnly，永不缓存（学习记录、错题、会话是私人数据）
import { readdirSync, statSync, writeFileSync, rmSync, existsSync } from 'node:fs'
import { join, relative, sep } from 'node:path'
import { createHash } from 'node:crypto'

const dist = join(process.cwd(), 'dist')
if (!existsSync(dist)) {
  console.error('[build-sw] dist 不存在，请先运行 vite build')
  process.exit(1)
}

function walk(dir) {
  const out = []
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    const st = statSync(p)
    if (st.isDirectory()) out.push(...walk(p))
    else out.push(p)
  }
  return out
}

// 先删掉旧 sw.js，避免被算进清单
const swPath = join(dist, 'sw.js')
if (existsSync(swPath)) rmSync(swPath)

const files = walk(dist)
  .map((p) => ({ p, rel: '/' + relative(dist, p).split(sep).join('/'), size: statSync(p).size }))
  .filter((f) => f.rel !== '/sw.js')

const h = createHash('sha256')
for (const f of files.sort((a, b) => a.rel.localeCompare(b.rel))) {
  h.update(f.rel)
  h.update(String(f.size))
}
const version = h.digest('hex').slice(0, 10)
const precache = files.map((f) => f.rel).sort()

const sw = `/* 自动生成：frontend/scripts/build-sw.mjs —— 不要手改 dist/sw.js */
const CACHE = 'zb-pwa-${version}';
const PRECACHE = ${JSON.stringify(precache, null, 2)};

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k.startsWith('zb-pwa-') && k !== CACHE).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // API 一律走网络，绝不落缓存
  if (url.pathname.startsWith('/api/')) return;

  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(CACHE).then((cache) => cache.put('/index.html', copy)).catch(() => {});
          return res;
        })
        .catch(() => caches.match('/index.html').then((hit) => hit || Response.error()))
    );
    return;
  }

  event.respondWith(
    caches.match(req).then((hit) => {
      if (hit) return hit;
      return fetch(req)
        .then((res) => {
          if (res && res.ok && res.type === 'basic') {
            const copy = res.clone();
            caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => Response.error());
    })
  );
});
`

writeFileSync(swPath, sw)
console.log(`[build-sw] dist/sw.js 已生成：缓存 ${precache.length} 个文件，版本 ${version}`)

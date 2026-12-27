// 늘 서버에서 새로 받고, 연결이 안 될 때만 마지막으로 받은 것을 보여준다.
const CACHE = 'bookmark-v1'
const SHELL = ['/', '/static/style.css', '/static/app.js', '/static/cat.svg', '/static/manifest.webmanifest', '/api/feed']

self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())))
self.addEventListener('activate', e => e.waitUntil(caches.keys()
  .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
  .then(() => self.clients.claim())))
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url)
  // 운영자 기능, 등록, RSS는 저장하지 않는다.
  if (e.request.method !== 'GET' || url.origin !== location.origin || !SHELL.includes(url.pathname)) return
  e.respondWith(fetch(e.request).then(res => {
    if (res.ok) {
      const copy = res.clone()
      e.waitUntil(caches.open(CACHE).then(c => c.put(url.pathname, copy)))
    }
    return res
  }).catch(() => caches.match(url.pathname).then(hit => hit || Response.error())))
})

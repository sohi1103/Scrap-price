/* 오늘의 단가표 PWA — 오프라인 캐시 + prices.json 네트워크 우선 */
const CACHE = 'scrap-price-pwa-v3';
const CORE = ['./', './index.html', './manifest.json', './icon-192.png', './icon-512.png'];
const FONT_HOST = 'cdn.jsdelivr.net';

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(CORE))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  // 시세 파일(prices.json): 네트워크 우선 — 온라인이면 항상 최신, 오프라인일 때만 이전 캐시
  if (url.origin === self.location.origin && /\/prices\.json$/.test(url.pathname)) {
    event.respondWith(
      fetch(req, { cache: 'no-store' }).then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put('./prices.json', copy));
        }
        return res;
      }).catch(() => caches.match('./prices.json', { ignoreSearch: true }).then((cached) =>
        cached || new Response('', { status: 504, statusText: 'Offline' })
      ))
    );
    return;
  }

  // 페이지 열기: 네트워크 우선(새 버전이 바로 반영) + 오프라인이면 캐시
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req).then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put('./index.html', copy));
        }
        return res;
      }).catch(() => caches.match('./index.html', { ignoreSearch: true }).then((cached) =>
        cached || caches.match('./')
      ))
    );
    return;
  }

  // 같은 출처(앱 파일): 캐시 우선 + 뒤에서 조용히 갱신
  if (url.origin === self.location.origin) {
    event.respondWith(
      caches.match(req, { ignoreSearch: true }).then((cached) => {
        const network = fetch(req).then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(req, copy));
          }
          return res;
        }).catch(() => null);
        if (cached) return cached;
        return network.then((res) => {
          if (res) return res;
          if (req.mode === 'navigate') return caches.match('./index.html');
          return new Response('', { status: 504, statusText: 'Offline' });
        });
      })
    );
    return;
  }

  // Pretendard CDN 글꼴: 한 번 받아 두면 오프라인에서도 사용
  if (url.hostname === FONT_HOST) {
    event.respondWith(
      caches.match(req).then((cached) => {
        if (cached) return cached;
        return fetch(req).then((res) => {
          if (res && (res.ok || res.type === 'opaque')) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(req, copy));
          }
          return res;
        }).catch(() => new Response('', { status: 504, statusText: 'Offline' }));
      })
    );
  }
});

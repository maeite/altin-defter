// Altın Defter: uygulamayı çevrimdışı da açılabilir yapan önbellek.
const V = 'altin-defter-v4';
const CORE = ['./', './index.html', './manifest.webmanifest', './icons/icon-180.png', './icons/icon-192.png', './icons/icon-512.png'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(V).then(c => c.addAll(CORE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== V).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', e => {
  const req = e.request;
  const url = new URL(req.url);
  // Fiyat servisleri gibi başka sitelere giden istekler her zaman internetten gelir.
  if (req.method !== 'GET' || url.origin !== location.origin || url.pathname.includes('/data/')) return;

  // Sayfanın kendisi: önce internet (güncellemeler hemen gelsin), yoksa önbellek.
  if (req.mode === 'navigate' || url.pathname.endsWith('/') || url.pathname.endsWith('.html')) {
    e.respondWith(
      fetch(req)
        .then(r => { const copy = r.clone(); caches.open(V).then(c => c.put(req, copy)); return r; })
        .catch(() => caches.match(req).then(r => r || caches.match('./index.html')))
    );
    return;
  }

  // Simgeler ve okuma kütüphaneleri: önce önbellek.
  e.respondWith(
    caches.match(req).then(r => r || fetch(req).then(r2 => {
      if (r2.ok) { const copy = r2.clone(); caches.open(V).then(c => c.put(req, copy)); }
      return r2;
    }))
  );
});

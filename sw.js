/**
 * Service worker - działanie offline.
 *
 * - Pliki aplikacji, indeks i przepisy (.md): najpierw sieć, przy braku sieci kopia z cache.
 * - Wszystkie przepisy są pobierane do cache w tle po instalacji, więc działają offline
 *   nawet jeśli nie były wcześniej otwierane.
 * - Zdjęcia i zasoby z innych domen (CDN, czcionki): najpierw cache.
 *
 * Zmień VERSION przy zmianie listy plików aplikacji.
 */
const VERSION = 'v10';
const APP_CACHE = `cookbook-app-${VERSION}`;
const IMG_CACHE = 'cookbook-img';
const MAX_IMAGES = 150;

const APP_SHELL = [
  './',
  'index.html',
  'app.js',
  'cooking.js',
  'portions.js',
  'shopping.js',
  'style.css',
  'recipes.json',
  'manifest.json',
  'icons/icon-32.png',
  'icons/icon-192.png',
  'https://cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js',
];

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(APP_CACHE);
    // no-cache: nowa wersja pobiera świeże pliki, a nie kopie z cache HTTP przeglądarki
    await cache.addAll(APP_SHELL.map(url => new Request(url, { cache: 'no-cache' })));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys
      .filter(k => k.startsWith('cookbook-app-') && k !== APP_CACHE)
      .map(k => caches.delete(k)));
    await self.clients.claim();
  })());
  event.waitUntil(precacheRecipes());
});

async function precacheRecipes() {
  try {
    const cache = await caches.open(APP_CACHE);
    const res = await fetch('recipes.json', { cache: 'no-cache' });
    const data = await res.json();
    const paths = data.flatMap(c => c.recipes.map(r => r.path));
    await Promise.allSettled(paths.map(async p => {
      const url = new URL(p, self.registration.scope).href;
      if (!(await cache.match(url))) await cache.add(url);
    }));
  } catch (err) {
    console.warn('Nie udało się pobrać przepisów do cache:', err);
  }
}

async function networkFirst(request) {
  const cache = await caches.open(APP_CACHE);
  try {
    // no-cache: zawsze zapytaj serwer o świeżość (tani 304), żeby po wdrożeniu nie serwować starych plików z cache HTTP.
    const response = await fetch(request, { cache: 'no-cache' });
    if (response.ok) cache.put(request, response.clone());
    return response;
  } catch (err) {
    const cached = await cache.match(request, { ignoreSearch: request.mode === 'navigate' });
    if (cached) return cached;
    if (request.mode === 'navigate') return cache.match('index.html');
    throw err;
  }
}

async function cacheFirst(request) {
  const cached = await caches.match(request);   // szuka we wszystkich cache (też w APP_CACHE)
  if (cached) return cached;
  const cache = await caches.open(IMG_CACHE);
  const response = await fetch(request);
  if (response.ok || response.type === 'opaque') {
    await cache.put(request, response.clone());
    trimCache(cache);
  }
  return response;
}

async function trimCache(cache) {
  const keys = await cache.keys();
  await Promise.all(keys.slice(0, Math.max(0, keys.length - MAX_IMAGES)).map(k => cache.delete(k)));
}

self.addEventListener('fetch', event => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);

  if (url.origin === self.location.origin) {
    event.respondWith(networkFirst(request));
  } else if (request.destination === 'image' || /fonts\.(googleapis|gstatic)\.com|cdn\.jsdelivr\.net/.test(url.host)) {
    event.respondWith(cacheFirst(request));
  }
});

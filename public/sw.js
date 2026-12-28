// Service worker do Barcas Rio.
// Regra de ouro: dado ao vivo (/estado, /chave, /api/*) NUNCA é guardado nem servido do cache.
// Páginas: rede primeiro, com a última versão guardada (ou a página offline) se a rede falhar.
// Arquivos estáticos do próprio site (css, ícones): cache com atualização em segundo plano.
const VERSAO = "v1";
const CACHE = "barcas-" + VERSAO;
const BASICO = ["/offline.html", "/estilo.css", "/icones/icone-192.png", "/icones/icone-512.png"];
const AO_VIVO = [/^\/estado/, /^\/chave/, /^\/api\//, /^\/frota\/frota\.json$/];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(BASICO)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin) return;   // terceiros (mapa, fontes): direto da rede
  if (AO_VIVO.some(r => r.test(url.pathname))) return;                   // ao vivo: sempre da rede
  if (req.mode === "navigate") {
    e.respondWith(fetch(req).then(r => {
      if (r.ok) { const c = r.clone(); caches.open(CACHE).then(ca => ca.put(req, c)); }
      return r;
    }).catch(async () => (await caches.match(req)) || (await caches.match("/offline.html"))));
    return;
  }
  e.respondWith(caches.match(req).then(hit => {
    const rede = fetch(req).then(r => {
      if (r.ok) { const c = r.clone(); caches.open(CACHE).then(ca => ca.put(req, c)); }
      return r;
    });
    return hit || rede;
  }));
});

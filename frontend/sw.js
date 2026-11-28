// Service worker mínimo: permite instalar o sistema como aplicativo (Chrome, Edge, Safari).
// Não guarda nada em cache; tudo vem sempre do servidor.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => { });

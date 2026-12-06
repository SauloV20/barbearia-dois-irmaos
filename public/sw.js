// Recebe as notificações push. De propósito não guarda páginas em cache,
// para que nenhum dado do painel fique salvo no aparelho.
self.addEventListener("push", (evento) => {
  let dados = {};
  try { dados = evento.data ? evento.data.json() : {}; } catch { dados = { texto: evento.data?.text() }; }
  evento.waitUntil(
    self.registration.showNotification(dados.titulo || "Barbearia Dois Irmãos", {
      body: dados.texto || "",
      icon: "/static/icone-192.png",
      badge: "/static/icone-192.png",
      data: { url: dados.url || "/" },
      vibrate: [200, 100, 200],
    })
  );
});

self.addEventListener("notificationclick", (evento) => {
  evento.notification.close();
  const destino = new URL(evento.notification.data?.url || "/", self.location.origin).href;
  evento.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((janelas) => {
      for (const j of janelas) {
        if (j.url.startsWith(self.location.origin)) { j.navigate(destino); return j.focus(); }
      }
      return self.clients.openWindow(destino);
    })
  );
});

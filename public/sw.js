// Só cuida das notificações. De propósito não guarda páginas em cache,
// para que nenhum dado do painel fique salvo no aparelho.
self.addEventListener("notificationclick", (evento) => {
  evento.notification.close();
  evento.waitUntil(
    self.clients.matchAll({ type: "window" }).then((janelas) =>
      janelas.length ? janelas[0].focus() : self.clients.openWindow("/barbeiro/painel")
    )
  );
});

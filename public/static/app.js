"use strict";

// Confirmação antes de ações que desfazem algo.
document.addEventListener("submit", (e) => {
  const pergunta = e.target.dataset.confirmar;
  if (pergunta && !window.confirm(pergunta)) e.preventDefault();
});

// ---------- Escolha de horário (cliente) ----------
const formulario = document.getElementById("form-agendar");
if (formulario) {
  const caixa = document.getElementById("horarios");
  const aviso = document.getElementById("aviso-horarios");
  const botao = document.getElementById("confirmar");
  let pedido = 0;

  async function atualizar() {
    const f = new FormData(formulario);
    const barbeiro = f.get("barbeiro"), servico = f.get("servico"), data = f.get("data");
    caixa.replaceChildren();
    botao.disabled = true;
    if (!barbeiro || !servico || !data) return;
    const meu = ++pedido;
    aviso.textContent = "Buscando horários…";
    try {
      const url = `${formulario.dataset.horarios}?${new URLSearchParams({ barbeiro, servico, data })}`;
      const r = await fetch(url);
      if (!r.ok) throw new Error(r.status);
      const { horarios } = await r.json();
      if (meu !== pedido) return;
      aviso.textContent = horarios.length ? "" : "Sem horário livre nesse dia. Tente outro.";
      for (const h of horarios) {
        const rotulo = document.createElement("label");
        rotulo.className = "opcao";
        const campo = Object.assign(document.createElement("input"), { type: "radio", name: "hora", value: h, required: true });
        const texto = Object.assign(document.createElement("span"), { textContent: h });
        rotulo.append(campo, texto);
        caixa.append(rotulo);
      }
    } catch {
      if (meu === pedido) aviso.textContent = "Não foi possível carregar. Atualize a página.";
    }
  }

  formulario.addEventListener("change", (e) => {
    if (e.target.name === "hora") botao.disabled = false;
    else if (["barbeiro", "servico", "data"].includes(e.target.name)) atualizar();
  });
  formulario.addEventListener("submit", () => { botao.disabled = true; });
}

// ---------- Alertas do painel (barbeiro) ----------
const painel = document.getElementById("conteudo-painel");
if (painel) {
  const botao = document.getElementById("ativar-alertas");
  const toasts = document.getElementById("toasts");
  const lista = document.getElementById("lista-avisos");
  const CHAVE = "alertas-ligados";
  let ultimo = Number(painel.dataset.ultimo);
  let audio = null;
  let buscando = false;

  const ler = () => { try { return localStorage.getItem(CHAVE) === "1"; } catch { return false; } };
  const gravar = () => { try { localStorage.setItem(CHAVE, "1"); } catch { /* sem armazenamento */ } };

  function ligarSom() {
    const Contexto = window.AudioContext || window.webkitAudioContext;
    if (!Contexto) return;
    audio = audio || new Contexto();
    audio.resume();
  }

  function apitar() {
    if (!audio) return;
    [0, 0.25, 0.5].forEach((atraso, i) => {
      const osc = audio.createOscillator(), ganho = audio.createGain();
      osc.frequency.value = i === 2 ? 1175 : 880;
      ganho.gain.setValueAtTime(0.25, audio.currentTime + atraso);
      ganho.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + atraso + 0.2);
      osc.connect(ganho).connect(audio.destination);
      osc.start(audio.currentTime + atraso);
      osc.stop(audio.currentTime + atraso + 0.22);
    });
    if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
  }

  async function notificar(texto) {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    const opcoes = { body: texto, icon: "/static/icone-192.png" };
    try {
      const sw = navigator.serviceWorker && (await navigator.serviceWorker.getRegistration());
      if (sw) await sw.showNotification("Barbearia", opcoes);
      else new Notification("Barbearia", opcoes);
    } catch { /* o aviso na tela continua valendo */ }
  }

  function mostrar(a) {
    const t = Object.assign(document.createElement("div"), { className: `toast ${a.tipo}`, textContent: a.texto });
    t.title = "Toque para fechar";
    t.addEventListener("click", () => t.remove());
    toasts.append(t);
    lista.querySelector(".vazio")?.remove();
    const li = document.createElement("li");
    li.append(Object.assign(document.createElement("span"), { textContent: a.texto }));
    lista.prepend(li);
  }

  async function consultar() {
    if (buscando) return;
    buscando = true;
    try {
      const r = await fetch(`${painel.dataset.avisos}?depois=${ultimo}`);
      if (r.status === 401 || r.status === 403) return window.location.reload();
      if (!r.ok) return;
      const { avisos } = await r.json();
      if (!avisos.length) return;
      for (const a of avisos) { ultimo = a.id; mostrar(a); notificar(a.texto); }
      apitar();
      const novo = await fetch(painel.dataset.conteudo);
      if (novo.ok && !novo.redirected) painel.innerHTML = await novo.text();
    } catch { /* sem internet: tenta de novo no próximo ciclo */ }
    finally { buscando = false; }
  }

  function marcarLigado() { botao.textContent = "Alertas ligados · testar"; }

  botao.addEventListener("click", async () => {
    ligarSom();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
    if ("Notification" in window && Notification.permission === "default") await Notification.requestPermission();
    gravar();
    marcarLigado();
    apitar();
    notificar("Alertas funcionando.");
  });

  if (ler()) {
    marcarLigado();
    // O navegador só libera som depois de um toque na página.
    document.addEventListener("pointerdown", ligarSom, { once: true });
  }
  setInterval(consultar, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) consultar(); });
}

document.getElementById("imprimir")?.addEventListener("click", () => window.print());

// ---------- Menu hambúrguer ----------
(() => {
  const topo = document.getElementById("topo");
  const botao = document.getElementById("abrir-menu");
  const veu = document.getElementById("veu");
  if (!topo || !botao) return;
  const menu = document.getElementById("menu-principal");

  function alternar(abrir) {
    topo.classList.toggle("aberto", abrir);
    botao.setAttribute("aria-expanded", String(abrir));
    botao.setAttribute("aria-label", abrir ? "Fechar menu" : "Abrir menu");
    veu.hidden = !abrir;
    if (abrir) menu.querySelector("a, button")?.focus();
  }

  botao.addEventListener("click", () => alternar(!topo.classList.contains("aberto")));
  veu.addEventListener("click", () => alternar(false));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && topo.classList.contains("aberto")) { alternar(false); botao.focus(); }
  });
  menu.addEventListener("click", (e) => { if (e.target.closest("a")) alternar(false); });
  window.matchMedia("(min-width: 761px)").addEventListener("change", (e) => { if (e.matches) alternar(false); });
})();

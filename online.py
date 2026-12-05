"""Coloca o modo de teste na internet por um túnel gratuito da Cloudflare.

O link (https://....trycloudflare.com) muda toda vez que este programa é aberto
e só funciona enquanto esta janela estiver aberta e o computador ligado.
"""
import atexit
import os
import re
import runpy
import subprocess
import threading
import urllib.request
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
EXE = RAIZ / "ferramentas" / "cloudflared.exe"
DOWNLOAD = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
PADRAO = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def baixar_cloudflared():
    if EXE.exists():
        return
    print("Baixando o cloudflared (programa oficial da Cloudflare, só na primeira vez)...")
    EXE.parent.mkdir(exist_ok=True)
    try:  # usa os certificados do Windows (o Python sozinho às vezes não os encontra)
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        pass
    temporario = EXE.with_suffix(".baixando")
    try:
        urllib.request.urlretrieve(DOWNLOAD, temporario)
    except OSError as erro:
        raise SystemExit(f"Não consegui baixar o cloudflared ({erro}). Baixe manualmente em\n"
                         f"{DOWNLOAD}\ne salve como {EXE}")
    temporario.replace(EXE)


def acompanhar(processo):
    """Lê a saída do túnel (sem parar, para ele não travar) e mostra o link."""
    achou = False
    for linha in processo.stderr:
        if achou:
            continue
        m = PADRAO.search(linha)
        if m:
            achou = True
            link = m.group(0)
            (RAIZ / "dados").mkdir(exist_ok=True)
            (RAIZ / "dados" / "link-online.txt").write_text(link + "\n", encoding="utf-8")
            print("\n" + "=" * 64)
            print(f"  LINK PARA O CELULAR:  {link}")
            print(f"  Plaquinha com QR:     {link}/placa")
            print("  (pode levar uns 30 segundos para o link começar a abrir)")
            print("=" * 64 + "\n")
            threading.Timer(8, webbrowser.open, [link + "/placa"]).start()


if __name__ == "__main__":
    (RAIZ / "dados" / "link-online.txt").unlink(missing_ok=True)
    baixar_cloudflared()
    tunel = subprocess.Popen(
        [str(EXE), "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:8000"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
    )
    atexit.register(tunel.terminate)
    threading.Thread(target=acompanhar, args=(tunel,), daemon=True).start()
    os.environ.update(HTTPS="1", ATRAS_DE_PROXY="1", ABRIR_NAVEGADOR="0")
    runpy.run_path(str(RAIZ / "testar.py"), run_name="__main__")

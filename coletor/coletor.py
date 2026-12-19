#!/usr/bin/env python3
"""
Coletor na nuvem (Render ou Vercel Daemon): ouve o AISStream, aprende as
viagens, guarda tudo no Redis e no Neon e publica o resumo que o site mostra.
Não atende visitas. Se houver a variável PORT (Render), responde /saude, para a
verificação da hospedagem e o serviço que o mantém acordado, e, só quando há
SENHA_SAIDAS, a página /informar (saídas informadas à mão). As saídas informadas
e as automáticas por horário estão em informadas.py.

Variáveis obrigatórias:
  AISSTREAM_API_KEY
  UPSTASH_REDIS_REST_URL e UPSTASH_REDIS_REST_TOKEN  (ou KV_REST_API_URL/TOKEN)
  DATABASE_URL  (ou POSTGRES_URL)
Opcionais:
  BARCAS_INTERVALO_S=20      de quanto em quanto tempo o site recebe dados
  BARCAS_ENVIOS_POR_DIA=4    envios da fila ao banco
  SENHA_SAIDAS               senha (8 caracteres ou mais) que libera /informar

Uma vez por dia (HORA_DO_APRENDIZADO), aprender.py mede o acerto da previsão
e ajusta os parâmetros dela, num processo à parte e com prioridade baixa. O
resultado fica no banco (tabela aprendizado) e em /aprendizado.

O disco do servidor é temporário: a cada partida o histórico é refeito a partir
do banco e da fila.

Para juntar o histórico de outro painel, ponha o arquivo .db dele (e o .db-wal, se
houver) ao lado deste arquivo. Posições que o banco já tem não entram de novo.
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import barcas_rio_ais as base
import chave as chaves
import historico
import informadas
import nuvem
import painel
import previsao
import relatorio

SEMENTE = Path(__file__).resolve().with_name("semente.db")
APRENDER = Path(__file__).resolve().with_name("aprender.py")
HORA_DO_APRENDIZADO = 4          # hora local, com pouco movimento
APRENDER_LIMITE_S = 3 * 3600
APRENDER_ATRASADO_S = 26 * 3600  # sem resultado há mais que isso: roda logo após a partida
APRENDER_LOGO_S = 900
# O Render Free adormece o serviço após 15 minutos sem visitas de fora. O próprio
# coletor visita o seu endereço público de tempos em tempos, para não depender só
# do despertador externo (que já falhou e deixou o mapa parado de madrugada).
AUTOVISITA_S = 8 * 60


def variavel(*nomes):
    for nome in nomes:
        if os.environ.get(nome):
            # Aspas copiadas junto com o valor não fazem parte dele.
            return os.environ[nome].strip().strip("\"'").strip()
    sys.exit(f"Falta a variável {' ou '.join(nomes)} no projeto.")


class Saude(BaseHTTPRequestHandler):
    """
    Diz que o processo está de pé. Não mostra mais nada nem aceita comandos, a não
    ser em /informar quando há senha configurada.
    """
    timeout = 10
    server_version = "barcas"
    sys_version = ""
    saidas = None  # informadas.Saidas
    aprendizado = []  # resultados de aprender.py, do mais antigo ao mais novo

    def pagina_de_saidas(self):
        return bool(self.saidas and self.saidas.ativa
                    and self.path.split("?")[0] == "/informar")

    def do_POST(self):
        if not self.pagina_de_saidas():
            return self.send_error(501)
        self.saidas.responder(self)

    def do_GET(self, corpo=True):
        if self.pagina_de_saidas():
            return self.saidas.responder(self)
        caminho = self.path.split("?")[0]
        if caminho == "/aprendizado":
            texto, tipo = json.dumps(self.aprendizado, ensure_ascii=False).encode("utf-8"), \
                "application/json; charset=utf-8"
        elif caminho in ("/", "/saude"):
            texto, tipo = b"ok\n", "text/plain"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(texto)))
        self.end_headers()
        if corpo:
            self.wfile.write(texto)

    def do_HEAD(self):
        self.do_GET(corpo=False)

    def log_message(self, *args):
        pass


def atender_saude(porta):
    servidor = painel.Servidor(("0.0.0.0", porta), Saude)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    endereco = (os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
    if endereco:
        threading.Thread(target=autovisita, args=(endereco + "/saude",), daemon=True).start()


def autovisita(endereco, intervalo=AUTOVISITA_S):
    """Visita o endereço público do coletor, para o Render não o adormecer."""
    falhas = 0
    while True:
        time.sleep(intervalo)
        try:
            pedido = urllib.request.Request(endereco, headers={"User-Agent": "barcas-coletor"})
            with urllib.request.urlopen(pedido, timeout=30) as r:
                r.read()
            if falhas:
                nuvem.avisar(f"autovisita voltou a responder após {falhas} falha(s)")
            falhas = 0
        except Exception as e:
            falhas += 1
            if falhas in (1, 3) or falhas % 12 == 0:
                nuvem.avisar(f"autovisita falhou ({falhas}x): {type(e).__name__}")


def preparar(n):
    """Monta, na pasta atual, o histórico e a lista de barcas guardados na nuvem."""
    n.banco.preparar()
    semeadas = n.semear(SEMENTE)
    if semeadas:
        nuvem.avisar(f"{semeadas} posições iniciais levadas ao banco")
    # Históricos trazidos de outros painéis: qualquer .db posto ao lado deste arquivo.
    for arquivo in sorted(SEMENTE.parent.glob("*.db")):
        if arquivo != SEMENTE:
            n._tentar(f"juntar {arquivo.name}", lambda: nuvem.avisar(
                "{}: {} posições lidas, {} novas".format(arquivo.name, *n.importar(arquivo))))
    base.MMSI_FILE.write_text(json.dumps(n.ler_barcas(), ensure_ascii=False), encoding="utf-8")
    # Parâmetros aprendidos nos dias anteriores.
    n._tentar("ler o aprendizado", lambda: Saude.aprendizado.extend(n.banco.ler_aprendizado()))
    if Saude.aprendizado:
        mudou = previsao.aplicar_parametros(Saude.aprendizado[-1].get("parametros"))
        nuvem.avisar(f"parâmetros aprendidos: {previsao.parametros()}"
                     + ("" if mudou else " (os de fábrica)"))
    linhas = n.ler_historico(time.time() - previsao.DIAS_DE_HISTORICO * 86400)
    local = historico.Historico()
    with local.db:
        local.db.executemany("INSERT INTO posicoes VALUES (?,?,?,?,?,?)", linhas)
    local.db.close()
    nuvem.avisar(f"histórico carregado: {len(linhas)} posições")


def espera_ate_aprender(agora):
    """Segundos até a próxima HORA_DO_APRENDIZADO local."""
    t = time.localtime(agora)
    alvo = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, HORA_DO_APRENDIZADO, 0, 0, 0, 0, -1))
    if alvo <= agora:
        alvo = time.mktime((t.tm_year, t.tm_mon, t.tm_mday + 1, HORA_DO_APRENDIZADO, 0, 0, 0, 0, -1))
    return alvo - agora


def aprender_agora(n, tracker, pasta):
    """Roda aprender.py sobre o histórico da pasta e aplica o que ele escolher."""
    r = subprocess.run(
        [sys.executable, str(APRENDER), "--pasta", pasta,
         "--atuais", json.dumps(previsao.parametros())],
        cwd=str(APRENDER.parent), capture_output=True, text=True,
        timeout=APRENDER_LIMITE_S, preexec_fn=lambda: os.nice(19))
    if r.returncode:
        raise RuntimeError(f"aprender.py saiu com {r.returncode}: {r.stderr.strip()[-300:]}")
    resultado = json.loads(r.stdout)
    mudou = previsao.aplicar_parametros(resultado["parametros"])
    if mudou:
        tracker.placar.medidas.clear()  # o acerto do site passa a medir com os novos
    Saude.aprendizado[:] = (Saude.aprendizado + [resultado])[-30:]
    n.banco.gravar_aprendizado(resultado)
    depois = resultado.get("depois") or {}
    nuvem.avisar(f"aprendizado: acerto {depois.get('acerto_pct')}% em "
                 f"{depois.get('previsoes')} previsões; mudou {mudou or 'nada'}")


def rotina_de_aprendizado(n, tracker, pasta):
    ultimo = Saude.aprendizado[-1]["medido_em"] if Saude.aprendizado else 0
    agora = time.time()
    espera = (APRENDER_LOGO_S if agora - ultimo > APRENDER_ATRASADO_S
              else espera_ate_aprender(agora))
    while not n.parar.wait(espera):
        n._tentar("aprender", lambda: aprender_agora(n, tracker, pasta))
        espera = espera_ate_aprender(time.time()) + 60


RELATORIO_A_CADA_S = 6 * 3600


def relatorio_agora(n):
    """Recalcula viagens e paradas do histórico inteiro e publica para o site."""
    linhas = n.ler_historico(0)
    dados = relatorio.gerar(linhas, base.KNOWN_MMSI)
    n.publicar_relatorio(dados)
    nuvem.avisar(f"relatório: {len(dados['t'])} viagens e {len(dados['p'])} paradas publicadas")


def rotina_do_relatorio(n):
    espera = 120  # logo depois da partida, para o site nunca ficar muito defasado
    while not n.parar.wait(espera):
        n._tentar("relatório", lambda: relatorio_agora(n))
        espera = RELATORIO_A_CADA_S


def main():
    chave, motivo = chaves.validar(variavel("AISSTREAM_API_KEY"))
    if motivo:
        sys.exit(f"AISSTREAM_API_KEY inválida. {motivo}")
    intervalo = max(5, int(os.environ.get("BARCAS_INTERVALO_S") or 20))
    endereco_banco = variavel("DATABASE_URL", "POSTGRES_URL")
    if not endereco_banco.startswith(("postgresql://", "postgres://")):
        sys.exit("DATABASE_URL deve começar com postgresql:// (copie só o endereço, sem 'psql').")
    n = nuvem.Nuvem(
        nuvem.Redis(variavel("UPSTASH_REDIS_REST_URL", "KV_REST_API_URL"),
                    variavel("UPSTASH_REDIS_REST_TOKEN", "KV_REST_API_TOKEN")),
        nuvem.Banco(endereco_banco),
        intervalo_s=intervalo,
        envios_por_dia=max(1, int(os.environ.get("BARCAS_ENVIOS_POR_DIA") or 4)))

    senha = (os.environ.get("SENHA_SAIDAS") or "").strip()
    saidas = informadas.Saidas(senha, n.redis, os.environ.get("RENDER_EXTERNAL_URL"))
    if senha and not saidas.ativa:
        nuvem.avisar(f"SENHA_SAIDAS ignorada: use pelo menos {informadas.SENHA_MIN} caracteres")
    Saude.saidas = saidas

    signal.signal(signal.SIGTERM, painel.encerrar)
    # Antes de esperar a trava: o Render só desliga o coletor antigo depois que
    # o novo responde.
    if os.environ.get("PORT"):
        atender_saude(int(os.environ["PORT"]))
    rotina, dono = None, False
    try:
        # Numa atualização, o coletor antigo e o novo rodam juntos por instantes.
        avisou = False
        while not n.pegar_trava():
            if not avisou:
                nuvem.avisar("outro coletor está ativo; aguardando")
                avisou = True
            time.sleep(3)
        dono = True
        rotina = threading.Thread(target=n.rodar, daemon=True)
        rotina.start()  # já renova a trava enquanto o histórico carrega

        os.chdir(tempfile.mkdtemp(prefix="barcas-"))
        preparar(n)
        tracker = painel.PainelTracker()
        threading.Thread(target=rotina_de_aprendizado, args=(n, tracker, os.getcwd()),
                         daemon=True).start()
        threading.Thread(target=rotina_do_relatorio, args=(n,), daemon=True).start()
        tracker.historico.ao_gravar = n.enfileirar
        salvar_local = tracker.save_mmsi

        def salvar_mmsi():
            salvar_local()
            n.barcas_novas = dict(tracker.barcas)

        tracker.save_mmsi = salvar_mmsi
        saidas.iniciar(lambda: dict(tracker.barcas))
        resumir = tracker.resumo
        tracker.resumo = lambda *a, **k: saidas.aplicar(
            resumir(*a, **k), tracker.embarcacoes, tracker.historico)
        painel.INTERVALO_PAGINA_PUBLICA_S = intervalo
        caixas = [base.BBOX_GUANABARA]
        # Baía da Ilha Grande (Mangaratiba, Abraão, Angra): desligada até
        # BARCAS_ILHA_GRANDE=1 no painel do Render.
        if os.environ.get("BARCAS_ILHA_GRANDE", "").lower() in ("1", "sim", "true"):
            caixas.append(base.BBOX_ILHA_GRANDE)
        p = painel.Painel(tracker, caixas, chave, publico=True, outras=False)
        n.painel = p
        asyncio.run(painel.executar(
            p, {"BoundingBoxes": caixas, "FilterMessageTypes": painel.TIPOS_MENSAGEM}))
    except KeyboardInterrupt:
        print("\nEncerrando.")
    except nuvem.ErroNuvem as e:
        sys.exit(f"[nuvem] parando: {e}")
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # deixa terminar de guardar
        n.parar.set()
        if rotina:
            rotina.join(20)
        if dono:
            n._tentar("guardar o que faltava", n.descarregar)
            n._tentar("liberar a trava", n.soltar_trava)
            print("Encerrado.", flush=True)


if __name__ == "__main__":
    main()

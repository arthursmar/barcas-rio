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

O disco do servidor é temporário: a cada partida o histórico é refeito a partir
do banco e da fila.

Para juntar o histórico de outro painel, ponha o arquivo .db dele (e o .db-wal, se
houver) ao lado deste arquivo. Posições que o banco já tem não entram de novo.
"""

import asyncio
import json
import os
import signal
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import barcas_rio_ais as base
import chave as chaves
import historico
import informadas
import nuvem
import painel
import previsao

SEMENTE = Path(__file__).resolve().with_name("semente.db")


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
        if self.path.split("?")[0] not in ("/", "/saude"):
            return self.send_error(404)
        texto = b"ok\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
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
    linhas = n.ler_historico(time.time() - previsao.DIAS_DE_HISTORICO * 86400)
    local = historico.Historico()
    with local.db:
        local.db.executemany("INSERT INTO posicoes VALUES (?,?,?,?,?,?)", linhas)
    local.db.close()
    nuvem.avisar(f"histórico carregado: {len(linhas)} posições")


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

#!/usr/bin/env python3
"""
Painel AIS das barcas do Rio: mapa ao vivo no navegador.

Usa a mesma lógica de identificação de barcas_rio_ais.py (MMSIs conhecidos,
nomes da frota e descoberta por estações) e grava os mesmos arquivos
barcas_mmsi.json e barcas_posicoes.json.

Mostra a previsão de chegada das barcas em movimento (veja previsao.py), as
rotas aprendidas e as próximas partidas previstas (veja horarios.py).

A chave do AISStream é digitada na própria página (opcionalmente lembrada no
computador). A variável AISSTREAM_API_KEY, se existir, também serve.

Uso:
  python painel.py                  # abre em http://127.0.0.1:8000
  python painel.py --abrir          # abre o navegador sozinho
  python painel.py --so-conhecidas  # só MMSIs já salvos
  python painel.py --ilha-grande    # inclui a Baía da Ilha Grande
  python painel.py --porta 8080
  python painel.py --publico        # site: veja DEPLOY.md

Modo público (--publico ou BARCAS_PUBLICO=1): somente leitura, aceita acesso de
fora, a chave vem só de AISSTREAM_API_KEY e a página mostra apenas as barcas.
Variáveis: PORT, BARCAS_DADOS (pasta dos dados), BARCAS_MOSTRAR_OUTRAS=1.
"""

import argparse
import asyncio
import gzip
import json
import os
import signal
import socketserver
import sys
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import websockets
from websockets.exceptions import WebSocketException

import acerto
import barcas_rio_ais as base
import chave as chaves
import estimativa
import horarios
import previsao

PASTA = Path(__file__).resolve().parent
MAPA = PASTA / "mapa.html"

TIPOS_POSICAO = ("PositionReport", "StandardClassBPositionReport", "ExtendedClassBPositionReport")
TIPOS_MENSAGEM = list(TIPOS_POSICAO) + ["ShipStaticData", "StaticDataReport"]

PONTOS_TRILHA = 240
DISTANCIA_MINIMA_TRILHA_M = 15
# Conexão aberta sem nenhuma mensagem por tanto tempo é considerada travada: reconecta.
SILENCIO_MAXIMO_S = 10 * 60
BURACO_TRILHA_S = 600      # sem sinal por mais que isso, a trilha é interrompida
HORAS_DE_TRILHA = 6        # ao restaurar do histórico
# O mapa desenha só a viagem mais recente de cada embarcação.
AFASTAMENTO_MINIMO_VIAGEM_M = 800   # menos que isso é manobra, não outra viagem
BURACO_ENTRE_VIAGENS_S = 20 * 60    # silêncio maior que este separa viagens
DURACAO_MAXIMA_TRILHA_S = 90 * 60
# Barcas ficam no mapa com a última posição conhecida; as demais saem depois disto.
ESQUECER_OUTRAS_APOS_S = 24 * 3600
ARQUIVO_MAPA = Path("barcas_mapa.json")  # posições do mapa, para sobreviver a reinícios
SALVAR_MAPA_A_CADA_S = 15
# Modo público
INTERVALO_PAGINA_PUBLICA_S = 5
ESPERA_APOS_ERRO_S = 300    # sem ninguém para trocar a chave, tenta de novo mais tarde


def segmentos(trilha):
    """Divide a trilha onde faltou sinal, para não ligar pontos com uma reta falsa."""
    partes, anterior = [], None
    for lat, lon, ts in trilha:
        if anterior is None or ts - anterior > BURACO_TRILHA_S:
            partes.append([])
        partes[-1].append((lat, lon))
        anterior = ts
    return partes


def ultima_viagem(trilha):
    """Pontos da viagem mais recente: a que está em curso ou, se a embarcação está
    numa estação, a que a trouxe até ela."""
    pontos = list(trilha)
    i = len(pontos) - 1
    while i >= 0 and base.station_at(*pontos[i][:2]):  # parada atual
        i -= 1
    if i < 0:
        return pontos[-1:]
    fim = pontos[i][2]
    while i >= 0:
        lat, lon, ts = pontos[i]
        na_estacao = base.station_at(lat, lon)
        # O ponto de uma estação guarda a última vez em que foi vista ali, então o
        # intervalo antes de ela chegar não diz nada.
        if i + 1 < len(pontos) and not base.station_at(*pontos[i + 1][:2]):
            if pontos[i + 1][2] - ts > BURACO_ENTRE_VIAGENS_S:
                break
        if not na_estacao and fim - ts > DURACAO_MAXIMA_TRILHA_S:
            break
        if na_estacao and any(base.haversine_m(lat, lon, *q[:2]) >= AFASTAMENTO_MINIMO_VIAGEM_M
                              for q in pontos[i + 1:]):
            return pontos[i:]  # saída vista: a viagem começa aqui
        i -= 1
    return pontos[i + 1:]


class PainelTracker(base.Tracker):
    """Tracker original + estado de todas as embarcações, para desenhar o mapa."""

    def __init__(self):
        super().__init__()
        self.embarcacoes = {}  # mmsi -> estado
        self.mensagens = 0
        self.ultima_mensagem = None
        self.previsor = previsao.Previsor.do_historico(self.historico)
        self._aprendido = (None, {}, [], [])
        self.placar = acerto.Placar()
        self.linhas_osm = estimativa.carregar()
        self._gravado = (0, None)  # (instante da consulta, totais do banco)
        self.ouvindo_desde = None  # início da recepção contínua de mensagens
        self.restaurar_mapa()

    def restaurar_mapa(self):
        """Recoloca no mapa as posições anteriores (arquivo do mapa e histórico)."""
        try:
            salvas = json.loads(ARQUIVO_MAPA.read_text(encoding="utf-8"))
            for mmsi, s in salvas.items():
                trilha = deque((tuple(p) for p in s["trilha"]), maxlen=PONTOS_TRILHA)
                self.embarcacoes[mmsi] = {
                    "lat": s["lat"], "lon": s["lon"], "vel": s["vel"], "rumo": s["rumo"],
                    # recalculada: as coordenadas das estações podem ter mudado
                    "estacao": base.station_at(s["lat"], s["lon"]),
                    "visto": s["visto"], "trilha": trilha}
                if s.get("nome"):
                    self.names[mmsi] = s["nome"]
                if s.get("tipo") is not None:
                    self.types[mmsi] = s["tipo"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            print(f"Aviso: não consegui ler {ARQUIVO_MAPA}: {e}", file=sys.stderr)

        # O histórico das barcas pode ser mais completo ou mais novo que o arquivo.
        for mmsi in self.barcas:
            pontos = self.historico.ultimos(mmsi, PONTOS_TRILHA)
            atual = self.embarcacoes.get(mmsi)
            if not pontos or (atual and atual["visto"] >= pontos[-1].ts):
                continue
            ultimo = pontos[-1]
            trilha = deque(maxlen=PONTOS_TRILHA)
            for p in pontos:
                if ultimo.ts - p.ts <= HORAS_DE_TRILHA * 3600:
                    trilha.append((round(p.lat, 5), round(p.lon, 5), p.ts))
            self.embarcacoes[mmsi] = {
                "lat": ultimo.lat, "lon": ultimo.lon, "vel": ultimo.sog, "rumo": ultimo.cog,
                "estacao": base.station_at(ultimo.lat, ultimo.lon), "visto": ultimo.ts,
                "trilha": trilha}

    def salvar_mapa(self):
        dados = {
            mmsi: dict(e, trilha=list(e["trilha"]), tipo=self.types.get(mmsi),
                       nome=self.barcas.get(mmsi) or self.names.get(mmsi))
            for mmsi, e in self.embarcacoes.items()}
        temporario = ARQUIVO_MAPA.with_suffix(".tmp")
        try:
            temporario.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
            os.replace(temporario, ARQUIVO_MAPA)  # nunca deixa o arquivo pela metade
        except OSError as e:
            print(f"Aviso: não consegui salvar {ARQUIVO_MAPA}: {e}", file=sys.stderr)

    def aprendido(self, agora):
        """Rotas, horários e travessias; só recalcula com viagem nova ou outro dia."""
        chave = (len(self.previsor.viagens), len(self.previsor.vistas), len(self.barcas),
                 horarios.momento(agora)[0])
        if self._aprendido[0] != chave:
            viagens = [v for v in self.previsor.viagens if v.mmsi in self.barcas]
            tempos = self.previsor.travessias(self.barcas)
            self._aprendido = (chave, horarios.aprender_rotas(viagens, tempos),
                               horarios.aprender_grade(tempos, self.previsor.cobertura), tempos)
        return self._aprendido[1:]

    def partidas(self, grade, agora):
        saidas = horarios.saidas_registradas(self.previsor, self.barcas, agora - 3600)
        recebendo = self.ultima_mensagem and agora - self.ultima_mensagem < 120
        previstas = horarios.proximas_partidas(
            grade, saidas, agora, self.ouvindo_desde if recebendo else None)[:8]
        for p in previstas:
            p["barca"] = self.barcas.get(p["barca"]) or p["barca"]
        return previstas

    def registrar_aprendizado(self, dados, agora):
        rotas, grade, tempos = self.aprendido(agora)
        dados["rotas"] = [{"origem": a, "destino": b, "tracado": r["tracado"],
                           "viagens": r["viagens"], "duracao_s": r["duracao"],
                           "duracao_min_s": r["duracao_min"], "duracao_max_s": r["duracao_max"],
                           "ultima": r["ultima"], "ultima_duracao_s": r["ultima_duracao"]}
                          for (a, b), r in rotas.items()]
        dados["viagens_registradas"] = len(tempos)
        dados["horarios_aprendidos"] = len(grade)
        dados["partidas"] = self.partidas(grade, agora)
        dados["acerto"] = self.placar.atualizar(
            [v for v in self.previsor.viagens if v.mmsi in self.barcas], self.previsor.cobertura,
            tempos=tempos)
        if agora - self._gravado[0] >= 10:
            self._gravado = (agora, self.historico.totais())
        posicoes, desde = self._gravado[1]
        dados["gravado"] = {"posicoes": posicoes, "desde": desde}
        return dados

    def estimar_posicao(self, mmsi, agora):
        """Onde a barca deve estar, se parou de dar sinal enquanto navegava."""
        seg = self.previsor.barcos.get(mmsi)
        e = self.embarcacoes.get(mmsi)
        # Só vale se a previsão e o mapa falam do mesmo último sinal.
        if not (seg and seg.trecho and e) or e["visto"] - seg.trecho[-1].ts > 60:
            return None
        chegada = self.previsor.prever(mmsi, self.barcas, agora,
                                       idade_max=estimativa.SEM_SINAL_MAX_S)
        return estimativa.estimar(self.linhas_osm, seg.trecho, agora, seg.origem, chegada)

    def registrar(self, mmsi, ponto):
        super().registrar(mmsi, ponto)
        self.previsor.alimentar(mmsi, ponto)

    def handle(self, msg):
        self.mensagens += 1
        agora = time.time()
        if self.ultima_mensagem is None or agora - self.ultima_mensagem >= 120:
            self.ouvindo_desde = agora
        self.ultima_mensagem = agora

        mtype = msg.get("MessageType")
        mmsi = str(msg.get("MetaData", {}).get("MMSI", ""))
        if not mmsi:
            return
        body = msg.get("Message", {}).get(mtype) or {}

        # Classe B manda nome e tipo em mensagens próprias.
        if mtype == "StaticDataReport":
            parte_a = body.get("ReportA") or {}
            parte_b = body.get("ReportB") or {}
            if parte_b.get("Valid") and parte_b.get("ShipType"):
                self.types[mmsi] = parte_b["ShipType"]
            super().handle(msg)
            if parte_a.get("Valid") and (parte_a.get("Name") or "").strip():
                self.names[mmsi] = parte_a["Name"].strip()
            self.classify(mmsi)
            return
        if mtype == "ExtendedClassBPositionReport":
            if body.get("Type"):
                self.types[mmsi] = body["Type"]
            if (body.get("Name") or "").strip():
                self.names[mmsi] = body["Name"].strip()

        super().handle(msg)

        if mtype not in TIPOS_POSICAO:
            return
        lat, lon = body.get("Latitude"), body.get("Longitude")
        if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
            return

        # Valores que no AIS significam "não disponível".
        vel = body.get("Sog")
        if vel is not None and vel >= 102.2:
            vel = None
        rumo = body.get("TrueHeading")
        if rumo is None or rumo >= 360:
            rumo = body.get("Cog")
        if rumo is not None and rumo >= 360:
            rumo = None

        e = self.embarcacoes.setdefault(mmsi, {"trilha": deque(maxlen=PONTOS_TRILHA)})
        e.update(lat=lat, lon=lon, vel=vel, rumo=rumo,
                 estacao=base.station_at(lat, lon), visto=time.time())
        trilha = e["trilha"]
        agora = e["visto"]
        if (not trilha or agora - trilha[-1][2] > BURACO_TRILHA_S
                or base.haversine_m(*trilha[-1][:2], lat, lon) >= DISTANCIA_MINIMA_TRILHA_M):
            trilha.append((round(lat, 5), round(lon, 5), agora))
        else:
            trilha[-1] = (*trilha[-1][:2], agora)  # parado: o ponto continua atual

    def resumo(self, conexao, caixas, outras=True):
        agora = time.time()
        for mmsi in [m for m, e in self.embarcacoes.items()
                     if m not in self.barcas and agora - e["visto"] > ESQUECER_OUTRAS_APOS_S]:
            del self.embarcacoes[mmsi]

        lista = []
        for mmsi in set(self.barcas) | set(self.embarcacoes if outras else ()):
            e = self.embarcacoes.get(mmsi)
            item = {
                "mmsi": mmsi,
                "nome": self.barcas.get(mmsi) or self.names.get(mmsi) or "",
                "tipo": self.types.get(mmsi),
                "barca": mmsi in self.barcas,
                "posicao": None,
                "previsao": self.previsor.prever(mmsi, self.barcas, agora)
                            if mmsi in self.barcas else None,
                "estimativa": self.estimar_posicao(mmsi, agora) if mmsi in self.barcas else None,
            }
            if e:
                item["posicao"] = {
                    "lat": e["lat"], "lon": e["lon"], "vel": e["vel"], "rumo": e["rumo"],
                    "estacao": e["estacao"], "idade_s": int(agora - e["visto"]),
                    "visto": e["visto"], "trilha": segmentos(ultima_viagem(e["trilha"])),
                }
            lista.append(item)
        lista.sort(key=lambda i: (not i["barca"], i["nome"] or "~", i["mmsi"]))

        return self.registrar_aprendizado({
            "conexao": conexao,
            "agora": agora,
            "mensagens": self.mensagens,
            "ultima_mensagem_s": None if self.ultima_mensagem is None else int(agora - self.ultima_mensagem),
            "caixas": caixas,
            "raio_estacao_m": base.STATION_RADIUS_M,
            "estacoes": [
                {"nome": n, "lat": la, "lon": lo}
                for n, (la, lo) in base.STATIONS.items()
                if any(c[0][0] <= la <= c[1][0] and c[0][1] <= lo <= c[1][1] for c in caixas)
            ],
            "embarcacoes": lista,
        }, agora)


class Painel:
    def __init__(self, tracker, caixas, chave_inicial=None, publico=False, outras=True):
        self.publico = publico
        self.outras = outras
        self.comprimido = None
        self.tracker = tracker
        self.caixas = caixas
        self.conexao = {"estado": "conectando", "detalhe": ""} if chave_inicial \
            else {"estado": "sem chave", "detalhe": "informe a chave nesta página"}
        # (versão, chave): trocada de uma vez só pela thread do servidor HTTP.
        self.chave = (0, chave_inicial)
        self.json = b""
        self.publicar()

    def trocar_chave(self, nova):
        self.chave = (self.chave[0] + 1, nova)

    def publicar(self):
        # Gerado na thread do asyncio; o servidor HTTP só lê a referência pronta.
        # Visitantes não recebem detalhes de erro do servidor.
        conexao = dict(self.conexao, detalhe="") if self.publico else self.conexao
        dados = self.tracker.resumo(conexao, self.caixas, self.outras)
        if self.publico:
            dados["publico"] = {"outras": self.outras, "intervalo_s": INTERVALO_PAGINA_PUBLICA_S}
        else:
            # A chave em si nunca sai do servidor.
            dados["chave"] = {"definida": bool(self.chave[1]), "salva": chaves.existe()}
        self.json = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        if self.publico:  # comprime uma vez para todos os visitantes
            self.comprimido = (self.json, gzip.compress(self.json, 5))

    def estado(self, estado, detalhe=""):
        self.conexao = {"estado": estado, "detalhe": detalhe}
        self.publicar()
        print(f"[{estado}] {detalhe}".rstrip())


class Servidor(ThreadingHTTPServer):
    def server_bind(self):
        # O padrão consulta o nome da máquina na rede, o que pode atrasar muito a partida.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def criar_servidor(painel, porta, host="127.0.0.1"):
    enderecos = {f"127.0.0.1:{porta}", f"localhost:{porta}"}

    class Handler(BaseHTTPRequestHandler):
        timeout = 10
        server_version = "barcas"
        sys_version = ""

        def local(self):
            # Barra páginas de outros sites que tentem usar o painel pelo navegador.
            origem = self.headers.get("Origin")
            return (self.headers.get("Host") in enderecos
                    and (origem is None or origem in {f"http://{e}" for e in enderecos}))

        def do_GET(self):
            if not (painel.publico or self.local()):
                self.send_error(403)
            elif self.path == "/":
                self.responder(MAPA.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/estado":
                pronto = painel.comprimido
                if pronto and self.aceita_gzip():
                    self.responder(pronto[1], "application/json; charset=utf-8", comprimido=True)
                else:
                    self.responder(painel.json, "application/json; charset=utf-8")
            elif self.path == "/saude":
                # Só diz que o processo está de pé: queda do AISStream não exige reinício.
                self.responder_json({"ok": True, "conexao": painel.conexao["estado"]})
            else:
                self.send_error(404)

        def aceita_gzip(self):
            return "gzip" in self.headers.get("Accept-Encoding", "")

        def do_POST(self):
            if painel.publico:  # site é somente leitura: ninguém mexe na chave
                return self.send_error(403)
            # Exigir JSON obriga outro site a pedir permissão (CORS), que não damos.
            if not self.local() or self.headers.get("Content-Type") != "application/json":
                return self.send_error(403)
            if self.path != "/chave":
                return self.send_error(404)
            try:
                tamanho = int(self.headers.get("Content-Length", ""))
                if not 0 < tamanho <= 1024:
                    raise ValueError
                pedido = json.loads(self.rfile.read(tamanho))
                if not isinstance(pedido, dict):
                    raise ValueError
            except ValueError:
                return self.send_error(400)

            try:
                if pedido.get("esquecer") is True:
                    chaves.esquecer()
                    painel.trocar_chave(None)
                else:
                    nova, motivo = chaves.validar(pedido.get("chave"))
                    if motivo:
                        return self.responder_json({"erro": motivo}, 400)
                    if pedido.get("lembrar") is True:
                        chaves.salvar(nova)
                    else:
                        chaves.esquecer()  # não deixa uma chave antiga guardada
                    painel.trocar_chave(nova)
            except OSError as e:
                return self.responder_json(
                    {"erro": f"Não consegui gravar o arquivo da chave: {e.strerror}"}, 500)
            self.responder_json({"ok": True})

        def responder_json(self, dados, status=200):
            self.responder(json.dumps(dados, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8", status)

        def responder(self, corpo, tipo, status=200, comprimido=False):
            self.send_response(status)
            self.send_header("Content-Type", tipo)
            self.send_header("X-Content-Type-Options", "nosniff")
            if painel.publico:
                self.send_header("Vary", "Accept-Encoding")
            if comprimido:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, *args):
            pass

    return Servidor((host, porta), Handler)


async def publicar_periodicamente(painel):
    salvo_em = time.monotonic()
    while True:
        painel.publicar()
        if time.monotonic() - salvo_em >= SALVAR_MAPA_A_CADA_S:
            painel.tracker.salvar_mapa()
            salvo_em = time.monotonic()
        await asyncio.sleep(1)


async def ouvir(painel, assinatura):
    espera = 2
    quedas_imediatas = 0
    while True:
        conectado_em, antes = None, painel.tracker.mensagens
        try:
            painel.estado("conectando", "pode levar até um minuto")
            async with websockets.connect(base.WS_URL, ping_interval=20, ping_timeout=60,
                                          close_timeout=5,
                                          open_timeout=base.OPEN_TIMEOUT_S) as ws:
                await ws.send(json.dumps(assinatura))  # precisa sair em até 3 s
                conectado_em = time.monotonic()
                painel.estado("conectado")
                painel.tracker.salvar_mapa()
                while True:
                    try:
                        bruto = await asyncio.wait_for(ws.recv(), SILENCIO_MAXIMO_S)
                    except websockets.ConnectionClosedOK:
                        break
                    except asyncio.TimeoutError:
                        raise asyncio.TimeoutError(
                            f"sem mensagens do AISStream há {SILENCIO_MAXIMO_S // 60} min")
                    msg = json.loads(bruto)
                    if "error" in msg:
                        painel.estado("erro", str(msg["error"]))
                        if not painel.publico:
                            return  # a página pede outra chave
                        await asyncio.sleep(ESPERA_APOS_ERRO_S)
                        break
                    painel.tracker.handle(msg)
                    espera = 2
            motivo = "o servidor encerrou a conexão"
        # asyncio.TimeoutError precisa estar aqui: antes do Python 3.11 não é OSError.
        except (WebSocketException, OSError, asyncio.TimeoutError) as e:
            motivo = str(e) or type(e).__name__
        if conectado_em is not None:
            imediata = (time.monotonic() - conectado_em < 5
                        and painel.tracker.mensagens == antes)
            quedas_imediatas = quedas_imediatas + 1 if imediata else 0
        if quedas_imediatas >= 2:
            motivo = ("a conexão cai logo após abrir. Pode ser chave inválida (confira-a) "
                      "ou instabilidade do AISStream")
        painel.tracker.salvar_mapa()  # caiu: guarda o que há antes de tentar de novo
        painel.estado("reconectando", f"{motivo}; nova tentativa em {espera}s")
        await asyncio.sleep(espera)
        espera = min(espera * 2, 60)


async def executar(painel, assinatura):
    """Mantém a conexão com a chave atual, recomeçando quando ela muda."""
    publicador = asyncio.ensure_future(publicar_periodicamente(painel))
    escuta, versao = None, None
    try:
        while True:
            nova_versao, chave = painel.chave
            if nova_versao != versao:
                versao = nova_versao
                await cancelar(escuta)
                escuta = None
                if chave:
                    escuta = asyncio.ensure_future(
                        ouvir(painel, dict(assinatura, APIKey=chave)))
                else:
                    painel.estado("sem chave", "informe a chave nesta página")
            # Erro do AISStream encerra a escuta, mas a página continua no ar.
            if escuta and escuta.done():
                escuta.result()  # propaga falhas inesperadas
                escuta = None
            await asyncio.sleep(0.3)
    finally:
        painel.tracker.salvar_mapa()
        publicador.cancel()
        await cancelar(escuta)


async def cancelar(tarefa):
    if tarefa and not tarefa.done():
        tarefa.cancel()
        await asyncio.wait([tarefa])


def ligado(variavel):
    return os.environ.get(variavel, "").strip().lower() in ("1", "true", "sim", "yes")


def encerrar(*_):
    # Servidores param o programa com SIGTERM: trata como Ctrl+C, para salvar o mapa.
    raise KeyboardInterrupt


def main():
    ap = argparse.ArgumentParser(description="Mapa ao vivo das barcas do Rio via AISStream.io")
    ap.add_argument("--so-conhecidas", action="store_true", help="filtra só pelos MMSIs já salvos")
    ap.add_argument("--ilha-grande", action="store_true", help="inclui a Baía da Ilha Grande")
    ap.add_argument("--porta", type=int, help="padrão 8000 (no modo público, a variável PORT)")
    ap.add_argument("--abrir", action="store_true", help="abre o navegador")
    ap.add_argument("--publico", action="store_true",
                    help="site somente leitura, acessível de fora")
    args = ap.parse_args()
    publico = args.publico or ligado("BARCAS_PUBLICO")
    porta = args.porta or int((publico and os.environ.get("PORT")) or 8000)
    host = (os.environ.get("BARCAS_HOST") or "0.0.0.0") if publico else "127.0.0.1"

    # No computador é opcional: vale também a chave salva ou a digitada na página.
    chave = os.environ.get("AISSTREAM_API_KEY")
    if chave:
        chave, motivo = chaves.validar(chave)
        if motivo:
            print(f"AISSTREAM_API_KEY ignorada. {motivo}", file=sys.stderr)
    if publico and not chave:
        sys.exit("Modo público: defina a variável AISSTREAM_API_KEY no servidor.")
    chave = chave or chaves.ler()

    pasta = Path(os.environ.get("BARCAS_DADOS") or PASTA)
    try:
        pasta.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        sys.exit(f"Não consegui criar a pasta de dados {pasta}: {e.strerror}")
    if not os.access(str(pasta), os.W_OK):
        sys.exit(f"Sem permissão para gravar na pasta de dados {pasta}.")
    os.chdir(pasta)  # o histórico e os .json ficam nesta pasta
    tracker = PainelTracker()
    caixas = [base.BBOX_GUANABARA] + ([base.BBOX_ILHA_GRANDE] if args.ilha_grande else [])
    assinatura = {"BoundingBoxes": caixas, "FilterMessageTypes": TIPOS_MENSAGEM}
    if args.so_conhecidas:
        if not tracker.barcas:
            sys.exit("Nenhum MMSI conhecido ainda. Rode sem --so-conhecidas primeiro.")
        assinatura["FiltersShipMMSI"] = list(tracker.barcas)[:50]  # limite do AISStream: 50

    painel = Painel(tracker, caixas, chave, publico,
                    outras=not publico or ligado("BARCAS_MOSTRAR_OUTRAS"))
    try:
        servidor = criar_servidor(painel, porta, host)
    except OSError as e:
        sys.exit(f"Não consegui usar a porta {porta} ({e}). Tente --porta 8080.")
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{porta}"
    print(f"Painel em {url}  (Ctrl+C para encerrar)"
          + (f" · modo público, escutando em {host}:{porta}" if publico else ""))
    if args.abrir:
        webbrowser.open(url)

    signal.signal(signal.SIGTERM, encerrar)
    try:
        asyncio.run(executar(painel, assinatura))
    except KeyboardInterrupt:
        print("\nEncerrado.")
    finally:
        servidor.shutdown()


if __name__ == "__main__":
    main()

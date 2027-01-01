#!/usr/bin/env python3
"""
Rastreamento em tempo real das embarcações da Barcas Rio (sistema aquaviário
do Rio de Janeiro) via AISStream.io.

Como identifica as barcas:
  1. MMSIs já conhecidos (lista KNOWN_MMSI + arquivo barcas_mmsi.json)
  2. Nome do navio batendo com a lista FLEET_NAMES
  3. Descoberta automática: embarcação de passageiros (tipo AIS 60-69) que
     para (menos de 1 nó) em pelo menos 2 estações diferentes (Praça XV,
     Arariboia, Charitas, Cocotá, Paquetá)

MMSIs descobertos são salvos em barcas_mmsi.json. Com isso, as próximas
execuções podem usar o filtro de MMSI do próprio AISStream (--so-conhecidas).

As posições das barcas e das demais embarcações de passageiros vão para
barcas_historico.db, usado pela previsão de chegada (previsao.py).

Uso:
  pip install websockets
  export AISSTREAM_API_KEY="sua_chave"
  python barcas_rio_ais.py                  # descoberta + rastreamento
  python barcas_rio_ais.py --so-conhecidas  # só MMSIs já salvos (menos tráfego)
  python barcas_rio_ais.py --ilha-grande    # inclui a linha Mangaratiba/Angra/Abraão
"""

import argparse
import asyncio
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import websockets
from websockets.exceptions import WebSocketException

import historico

# O AISStream fecha em 31/12/2026. O Open Waters aceita o mesmo formato: basta
# AIS_WS_URL=wss://ais.openwaters.io/v0/stream (e AISSTREAM_API_KEY = token dele).
WS_URL = os.environ.get("AIS_WS_URL") or "wss://stream.aisstream.io/v0/stream"
# A Open Waters exige User-Agent nos acessos a partir de 01/02/2027.
USER_AGENT = "barcas-rio-coletor/1.0 (+https://barcas.rio)"
# O AISStream pode demorar mais de 30 s para aceitar a conexão
# (o padrão do websockets é 10 s).
OPEN_TIMEOUT_S = 90
MMSI_FILE = Path("barcas_mmsi.json")
POSITIONS_FILE = Path("barcas_posicoes.json")

# Baía de Guanabara: [[lat_min, lon_min], [lat_max, lon_max]]
BBOX_GUANABARA = [[-22.97, -43.28], [-22.70, -43.02]]
# Baía da Ilha Grande (Mangaratiba / Abraão / Angra dos Reis)
BBOX_ILHA_GRANDE = [[-23.20, -44.40], [-22.90, -43.95]]

# Estações (lat, lon). Charitas, Cocotá, Mangaratiba, Abraão e Angra são as
# pontas das linhas de barca no OpenStreetMap; as demais, aproximadas.
STATIONS = {
    "Praça XV": (-22.9024, -43.1720),
    "Arariboia": (-22.8936, -43.1258),
    "Charitas": (-22.9313, -43.0996),
    "Cocotá": (-22.8041, -43.1777),
    "Paquetá": (-22.7620, -43.1070),
    "Mangaratiba": (-22.9612, -44.0427),
    "Abraão": (-23.1389, -44.1681),
    "Angra dos Reis": (-23.0089, -44.3153),
}
STATION_RADIUS_M = 350
# Abaixo desta velocidade (nós) a embarcação conta como parada na estação.
STOPPED_MAX_KN = 1.0

# MMSIs conhecidos. Acrescente aqui os que você confirmar.
KNOWN_MMSI = {
    "710102030": "GAVEA",
    "710021070": "PAO DE ACUCAR",
    # Conferidos em capturas de tela do MarineTraffic (27/11/2026).
    "710004485": "ANGRA DOS REIS",
    "710019710": "URCA III",
    "710020960": "NEVES V",
    "710020980": "ZEUS I",
    "710020990": "APOLO 1",
    "710023770": "CORCOVADO",
    "710024480": "ITACOATIARA",
    "710025930": "ILHA GRANDE",
    "710030930": "HARPIA",
    "710102038": "INGA II",
    "710102039": "NETUNO",
    "710102036": "ITAIPU",
    "710019690": "BRIZAMAR",
    "710102046": "CHARITAS",
}

# Nomes da frota (sem acento, maiúsculas). A lista é parcial: complete com a frota atual.
FLEET_NAMES = [
    "GAVEA", "CORCOVADO", "PAO DE ACUCAR",
]

PASSENGER_TYPES = range(60, 70)


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def station_at(lat, lon):
    for name, (slat, slon) in STATIONS.items():
        if haversine_m(lat, lon, slat, slon) <= STATION_RADIUS_M:
            return name
    return None


def normalize(name):
    if not name:
        return ""
    table = str.maketrans("ÁÀÂÃÉÊÍÓÔÕÚÇ", "AAAAEEIOOOUC")
    return re.sub(r"\s+", " ", name.upper().translate(table)).strip()


def name_matches(name):
    n = normalize(name)
    return any(re.search(rf"\b{re.escape(f)}\b", n) for f in FLEET_NAMES)


class Tracker:
    def __init__(self):
        self.barcas = dict(KNOWN_MMSI)          # mmsi -> nome
        self.names = {}                          # mmsi -> nome (todas)
        self.types = {}                          # mmsi -> tipo AIS
        self.visits = {}                         # mmsi -> set(estações)
        self.positions = {}                      # mmsi -> último estado
        self.historico = historico.Historico()
        self.load()

    def load(self):
        if MMSI_FILE.exists():
            try:
                self.barcas.update(json.loads(MMSI_FILE.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError) as e:
                print(f"Aviso: não consegui ler {MMSI_FILE}: {e}", file=sys.stderr)

    def registrar(self, mmsi, ponto):
        self.historico.gravar(mmsi, ponto)

    def save_mmsi(self):
        MMSI_FILE.write_text(json.dumps(self.barcas, ensure_ascii=False, indent=2), encoding="utf-8")

    def save_positions(self):
        POSITIONS_FILE.write_text(json.dumps(self.positions, ensure_ascii=False, indent=2), encoding="utf-8")

    def mark_barca(self, mmsi, reason):
        if mmsi in self.barcas:
            return
        self.barcas[mmsi] = self.names.get(mmsi, "")
        self.save_mmsi()
        print(f"[+] Nova barca identificada: {mmsi} {self.barcas[mmsi]!r} ({reason})")

    def classify(self, mmsi):
        if mmsi in self.barcas:
            return
        if name_matches(self.names.get(mmsi)):
            self.mark_barca(mmsi, "nome da frota")
        elif self.types.get(mmsi) in PASSENGER_TYPES and len(self.visits.get(mmsi, ())) >= 2:
            self.mark_barca(mmsi, f"passageiros parados em {sorted(self.visits[mmsi])}")

    def handle(self, msg):
        mtype = msg.get("MessageType")
        meta = msg.get("MetaData", {})
        mmsi = str(meta.get("MMSI", ""))
        if not mmsi:
            return
        if meta.get("ShipName", "").strip():
            self.names[mmsi] = meta["ShipName"].strip()

        body = msg.get("Message", {}).get(mtype, {})

        if mtype == "ShipStaticData":
            if body.get("Name", "").strip():
                self.names[mmsi] = body["Name"].strip()
            if "Type" in body:
                self.types[mmsi] = body["Type"]
            self.classify(mmsi)
            if mmsi in self.barcas and self.names.get(mmsi) and not self.barcas[mmsi]:
                self.barcas[mmsi] = self.names[mmsi]
                self.save_mmsi()
            return

        if mtype not in ("PositionReport", "StandardClassBPositionReport", "ExtendedClassBPositionReport"):
            return

        lat, lon = body.get("Latitude"), body.get("Longitude")
        if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
            return

        st = station_at(lat, lon)
        sog = body.get("Sog")
        # Só passar perto não conta; sem velocidade informada também não.
        if st and sog is not None and sog < STOPPED_MAX_KN:
            self.visits.setdefault(mmsi, set()).add(st)
        self.classify(mmsi)

        # Passageiros ainda não identificados também entram no histórico: se
        # virarem barca depois, as viagens anteriores já estarão gravadas.
        if mmsi in self.barcas or self.types.get(mmsi) in PASSENGER_TYPES:
            cog = body.get("Cog")
            self.registrar(mmsi, historico.Ponto(
                time.time(), lat, lon,
                None if sog is None or sog >= 102.2 else sog,
                None if cog is None or cog >= 360 else cog,
            ))

        if mmsi not in self.barcas:
            return

        name = self.barcas[mmsi] or self.names.get(mmsi, "?")
        state = {
            "nome": name,
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "velocidade_nos": sog,
            "rumo": body.get("Cog"),
            "estacao": st,
            "hora_utc": meta.get("time_utc") or datetime.now(timezone.utc).isoformat(),
        }
        self.positions[mmsi] = state
        self.save_positions()

        status = f"atracada em {st}" if st and (sog or 0) < 1 else f"{sog} nós"
        print(f"{datetime.now():%H:%M:%S}  {name:<20} {mmsi}  {lat:.5f},{lon:.5f}  {status}")


async def run(api_key, only_known, ilha_grande):
    tracker = Tracker()
    boxes = [BBOX_GUANABARA] + ([BBOX_ILHA_GRANDE] if ilha_grande else [])

    sub = {
        "APIKey": api_key,
        "BoundingBoxes": boxes,
        "FilterMessageTypes": [
            "PositionReport", "StandardClassBPositionReport",
            "ExtendedClassBPositionReport", "ShipStaticData",
        ],
    }
    if only_known:
        if not tracker.barcas:
            sys.exit("Nenhum MMSI conhecido ainda. Rode sem --so-conhecidas primeiro.")
        sub["FiltersShipMMSI"] = list(tracker.barcas)[:50]  # limite do AISStream: 50

    backoff = 2
    while True:
        try:
            print("Conectando (pode levar até um minuto)…")
            async with websockets.connect(WS_URL, ping_interval=20, ping_timeout=60,
                                          user_agent_header=USER_AGENT,
                                          open_timeout=OPEN_TIMEOUT_S) as ws:
                await ws.send(json.dumps(sub))  # precisa sair em até 3 s
                print(f"Conectado. {len(tracker.barcas)} barca(s) conhecida(s). Aguardando dados…")
                backoff = 2
                async for raw in ws:
                    msg = json.loads(raw)
                    if "error" in msg:
                        sys.exit(f"Erro do AISStream: {msg['error']}")
                    tracker.handle(msg)
        # asyncio.TimeoutError precisa estar aqui: antes do Python 3.11 não é OSError.
        except (WebSocketException, OSError, asyncio.TimeoutError) as e:
            print(f"Conexão caiu ({e}). Reconectando em {backoff}s…", file=sys.stderr)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)


def main():
    ap = argparse.ArgumentParser(description="Rastreia as barcas do Rio via AISStream.io")
    ap.add_argument("--so-conhecidas", action="store_true", help="filtra só pelos MMSIs já salvos")
    ap.add_argument("--ilha-grande", action="store_true", help="inclui a Baía da Ilha Grande")
    args = ap.parse_args()

    key = os.environ.get("AISSTREAM_API_KEY")
    if not key:
        sys.exit("Defina AISSTREAM_API_KEY (chave grátis em https://aisstream.io).")
    try:
        asyncio.run(run(key, args.so_conhecidas, args.ilha_grande))
    except KeyboardInterrupt:
        print("\nEncerrado.")


if __name__ == "__main__":
    main()

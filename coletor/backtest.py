#!/usr/bin/env python3
"""
Backtest da previsão sobre um CSV de posições exportado do Neon
(colunas: mmsi, ts, lat, lon, sog, cog).

Cada viagem é refeita só com as viagens que terminaram antes dela, como em
acerto.py. Acerto = destino certo e erro de até 3 min. Mostra o acerto geral,
sem Paquetá, por rota e por período.

Uso:
  python backtest.py posicoes.csv [--desde AAAA-MM-DD] [--parametros '{"PESO_RITMO": 0}']
"""

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from multiprocessing import Pool

import acerto
import barcas_rio_ais as base
import previsao
from historico import Ponto

VIAGENS = []
PARAMETROS = {}


def carregar(caminho):
    por_barca = defaultdict(list)
    with open(caminho, newline="") as f:
        for r in csv.DictReader(f):
            if r["mmsi"] in base.KNOWN_MMSI:
                por_barca[r["mmsi"]].append(Ponto(
                    float(r["ts"]), float(r["lat"]), float(r["lon"]),
                    float(r["sog"]) if r["sog"] != "" else None,
                    float(r["cog"]) if r["cog"] != "" else None))
    previsor = previsao.Previsor()
    for mmsi in sorted(por_barca):
        for p in sorted(por_barca[mmsi], key=lambda x: x.ts):
            previsor.alimentar(mmsi, p)
    return sorted(previsor.viagens, key=lambda v: v.pontos[-1].ts)


def medir_viagens(indices):
    previsao.aplicar_parametros(PARAMETROS)
    linhas = []
    for i in indices:
        v = VIAGENS[i]
        anteriores = [a for a in VIAGENS[:i] if a.pontos[-1].ts <= v.pontos[0].ts]
        for trecho in previsao.amostras(v):
            r = previsao.estimar(v.mmsi, v.origem, trecho, anteriores)
            if r and r["situacao"] == "navegando":
                linhas.append((i, v.pontos[-1].ts, (v.origem, v.destino),
                               r["destino"] == v.destino, r["chegada"] - v.pontos[-1].ts))
    return linhas


def main():
    global VIAGENS, PARAMETROS
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("csv")
    ap.add_argument("--desde", default="2026-12-12", help="mede as viagens que terminam a partir deste dia")
    ap.add_argument("--parametros", default="{}", help="parâmetros de previsao.py, em JSON")
    args = ap.parse_args()
    PARAMETROS = json.loads(args.parametros)
    VIAGENS = carregar(args.csv)
    desde = datetime.strptime(args.desde, "%Y-%m-%d").timestamp()
    indices = [i for i, v in enumerate(VIAGENS) if v.pontos[-1].ts >= desde]
    if not indices:
        sys.exit("Nenhuma viagem no período.")
    with Pool() as pool:
        linhas = [l for parte in pool.map(medir_viagens, [indices[k::24] for k in range(24)])
                  for l in parte]

    def acertou(l):
        return l[3] and abs(l[4]) / 60 <= acerto.TOLERANCIA_MIN

    def pct(ls):
        return f"{100 * sum(map(acertou, ls)) / len(ls):5.1f}%" if ls else "    -"

    print(f"{len(indices)} viagens, {len(linhas)} previsões, parâmetros {PARAMETROS or 'padrão'}")
    print(f"  geral {pct(linhas)}   destino certo "
          f"{100 * sum(l[3] for l in linhas) / len(linhas):.1f}%   "
          f"erro médio {statistics.mean(abs(l[4]) for l in linhas if l[3]) / 60:.1f} min")
    print(f"  sem Paquetá {pct([l for l in linhas if 'Paquetá' not in l[2]])}   "
          f"só Paquetá {pct([l for l in linhas if 'Paquetá' in l[2]])}")
    por_viagem = defaultdict(list)
    for l in linhas:
        por_viagem[l[0]].append(acertou(l))
    print(f"  média por viagem {100 * statistics.mean(sum(a) / len(a) for a in por_viagem.values()):.1f}%")
    for rota in sorted({l[2] for l in linhas}):
        sel = [l for l in linhas if l[2] == rota]
        print(f"  {rota[0]:>10} -> {rota[1]:<10} {pct(sel)}  ({len(sel)} previsões)")


if __name__ == "__main__":
    main()

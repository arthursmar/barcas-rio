"""Dados do relatório /relatorios/padroes: viagens e paradas calculadas do histórico.

O coletor chama gerar() de tempos em tempos e publica o resultado no Redis
(barcas:relatorio); a função api/relatorio.py da Vercel entrega ao site.
"""

import time
from datetime import datetime, timedelta, timezone

import barcas_rio_ais as base
import historico
import previsao

BRASILIA = timezone(timedelta(hours=-3))
MIN_DURACAO_MIN = 8        # como no CSV público: viagens mais curtas não são confiáveis
MAX_VELOCIDADE_NOS = 30
MIN_POSICOES = 4
ROMANOS = {"I", "II", "III", "IV", "V"}
PARADA_MIN, PARADA_MAX = 1, 60  # minutos; paradas maiores são noite/manutenção


def _data(ts):
    d = datetime.fromtimestamp(ts, BRASILIA)
    return d.strftime("%Y-%m-%d"), d.hour


def _velocidade_nos(pontos):
    if len(pontos) < 2 or pontos[-1].ts <= pontos[0].ts:
        return None
    m = sum(previsao.distancia((a.lat, a.lon), (b.lat, b.lon)) for a, b in zip(pontos, pontos[1:]))
    return round(m / (pontos[-1].ts - pontos[0].ts) / 0.514444, 1)


def gerar(posicoes, nomes):
    """posicoes: (mmsi, ts, lat, lon, sog, cog) em ordem de tempo.
    Devolve {"t": viagens, "p": paradas, "ate": ts}, no formato que a página lê:
    t = [barca, origem, destino, dia, hora, minutos, nós]; p = [estação, dia, hora, minutos]."""
    por_barca = {}
    for r in posicoes:
        por_barca.setdefault(r[0], []).append(historico.Ponto(r[1], r[2], r[3], r[4], r[5]))
    viagens, paradas, ate = [], [], 0
    for mmsi, pontos in por_barca.items():
        nome = nomes.get(mmsi)
        if not nome:
            continue
        nome = " ".join(w if w in ROMANOS else w.title() for w in nome.split())
        seg = previsao.Segmentador(mmsi)
        parada = None  # [estação, primeiro ts, último ts]
        for p in pontos:
            ate = max(ate, p.ts)
            v = seg.alimentar(p)
            t = seg.travessia
            if v and t and t.medida and frozenset({t.origem, t.destino}) not in previsao.REPOSICIONAMENTO:
                minutos = previsao.duracao(v) / 60
                nos = _velocidade_nos(v.pontos)
                if (minutos >= MIN_DURACAO_MIN and nos is not None and nos <= MAX_VELOCIDADE_NOS
                        and len(v.pontos) >= MIN_POSICOES):
                    dia, hora = _data(previsao.saida_de(v))
                    viagens.append([nome, t.origem, t.destino, dia, hora, round(minutos, 1), nos])
            est = previsao.parado_em(p)
            if parada and (est != parada[0] or p.ts - parada[2] > 15 * 60):
                _fechar(parada, nome, paradas)
                parada = None
            if est:
                parada = parada or [est, p.ts, p.ts]
                parada[2] = p.ts
        if parada:
            _fechar(parada, nome, paradas)
    viagens.sort(key=lambda r: (r[3], r[4]))
    return {"t": viagens, "p": paradas, "ate": ate or time.time()}


def _fechar(parada, nome, paradas):
    minutos = (parada[2] - parada[1]) / 60
    if PARADA_MIN <= minutos < PARADA_MAX:
        dia, hora = _data(parada[1])
        paradas.append([parada[0], dia, hora, round(minutos, 1)])

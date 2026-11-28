"""
Posição estimada de uma barca que parou de dar sinal.

Pega a última posição recebida, encaixa na linha de barca do OpenStreetMap
(rotas_osm.json) e avança por ela conforme a velocidade ou, quando há viagens
parecidas gravadas, conforme a previsão de chegada.

É uma suposição, não uma medição: a barca pode ter parado, desviado da linha ou
ido para outro lugar. Por isso a estimativa vence em SEM_SINAL_MAX_S.
"""

import json
import math
import statistics
import sys
from pathlib import Path

import barcas_rio_ais as base
import previsao

ARQUIVO = Path(__file__).with_name("rotas_osm.json")
SEM_SINAL_MIN_S = 90          # antes disso a última posição ainda vale
SEM_SINAL_MAX_S = 30 * 60     # depois disso não dá para supor nada
VELOCIDADE_MIN_NOS = 3        # mais devagar: parada ou manobrando
VELOCIDADE_SAINDO_NOS = 6     # dentro de uma estação, só conta quem já arrancou
DISTANCIA_MAX_LINHA_M = 1000
DIFERENCA_RUMO_MAX = 75
ROTAS_PARECIDAS_M = 100       # notas mais próximas que isto: destino em dúvida
CONVERGENCIA_M = 1000         # em quanto o desenho passa da posição real à linha
FOLGA_CHEGADA_M = 150


class Rota:
    def __init__(self, de, para, pontos):
        self.de, self.para = de, para
        self.pontos = [(float(a), float(b)) for a, b in pontos]
        self.ate = [0.0]  # metros desde o início até cada ponto
        for a, b in zip(self.pontos, self.pontos[1:]):
            self.ate.append(self.ate[-1] + previsao.distancia(a, b))
        self.comprimento = self.ate[-1]

    def projetar(self, lat, lon):
        """Ponto da linha mais perto: (distância_m, metros_desde_o_início, rumo da linha)."""
        mx, my = 111320 * math.cos(math.radians(lat)), 110540
        melhor = None
        for i, (a, b) in enumerate(zip(self.pontos, self.pontos[1:])):
            ax, ay = (a[1] - lon) * mx, (a[0] - lat) * my
            dx, dy = (b[1] - a[1]) * mx, (b[0] - a[0]) * my
            comp2 = dx * dx + dy * dy
            if comp2 == 0:
                continue
            f = max(0, min(1, -(ax * dx + ay * dy) / comp2))
            d = math.hypot(ax + f * dx, ay + f * dy)
            if melhor is None or d < melhor[0]:
                melhor = (d, self.ate[i] + f * (self.ate[i + 1] - self.ate[i]),
                          math.degrees(math.atan2(dx, dy)) % 360)
        return melhor

    def ponto(self, s):
        """(lat, lon) a s metros do início."""
        s = max(0, min(self.comprimento, s))
        for i in range(1, len(self.pontos)):
            if s <= self.ate[i] and self.ate[i] > self.ate[i - 1]:
                f = (s - self.ate[i - 1]) / (self.ate[i] - self.ate[i - 1])
                a, b = self.pontos[i - 1], self.pontos[i]
                return a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])
        return self.pontos[-1]

    def entre(self, s1, s2):
        """Pedaço da linha de s1 a s2 (em qualquer sentido)."""
        a, b = sorted((s1, s2))
        meio = [p for p, s in zip(self.pontos, self.ate) if a < s < b]
        pedaco = [self.ponto(a)] + meio + [self.ponto(b)]
        return pedaco if s1 <= s2 else pedaco[::-1]


def carregar(caminho=ARQUIVO):
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
        return [Rota(r["de"], r["para"], r["pontos"]) for r in dados["rotas"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"Aviso: sem as linhas das barcas ({e}); não haverá posição estimada.",
              file=sys.stderr)
        return []


def candidatas(rotas, p, origem, recentes, destino):
    """[(nota, rota, sentido, alvo, metros na linha)] compatíveis; menor nota é melhor."""
    saida = []
    for r in rotas:
        longe, s, rumo = r.projetar(p.lat, p.lon)
        if longe > DISTANCIA_MAX_LINHA_M:
            continue
        for sentido, partida, alvo in ((1, r.de, r.para), (-1, r.para, r.de)):
            desvio = previsao.diferenca_rumo(rumo if sentido == 1 else rumo + 180, p.cog)
            if desvio > DIFERENCA_RUMO_MAX or alvo == origem:
                continue
            if origem and not previsao.ligacao_possivel(origem, alvo):
                continue
            # Os pontos anteriores desempatam rotas que começam juntas.
            nota = statistics.mean(r.projetar(q.lat, q.lon)[0] for q in recentes) + 3 * desvio
            if origem and partida != origem:
                nota += 400
            if alvo == destino:
                nota -= 250
            saida.append((nota, r, sentido, alvo, s))
    return sorted(saida, key=lambda c: c[0])


def estimar(rotas, trecho, agora, origem=None, chegada=None):
    """Onde a barca deve estar agora, ou None se não há como supor.

    `trecho` são os pontos desde a última parada; `chegada` é o resultado de
    previsao.estimar para esse trecho, se houver.
    """
    p = trecho[-1]
    idade = agora - p.ts
    if not rotas or not SEM_SINAL_MIN_S <= idade <= SEM_SINAL_MAX_S:
        return None
    if p.sog is None or p.cog is None or p.sog < VELOCIDADE_MIN_NOS:
        return None
    if p.sog < VELOCIDADE_SAINDO_NOS and base.station_at(p.lat, p.lon):
        return None

    recentes = [q for q in trecho
                if p.ts - q.ts <= 900 and q.sog is not None and q.sog >= VELOCIDADE_MIN_NOS]
    navegando = chegada if chegada and chegada.get("situacao") == "navegando" else None
    opcoes = candidatas(rotas, p, origem, recentes, navegando and navegando["destino"])
    if not opcoes:
        return None
    nota, rota, sentido, alvo, s = opcoes[0]
    restante = rota.comprimento - s if sentido == 1 else s
    cruzeiro = [q.sog for q in recentes if q.sog >= 5]
    v = (statistics.median(cruzeiro) if cruzeiro else p.sog) * 0.514444

    # Para o mesmo destino, vale a hora mostrada em "Próximas chegadas".
    mesma = (navegando if navegando and navegando["destino"] == alvo
             and navegando["chegada"] > p.ts else None)
    duracao = mesma["chegada"] - p.ts if mesma else restante / v + previsao.MANOBRA_S
    if mesma and mesma["metodo"] == "histórico":
        metodo = "histórico"
        andado, minimo, maximo = (restante * min(1, idade / (duracao * k)) for k in (1, 1.25, 0.8))
    else:
        metodo = "velocidade"
        # Até a hora prevista de chegada, não a coloca em cima da estação.
        andado = min(v * idade, max(0, restante - FOLGA_CHEGADA_M))
        minimo, maximo = (min(restante, k * v * idade) for k in (0.75, 1.2))
    chegou = idade >= duracao
    if chegou:
        andado, minimo = restante, max(minimo, restante - FOLGA_CHEGADA_M)
        maximo = restante

    # A barca raramente está exatamente na linha: o desenho sai da posição real
    # e vai se aproximando dela.
    na_linha = rota.ponto(s)
    desvio = (p.lat - na_linha[0], p.lon - na_linha[1])

    def em(metros):
        lat, lon = rota.ponto(s + sentido * metros)
        peso = 0 if chegou and metros >= restante else max(0, 1 - metros / CONVERGENCIA_M)
        return lat + desvio[0] * peso, lon + desvio[1] * peso

    passos = max(1, int(andado // 150) + 1)
    caminho = [em(andado * i / passos) for i in range(passos + 1)]
    caminho[0] = (p.lat, p.lon)
    antes = em(max(0, andado - 60))
    rumo = previsao.rumo_entre(antes, caminho[-1]) if andado > 1 else p.cog

    arredondar = lambda pontos: [(round(a, 5), round(b, 5)) for a, b in pontos]
    return {
        "lat": round(caminho[-1][0], 5), "lon": round(caminho[-1][1], 5), "rumo": round(rumo),
        "destino": alvo,
        "outros_destinos": sorted({c[3] for c in opcoes[1:]
                                   if c[0] - nota <= ROTAS_PARECIDAS_M and c[3] != alvo}),
        "situacao": "chegada provável" if chegou else "a caminho",
        "metodo": metodo, "chegada": p.ts + duracao, "sem_sinal_s": int(idade),
        "caminho": arredondar(caminho),
        "faixa": arredondar(rota.entre(s + sentido * minimo, s + sentido * maximo)),
    }

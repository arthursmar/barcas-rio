#!/usr/bin/env python3
"""
Previsão de chegada das barcas.

Como funciona:
  1. Separa o histórico em viagens (parou numa estação -> parou em outra).
     Para o tempo de viagem basta a barca ter sido vista numa estação e depois em
     outra, mesmo com o sinal falhando: a hora da saída e a da chegada são
     projetadas a partir das posições vistas mais perto de cada uma. Essas
     travessias não têm traçado e não servem para comparar posições.
  2. Para uma barca em movimento, procura viagens passadas que passaram perto
     da posição atual, no mesmo rumo. O destino é o mais frequente entre elas.
     O tempo restante vem do que faltava para cada uma delas chegar (mediana
     ponderada: as mais recentes pesam mais), escalado pelo ritmo desta viagem
     nos últimos minutos em relação ao delas (viagens longas) e misturado com a
     velocidade atual e a distância que falta.
  3. Com menos de 3 viagens parecidas, usa distância / velocidade, que é bem
     menos confiável e aparece marcada assim.

Aqui se prevê a chegada de barca em movimento. As próximas partidas, com base
nos horários aprendidos, ficam em horarios.py.

Uso:
  python previsao.py            # viagens já registradas por rota
  python previsao.py --avaliar  # erro da previsão, testado contra o histórico
"""

import argparse
import functools
import math
import os
import statistics
import sys
import time
from collections import Counter, namedtuple
from datetime import datetime
from pathlib import Path

import barcas_rio_ais as base
import historico

Viagem = namedtuple("Viagem", "mmsi origem destino pontos")  # chegada = pontos[-1].ts
# Vista numa estação e depois em outra. medida: houve posição no caminho (sem
# nenhuma, só se sabe um tempo máximo).
Travessia = namedtuple("Travessia", "mmsi origem destino saida chegada medida")

ROTAS = [
    ("Praça XV", "Arariboia"), ("Praça XV", "Charitas"),
    ("Praça XV", "Cocotá"), ("Praça XV", "Paquetá"),
    ("Mangaratiba", "Abraão"), ("Angra dos Reis", "Abraão"),
]

# Estações ligadas a uma só outra: de lá a barca só vai para aquele lugar, e só
# de lá chega.
LIGACAO_UNICA = {"Cocotá": "Praça XV", "Paquetá": "Praça XV"}
# Sem saber de onde a barca saiu, uma estação de ligação única só é destino
# possível se a barca estiver a até esta distância da linha que leva a ela. E,
# se só houver linha desse tipo por perto, os destinos são as pontas dela.
DISTANCIA_MAX_LINHA_UNICA_M = 1000


# Viagens sem passageiros, só para levar a barca de uma estação a outra. Não são
# linha: ficam fora do histórico de viagens e nunca são destino previsto.
REPOSICIONAMENTO = {frozenset({"Charitas", "Arariboia"})}


# Barcas travadas numa linha (pedido do arthur em 09/12): a CHARITAS só faz
# Praça XV ↔ Cocotá, então só pode ir para a outra ponta dessa linha.
LINHA_FIXA = {"710102046": ("Praça XV", "Cocotá")}


def destinos_da_linha_fixa(mmsi, origem, destinos):
    pontas = LINHA_FIXA.get(mmsi)
    if not pontas:
        return destinos
    if origem in pontas:
        return {pontas[1] if origem == pontas[0] else pontas[0]}
    return set(pontas)


def ligacao_possivel(origem, destino):
    if frozenset({origem, destino}) in REPOSICIONAMENTO:
        return False
    return all((origem != e or destino == unica) and (destino != e or origem == unica)
               for e, unica in LIGACAO_UNICA.items())


# Divisão do histórico em viagens
INTERVALO_MAX_S = 900           # buraco maior que isso invalida a viagem
INTERVALO_MAX_CHEGADA_S = 240   # idem, logo antes da chegada (hora imprecisa)
# Em Paquetá o sinal chega de ~5 em 5 min (medido em 20/12 com o Open Waters: pausas
# de 300 a 350 s). Com 240 s, todas as chegadas lá eram descartadas: 2 viagens de
# ida contra 16 de volta. Acima de INTERVALO_MAX_CHEGADA_S a hora da chegada é
# projetada pela distância e velocidade, como nas travessias.
INTERVALO_MAX_CHEGADA_POR_ESTACAO_S = {"Paquetá": 420}
DURACAO_MAX_S = 3 * 3600
VELOCIDADE_MAX_MS = 30          # salto mais rápido que isso é erro de posição
# Travessia sem o caminho completo: acima deste tempo a barca pode ter parado em
# outro lugar ou ido e voltado sem ser vista.
VELOCIDADE_MINIMA_NOS = 6
# Viagem com o caminho inteiro gravado que levou mais que o tempo a esta velocidade
# média não é a linha: a barca andou por aí, esperou ou foi e voltou sem parar numa
# estação (21/12: viagens "Praça XV -> Arariboia" de 100 min, de barcas de
# Paquetá). Ficam fora do histórico e da medição, onde cada uma fazia ~75
# previsões erradas e puxava o acerto para baixo.
VELOCIDADE_MINIMA_VIAGEM_NOS = 8
FOLGA_TRAVESSIA_S = 600

# Comparação com viagens passadas
DISTANCIA_MAX_M = 300
DIFERENCA_RUMO_MAX = 60
MINIMO_VIAGENS = 3
VIAGENS_POR_ROTA = 60           # só as mais recentes
VIAGENS_AVALIADAS = 200         # --avaliar testa as mais recentes
DIAS_DE_HISTORICO = 90

# Estimativa pela velocidade e pela distância que falta. São suposições, não
# medições.
FATOR_DESVIO = 1.15
VELOCIDADE_PADRAO_NOS = 10
MANOBRA_S = 120
# Com viagens parecidas gravadas, quanto a velocidade pesa no horário de chegada
# (o resto vem do tempo que elas levaram).
# 0,5 testado em 06/12/2026 contra 948 previsões: acerto de 73,6% para 75,4%
# sozinho (0,8 dava peso demais à velocidade de quem ainda está saindo).
PESO_VELOCIDADE = 0.5
# Ritmo da própria viagem: a barca está mais lenta ou mais rápida que as viagens
# parecidas no mesmo trecho? Para cada viagem parecida, compara o tempo que ela levou
# entre onde a barca estava há RITMO_JANELAS_S e onde está agora com o tempo que esta
# levou, e escala o tempo que faltava a ela por esse fator (média das janelas, entre
# 0,5 e 2). PESO_RITMO é o expoente: 0 desliga, 1 aplica o fator inteiro. Medido em
# 22/12/2026 (Paquetá, onde o tempo varia 8 min de uma viagem para outra): 54% -> 60%
# de acerto fora da amostra.
RITMO_JANELAS_S = (300, 600, 900)
PESO_RITMO = 1.0
# Só vale em viagens longas (Paquetá, Cocotá): nas de 17 a 25 min o ritmo de 5 a 15
# min atrás é ruído (Arariboia 87,8% -> 86,0%, Charitas 83,6% -> 78,8% com ele).
RITMO_DURACAO_MIN_S = 1800
# As viagens parecidas pesam pela idade: a mais recente vale 1 e o peso cai à metade
# a cada RECENCIA_VIAGENS viagens (0 = todas iguais). PESO_PROPRIA: quanto vale a
# viagem da própria barca frente às das outras.
RECENCIA_VIAGENS = 8
PESO_PROPRIA = 1.0
# Abaixo disto a velocidade atual não vale para o resto da viagem: a barca ainda
# está saindo ou manobrando. A conta usa este piso.
VELOCIDADE_PISO_NOS = 9
# Exceção: barca cuja velocidade típica navegando (mediana nas próprias viagens)
# fica abaixo do piso, como a Charitas e a Ingá II (8,5 nós). Para ela o piso é
# essa velocidade típica. Precisa de ao menos esta quantidade de posições.
PISO_POSICOES_MINIMAS = 15

# Correção do viés: a previsão desconta o erro mediano que já cometeu na mesma
# rota, com o mesmo tempo restante (faixas de 5 min), se houver casos bastantes.
VIES_MINIMO_CASOS = 10
VIES_FAIXA_S = 300
VIES_FAIXAS = 5
VIES_VIAGENS = 300   # só as viagens mais recentes entram na conta
VIES_CASOS_MAX = 200  # por rota e faixa, os mais recentes

# Destino aprendido: na saída, as rotas dividem o mesmo caminho (Praça XV para
# Arariboia ou Charitas), e só a posição não diz para onde a barca vai. O voto
# das viagens parecidas é multiplicado pela chance de cada destino dada a
# estação de onde a barca veio na viagem anterior, a barca e a hora da saída,
# contadas nas viagens passadas. 0 desliga.
PESO_DESTINO_APRENDIDO = 2.0
DESTINO_VIAGEM_ANTERIOR_S = 3 * 3600  # a viagem anterior conta se acabou até 3 h antes
DESTINO_FAIXA_HORAS = 3
DESTINO_MINIMO_VIAGENS = 10           # da mesma origem, para usar o aprendido

# Faixa de horário mostrada: do quantil FAIXA_QUANTIL ao 1 - FAIXA_QUANTIL dos
# tempos das viagens parecidas.
FAIXA_QUANTIL = 0.2

# O que aprender.py ajusta sozinho todo dia, com os valores que pode testar. A
# exceção das barcas lentas (piso pela própria velocidade) fica fixa.
AJUSTAVEIS = {
    "PESO_VELOCIDADE": (0.15, 0.3, 0.5, 0.7),
    "PESO_RITMO": (0, 0.5, 1.0),
    "VELOCIDADE_PISO_NOS": (8, 9, 10),
    "PESO_DESTINO_APRENDIDO": (0, 1, 2, 4),
    "FAIXA_QUANTIL": (0.2, 0.15, 0.1, 0.05),
}


def parametros():
    return {nome: globals()[nome] for nome in AJUSTAVEIS}


def aplicar_parametros(valores):
    """Troca os ajustáveis (só os conhecidos, dentro dos limites testados) e
    esquece o que foi calculado com os antigos. Devolve os que mudaram."""
    mudou = {}
    for nome, valor in (valores or {}).items():
        opcoes = AJUSTAVEIS.get(nome)
        if not opcoes or not isinstance(valor, (int, float)) \
                or not min(opcoes) <= valor <= max(opcoes):
            continue
        if globals()[nome] != valor:
            globals()[nome] = valor
            mudou[nome] = valor
    if mudou:
        _ERROS_POR_VIAGEM.clear()
        _VIES_CACHE[:] = [None, None]
    return mudou


POSICAO_VELHA_S = 600

# Trecho final em que as barcas reduzem muito antes de atracar:
# destino -> (metros de caminho, nós). Medido nas posições gravadas até 01/12/2026.
APROXIMACAO_LENTA = {"Charitas": (2000, 7.0)}


def parado_em(p):
    """Estação onde a embarcação está parada, ou None."""
    if p.sog is None or p.sog >= base.STOPPED_MAX_KN:
        return None
    return base.station_at(p.lat, p.lon)


def distancia(a, b):
    return base.haversine_m(a[0], a[1], b[0], b[1])


def rumo_entre(a, b):
    dx = (b[1] - a[1]) * math.cos(math.radians(a[0]))
    return math.degrees(math.atan2(dx, b[0] - a[0])) % 360


def diferenca_rumo(a, b):
    return abs((a - b + 180) % 360 - 180)


def partida(pontos):
    """Instante da saída: o último ponto parado, sem recuar mais de 30 s."""
    return max(pontos[0].ts, pontos[1].ts - 30) if len(pontos) > 1 else pontos[0].ts


def saida_de(v):
    return v.saida if isinstance(v, Travessia) else partida(v.pontos)


def chegada_de(v):
    return v.chegada if isinstance(v, Travessia) else v.pontos[-1].ts


def duracao(v):
    return chegada_de(v) - saida_de(v)


def velocidade_ms(pontos):
    rapidos = [p.sog for p in pontos if p.sog is not None and p.sog >= 5]
    return (statistics.median(rapidos) if rapidos else VELOCIDADE_PADRAO_NOS) * 0.514444


def tempo_ate(estacao, p, velocidade):
    """Segundos entre a estação e o ponto p, com metade da manobra."""
    return distancia((p.lat, p.lon), base.STATIONS[estacao]) / velocidade + MANOBRA_S / 2


def saida_projetada(origem, parada, saindo, velocidade):
    """Entre o último sinal parado e o primeiro navegando, a hora provável da saída."""
    return min(saindo.ts, max(parada.ts, saindo.ts - tempo_ate(origem, saindo, velocidade)))


def chegada_projetada(destino, ultimo, parada, velocidade):
    """Entre o último sinal navegando e o primeiro parado, a hora provável da chegada."""
    return max(ultimo.ts, min(parada.ts, ultimo.ts + tempo_ate(destino, ultimo, velocidade)))


def tempo_maximo(origem, destino, nos=VELOCIDADE_MINIMA_NOS):
    metros = distancia(base.STATIONS[origem], base.STATIONS[destino]) * FATOR_DESVIO
    return min(DURACAO_MAX_S, metros / (nos * 0.514444) + FOLGA_TRAVESSIA_S)


def passagem_proxima(p, pontos):
    """Quando a viagem `pontos` passou mais perto de p, no mesmo rumo.

    Devolve (distância_m, instante) ou None.
    """
    mx = 111320 * math.cos(math.radians(p.lat))
    my = 110540
    comparar_rumo = p.cog is not None and p.sog is not None and p.sog >= 3
    melhor = None
    for a, b in zip(pontos, pontos[1:]):
        ax, ay = (a.lon - p.lon) * mx, (a.lat - p.lat) * my
        dx, dy = (b.lon - a.lon) * mx, (b.lat - a.lat) * my
        comp2 = dx * dx + dy * dy
        f = 0 if comp2 == 0 else max(0, min(1, -(ax * dx + ay * dy) / comp2))
        d = math.hypot(ax + f * dx, ay + f * dy)
        if d > DISTANCIA_MAX_M or (melhor and d >= melhor[0]):
            continue
        if comparar_rumo and comp2 >= 400:  # trechos < 20 m não definem rumo
            if diferenca_rumo(math.degrees(math.atan2(dx, dy)) % 360, p.cog) > DIFERENCA_RUMO_MAX:
                continue
        melhor = (d, a.ts + f * (b.ts - a.ts))
    return melhor


class Segmentador:
    """Acompanha uma embarcação e entrega cada viagem quando ela termina."""

    def __init__(self, mmsi):
        self.mmsi = mmsi
        self.origem = None   # última estação onde parou
        self.trecho = []     # pontos desde a última parada
        # Acompanhamento que resiste à falta de sinal, para medir o tempo de viagem.
        self.anterior = None  # último ponto recebido
        self.parada = None    # (estação, último ponto parado nela)
        self.caminho = []     # pontos navegando desde essa parada
        self.travessia = None  # concluída no último ponto

    def _acompanhar(self, p):
        ant, self.anterior, self.travessia = self.anterior, p, None
        if ant and distancia((ant.lat, ant.lon), (p.lat, p.lon)) > \
                500 + VELOCIDADE_MAX_MS * (p.ts - ant.ts):
            self.parada, self.caminho = None, []
        estacao = parado_em(p)
        if not estacao:
            if self.parada:
                self.caminho.append(p)
                if p.ts - self.parada[1].ts > DURACAO_MAX_S:
                    self.parada, self.caminho = None, []
            return
        parada, caminho = self.parada, self.caminho
        self.parada, self.caminho = (estacao, p), []
        if not parada or parada[0] == estacao:
            return
        origem, antes = parada
        rota = (origem, estacao)
        if ((rota not in ROTAS and rota[::-1] not in ROTAS)
                or p.ts - antes.ts > tempo_maximo(origem, estacao)):
            return
        saida, chegada = antes.ts, p.ts
        if caminho:
            v = velocidade_ms(caminho)
            saida = saida_projetada(origem, antes, caminho[0], v)
            chegada = chegada_projetada(estacao, caminho[-1], p, v)
        self.travessia = Travessia(self.mmsi, origem, estacao, saida, chegada, bool(caminho))

    def alimentar(self, p):
        self._acompanhar(p)
        if self.trecho:
            ant = self.trecho[-1]
            salto = distancia((ant.lat, ant.lon), (p.lat, p.lon))
            if (p.ts - ant.ts > INTERVALO_MAX_S
                    or salto > 500 + VELOCIDADE_MAX_MS * (p.ts - ant.ts)):
                self.origem, self.trecho = None, []
        estacao = parado_em(p)
        if not estacao:
            self.trecho.append(p)
            # Sem origem (começou no meio do caminho) só os últimos pontos interessam.
            if self.origem is None or p.ts - self.trecho[0].ts > DURACAO_MAX_S:
                self.origem, self.trecho = None, self.trecho[-30:]
            return None
        viagem = None
        # Ligação impossível indica uma parada que ficou sem sinal: não é viagem.
        limite = INTERVALO_MAX_CHEGADA_POR_ESTACAO_S.get(estacao, INTERVALO_MAX_CHEGADA_S)
        if (self.origem and estacao != self.origem
                and ligacao_possivel(self.origem, estacao)
                and p.ts - self.trecho[-1].ts <= limite):
            chegada = p
            if p.ts - self.trecho[-1].ts > INTERVALO_MAX_CHEGADA_S:
                ts = chegada_projetada(estacao, self.trecho[-1], p, velocidade_ms(self.trecho))
                chegada = p._replace(ts=ts)
            if chegada.ts - partida(self.trecho) <= tempo_maximo(
                    self.origem, estacao, VELOCIDADE_MINIMA_VIAGEM_NOS):
                viagem = Viagem(self.mmsi, self.origem, estacao, self.trecho + [chegada])
        self.origem, self.trecho = estacao, [p]
        return viagem


class Previsor:
    def __init__(self):
        self.barcos = {}   # mmsi -> Segmentador
        self.viagens = []        # com o caminho inteiro, para comparar posições
        self.vistas = []         # todas as travessias, para medir tempos
        self.cobertura = set()   # faixas de 15 min em que houve coleta
        self._cache = {}

    @classmethod
    def do_historico(cls, hist):
        previsor = cls()
        for mmsi, p in hist.ler(desde=time.time() - DIAS_DE_HISTORICO * 86400):
            previsor.alimentar(mmsi, p)
        previsor.viagens.sort(key=lambda v: v.pontos[-1].ts)
        previsor.vistas.sort(key=chegada_de)
        return previsor

    def travessias(self, barcas=None):
        return [t for t in self.vistas if barcas is None or t.mmsi in barcas]

    def alimentar(self, mmsi, p):
        self.cobertura.add(int(p.ts // 900))
        seg = self.barcos.get(mmsi)
        if seg is None:
            seg = self.barcos[mmsi] = Segmentador(mmsi)
        viagem = seg.alimentar(p)
        if viagem:
            self.viagens.append(viagem)
        if seg.travessia:
            self.vistas.append(seg.travessia)
        elif viagem:  # fora das rotas conhecidas, mas vista do começo ao fim
            self.vistas.append(Travessia(mmsi, viagem.origem, viagem.destino,
                                         saida_de(viagem), chegada_de(viagem), True))
        return viagem

    def prever(self, mmsi, barcas, agora=None, idade_max=POSICAO_VELHA_S):
        """Previsão para uma embarcação, treinada só com viagens de `barcas`."""
        seg = self.barcos.get(mmsi)
        if not seg or not seg.trecho:
            return None
        p = seg.trecho[-1]
        if (agora or time.time()) - p.ts > idade_max:
            return None
        chave = (p, len(self.viagens), len(barcas))
        if self._cache.get(mmsi, (None,))[0] != chave:
            viagens = [v for v in self.viagens if v.mmsi in barcas]
            self._cache[mmsi] = (chave, estimar(mmsi, seg.origem, seg.trecho, viagens))
        return self._cache[mmsi][1]


@functools.lru_cache(maxsize=None)
def linhas_osm():
    import estimativa  # ele importa este módulo: por isso a importação é aqui
    return estimativa.carregar()


def na_linha(estacao, outra, p):
    """A posição está junto da linha de barca entre as duas estações?"""
    return any({r.de, r.para} == {estacao, outra}
               and r.projetar(p.lat, p.lon)[0] <= DISTANCIA_MAX_LINHA_UNICA_M
               for r in linhas_osm())


def destinos_possiveis(origem, p, viagens):
    if origem:
        pares = ROTAS + [(v.origem, v.destino) for v in viagens]
        destinos = ({b for a, b in pares if a == origem}
                    | {a for a, b in ROTAS if b == origem})
        return {d for d in destinos if ligacao_possivel(origem, d)}
    # Origem desconhecida: na linha de uma estação de ligação única, longe das
    # outras linhas, a barca só pode estar indo para uma das duas pontas.
    perto = [{r.de, r.para} for r in linhas_osm()
             if r.projetar(p.lat, p.lon)[0] <= DISTANCIA_MAX_LINHA_UNICA_M]
    if perto and all(pontas & set(LIGACAO_UNICA) for pontas in perto):
        return set().union(*perto)
    # Senão, qualquer estação da mesma baía; a de ligação única só entra se a
    # barca estiver na linha que leva até ela.
    return {n for n, pos in base.STATIONS.items()
            if distancia((p.lat, p.lon), pos) < 40000
            and (n not in LIGACAO_UNICA or na_linha(n, LIGACAO_UNICA[n], p))}


def _chave_vies(origem, destino, segundos):
    return origem, destino, min(int(max(0, segundos) // VIES_FAIXA_S), VIES_FAIXAS - 1)


_ERROS_POR_VIAGEM = {}  # (mmsi, chegada) -> [(chave, erro em segundos)]
_VIES_CACHE = [None, None]


def tabela_de_vies(viagens):
    """{chave: erro mediano em segundos} das previsões já feitas nas viagens passadas.

    Cada viagem é refeita uma vez só, com as viagens que terminaram antes dela, e o
    resultado fica guardado. `viagens` deve estar em ordem de chegada.
    """
    if not viagens:
        return {}
    marca = (len(viagens), viagens[-1].pontos[-1].ts, viagens[0].pontos[-1].ts)
    if _VIES_CACHE[0] == marca:
        return _VIES_CACHE[1]
    recentes = viagens[-VIES_VIAGENS:]
    inicio = len(viagens) - len(recentes)
    casos = {}
    for i, v in enumerate(recentes, inicio):
        chave_v = (v.mmsi, v.pontos[-1].ts)
        erros = _ERROS_POR_VIAGEM.get(chave_v)
        if erros is None:
            anteriores = [a for a in viagens[:i] if a.pontos[-1].ts <= v.pontos[0].ts]
            erros = []
            for trecho in amostras(v):
                r = estimar(v.mmsi, v.origem, trecho, anteriores, corrigir=False)
                if r and r["situacao"] == "navegando" and r["destino"] == v.destino:
                    restante = r["chegada"] - trecho[-1].ts
                    erros.append((_chave_vies(v.origem, v.destino, restante),
                                  r["chegada"] - v.pontos[-1].ts))
            _ERROS_POR_VIAGEM[chave_v] = erros
        for chave, erro in erros:
            casos.setdefault(chave, []).append(erro)
    tabela = {k: statistics.median(l[-VIES_CASOS_MAX:]) for k, l in casos.items()
              if len(l) >= VIES_MINIMO_CASOS}
    _VIES_CACHE[:] = [marca, tabela]
    return tabela


def corrigir_vies(r, origem, viagens):
    """Desloca a chegada prevista (e a faixa) pelo erro típico já medido."""
    if not r or r["situacao"] != "navegando":
        return r
    agora = r["chegada"] - r["segundos"]
    desvio = tabela_de_vies(viagens).get(_chave_vies(origem, r["destino"], r["segundos"]))
    if not desvio:
        return r
    novo = max(MANOBRA_S / 2, r["segundos"] - desvio)
    ajuste = novo - r["segundos"]
    r = dict(r, chegada=agora + novo, segundos=novo, vies_s=-ajuste)
    for k in ("chegada_min", "chegada_max"):
        if r.get(k) is not None:
            r[k] = max(agora, r[k] + ajuste)
    return r


def _faixa_horaria(ts):
    return datetime.fromtimestamp(ts).hour // DESTINO_FAIXA_HORAS


_DESTINOS_CACHE = [None, None]


def tabela_de_destinos(viagens):
    """Contagens de destino por origem e por contexto (veio de, barca, hora).

    `viagens` deve estar em ordem de chegada."""
    if not viagens:
        return None
    marca = (len(viagens), viagens[-1].pontos[-1].ts, viagens[0].pontos[-1].ts)
    if _DESTINOS_CACHE[0] == marca:
        return _DESTINOS_CACHE[1]
    rotas = Counter()                       # (origem, destino)
    contexto = [Counter(), Counter(), Counter()]  # (origem, destino, valor)
    valores = [{}, {}, {}]                  # origem -> valores vistos
    ultima = {}
    for v in viagens:
        ant = ultima.get(v.mmsi)
        ultima[v.mmsi] = v
        saida = partida(v.pontos)
        veio = (ant.origem if ant and ant.destino == v.origem
                and saida - ant.pontos[-1].ts <= DESTINO_VIAGEM_ANTERIOR_S else None)
        rotas[v.origem, v.destino] += 1
        for i, x in enumerate((veio, v.mmsi, _faixa_horaria(saida))):
            contexto[i][v.origem, v.destino, x] += 1
            valores[i].setdefault(v.origem, set()).add(x)
    tabela = (rotas, contexto, valores)
    _DESTINOS_CACHE[:] = [marca, tabela]
    return tabela


def destino_aprendido(mmsi, origem, saida, destinos, viagens):
    """{destino: chance} pela viagem anterior, pela barca e pela hora, ou None."""
    tabela = tabela_de_destinos(viagens)
    if not tabela or not origem:
        return None
    rotas, contexto, valores = tabela
    n = {d: rotas[origem, d] for d in destinos}
    total = sum(n.values())
    if total < DESTINO_MINIMO_VIAGENS:
        return None
    veio = None
    for v in reversed(viagens):
        if v.mmsi == mmsi and v.pontos[-1].ts <= saida:
            if v.destino == origem and saida - v.pontos[-1].ts <= DESTINO_VIAGEM_ANTERIOR_S:
                veio = v.origem
            break
    chance = {}
    for d in destinos:
        c = (n[d] + 1) / (total + len(destinos))
        for i, x in enumerate((veio, mmsi, _faixa_horaria(saida))):
            vistos = len(valores[i].get(origem, ())) + 1
            c *= (contexto[i][origem, d, x] + 1) / (n[d] + vistos)
        chance[d] = c
    soma = sum(chance.values())
    return {d: c / soma for d, c in chance.items()}


def estimar(mmsi, origem, trecho, viagens, corrigir=True):
    if corrigir:
        return corrigir_vies(estimar(mmsi, origem, trecho, viagens, corrigir=False),
                             origem, viagens)
    p = trecho[-1]
    estacao = parado_em(p)
    if estacao:
        return {"situacao": "atracada", "estacao": estacao}
    destinos = destinos_da_linha_fixa(mmsi, origem, destinos_possiveis(origem, p, viagens))
    piso = piso_da_barca(mmsi, viagens)

    por_rota = Counter()
    parecidas = []  # (destino, segundos restantes, mmsi, peso)
    janelas = pontos_das_janelas(trecho) if PESO_RITMO else []
    for v in reversed(viagens):  # mais recentes primeiro
        if v.destino not in destinos or (origem and v.origem != origem):
            continue
        rota = (v.origem, v.destino)
        if por_rota[rota] >= VIAGENS_POR_ROTA:
            continue
        por_rota[rota] += 1
        perto = passagem_proxima(p, v.pontos)
        if perto:
            # Rotas dividem o começo do caminho: quem passou mais perto pesa mais.
            peso = 1 / (1 + (perto[0] / 50) ** 2)
            restante = v.pontos[-1].ts - perto[1]
            if janelas and v.pontos[-1].ts - partida(v.pontos) >= RITMO_DURACAO_MIN_S:
                restante *= fator_de_ritmo(janelas, perto[1], v.pontos)
            parecidas.append((v.destino, restante, v.mmsi, peso))

    if parecidas:
        pesos = Counter()
        for d, _, _, peso in parecidas:
            pesos[d] += peso
        if PESO_DESTINO_APRENDIDO and len(pesos) > 1:
            chance = destino_aprendido(mmsi, origem, partida(trecho), set(pesos), viagens)
            if chance:
                for d in pesos:
                    pesos[d] *= chance[d] ** PESO_DESTINO_APRENDIDO
        destino = pesos.most_common(1)[0][0]
        parte = pesos[destino] / sum(pesos.values())
        votos = sum(d == destino for d, *_ in parecidas)
        confianca = "alta" if parte >= 0.8 and votos >= MINIMO_VIAGENS else \
                    "média" if parte >= 0.5 else "baixa"
        # Se há destino possível sem nenhuma viagem gravada, não dá para descartá-lo.
        sem_dados = destinos - {rota[1] for rota in por_rota}
        if confianca == "alta" and sem_dados:
            confianca = "média"
        restantes = [(s, m) for d, s, m, _ in parecidas if d == destino]
        if len(restantes) >= MINIMO_VIAGENS:
            # As mais recentes e as da própria barca (velocidades diferentes) pesam mais.
            usar = sorted(s for s, _ in restantes)
            antigas = mediana_ponderada(
                [s for s, _ in restantes],
                [(PESO_PROPRIA if m == mmsi else 1.0)
                 * (0.5 ** (k / RECENCIA_VIAGENS) if RECENCIA_VIAGENS else 1.0)
                 for k, (_, m) in enumerate(restantes)])
            proprias = [m for _, m in restantes if m == mmsi]
            pela_velocidade = segundos_pela_velocidade(trecho, destino, piso)
            segundos = PESO_VELOCIDADE * pela_velocidade + (1 - PESO_VELOCIDADE) * antigas
            # A faixa mantém a largura vista no histórico, em torno do novo horário.
            ajuste = segundos - antigas
            minimo, maximo = (max(0, quantil(usar, q) + ajuste)
                              for q in (FAIXA_QUANTIL, 1 - FAIXA_QUANTIL))
            r = resultado(origem, destino, confianca, "histórico", p.ts,
                          segundos, minimo, maximo, len(usar))
            r["extras"] = {"antigas": antigas, "velocidade_s": pela_velocidade,
                           "proprias": len(proprias), "parte": parte}
            return r

    return estimar_por_distancia(origem, trecho, destinos, piso)


def mediana_ponderada(valores, pesos):
    ordem = sorted(range(len(valores)), key=valores.__getitem__)
    metade, acumulado = sum(pesos) / 2, 0.0
    for i in ordem:
        acumulado += pesos[i]
        if acumulado >= metade:
            return valores[i]
    return valores[ordem[-1]]


def pontos_das_janelas(trecho):
    """[(segundos, ponto)]: onde a barca estava há cada RITMO_JANELAS_S."""
    agora = trecho[-1].ts
    saida = []
    for janela in RITMO_JANELAS_S:
        antes = next((q for q in reversed(trecho) if q.ts <= agora - janela), None)
        if antes:
            saida.append((agora - antes.ts, antes))
    return saida


def fator_de_ritmo(janelas, passou_em, pontos):
    """Quanto esta barca está mais lenta (>1) ou mais rápida (<1) que a viagem
    `pontos`, no trecho percorrido nas janelas. Média geométrica, elevada a PESO_RITMO."""
    logs = []
    for segundos, antes in janelas:
        perto = passagem_proxima(antes, pontos)
        if perto and passou_em - perto[1] > 30:
            logs.append(math.log(min(2, max(0.5, segundos / (passou_em - perto[1])))))
    return math.exp(PESO_RITMO * sum(logs) / len(logs)) if logs else 1.0


def piso_da_barca(mmsi, viagens):
    """Velocidade mínima usada na conta para esta barca, em nós."""
    rapidos = [q.sog for v in viagens if v.mmsi == mmsi
               for q in v.pontos if q.sog is not None and q.sog >= 5]
    if len(rapidos) < PISO_POSICOES_MINIMAS:
        return VELOCIDADE_PISO_NOS
    return min(VELOCIDADE_PISO_NOS, statistics.median(rapidos))


def segundos_pela_velocidade(trecho, destino, piso=VELOCIDADE_PISO_NOS):
    """Tempo até o destino com a velocidade dos últimos minutos."""
    p = trecho[-1]
    recentes = [q.sog for q in trecho
                if p.ts - q.ts <= 180 and q.sog is not None and q.sog >= 5]
    nos = statistics.median(recentes) if recentes else VELOCIDADE_PADRAO_NOS
    nos = max(nos, piso)
    falta = distancia((p.lat, p.lon), base.STATIONS[destino]) * FATOR_DESVIO
    metros, nos_no_fim = APROXIMACAO_LENTA.get(destino, (0, nos))
    devagar = min(falta, metros)
    return ((falta - devagar) / (nos * 0.514444)
            + devagar / (min(nos, nos_no_fim) * 0.514444) + MANOBRA_S)


def estimar_por_distancia(origem, trecho, destinos, piso=VELOCIDADE_PISO_NOS):
    p = trecho[-1]
    if p.cog is None or p.sog is None or p.sog < 3 or not destinos:
        return None
    aqui = (p.lat, p.lon)
    desvio, destino = min(
        (diferenca_rumo(rumo_entre(aqui, base.STATIONS[d]), p.cog), d) for d in destinos)
    if desvio > 75:
        return None
    confianca = "média" if len(destinos) == 1 else "baixa"
    return resultado(origem, destino, confianca, "distância", p.ts,
                     segundos_pela_velocidade(trecho, destino, piso))


def quantil(ordenados, q):
    i = (len(ordenados) - 1) * q
    a, b = ordenados[math.floor(i)], ordenados[math.ceil(i)]
    return a + (b - a) * (i - math.floor(i))


def resultado(origem, destino, confianca, metodo, ts, segundos, minimo=None, maximo=None, n=0):
    return {
        "situacao": "navegando", "origem": origem, "destino": destino,
        "confianca": confianca, "metodo": metodo, "viagens": n,
        "chegada": ts + segundos,
        "segundos": segundos,
        "chegada_min": None if minimo is None else ts + minimo,
        "chegada_max": None if maximo is None else ts + maximo,
    }


def amostras(v, passo_s=60):
    """Os momentos da viagem v em que se confere a previsão (um por minuto)."""
    proximo = v.pontos[0].ts + passo_s
    for j, p in enumerate(v.pontos[:-1]):
        if p.ts < proximo or parado_em(p):
            continue
        proximo = p.ts + passo_s
        yield v.pontos[:j + 1]


def avaliar(viagens, passo_s=60):
    """Refaz cada viagem usando só as anteriores e mede o erro da previsão.

    Devolve {(origem, destino): {metodo: [(erro_s, destino_certo)]}}.
    """
    viagens = sorted(viagens, key=lambda v: v.pontos[-1].ts)
    erros = {}
    for i in range(max(0, len(viagens) - VIAGENS_AVALIADAS), len(viagens)):
        v, anteriores = viagens[i], viagens[:i]
        if sum((a.origem, a.destino) == (v.origem, v.destino) for a in anteriores) < MINIMO_VIAGENS:
            continue
        for trecho in amostras(v, passo_s):
            previsoes = (
                ("ferramenta", estimar(v.mmsi, v.origem, trecho, anteriores)),
                ("só distância", estimar_por_distancia(
                    v.origem, trecho, destinos_possiveis(v.origem, trecho[-1], anteriores))),
            )
            for metodo, r in previsoes:
                if r and r["situacao"] == "navegando":
                    erros.setdefault((v.origem, v.destino), {}).setdefault(metodo, []).append(
                        (r["chegada"] - v.pontos[-1].ts, r["destino"] == v.destino))
    return erros


def main():
    ap = argparse.ArgumentParser(description="Previsão de chegada das barcas")
    ap.add_argument("--avaliar", action="store_true", help="mede o erro contra o histórico")
    args = ap.parse_args()

    pasta = Path(__file__).resolve().parent
    arquivo = pasta / historico.ARQUIVO
    if not arquivo.exists():
        sys.exit("Ainda não há histórico. Deixe python painel.py rodando para gravar viagens.")

    os.chdir(pasta)  # para ler o barcas_mmsi.json ao lado dos scripts
    barcas = base.Tracker().barcas
    previsor = Previsor.do_historico(historico.Historico(arquivo))
    viagens = [v for v in previsor.viagens if v.mmsi in barcas]
    if not viagens:
        sys.exit("Nenhuma viagem completa registrada ainda.")

    if not args.avaliar:
        rotas = {}
        for v in viagens:
            rotas.setdefault((v.origem, v.destino), []).append(v)
        print(f"{len(viagens)} viagens registradas\n")
        for (a, b), lista in sorted(rotas.items()):
            duracao = statistics.median(v.pontos[-1].ts - v.pontos[0].ts for v in lista) / 60
            ultima = datetime.fromtimestamp(lista[-1].pontos[-1].ts)
            print(f"{a:>15} -> {b:<15} {len(lista):4} viagens  mediana {duracao:5.1f} min  "
                  f"última {ultima:%d/%m %H:%M}")
        return

    erros = avaliar(viagens)
    if not erros:
        sys.exit(f"Preciso de mais de {MINIMO_VIAGENS} viagens numa mesma rota para avaliar.")
    for (a, b), metodos in sorted(erros.items()):
        print(f"\n{a} -> {b}")
        for metodo, lista in metodos.items():
            certos = [abs(e) / 60 for e, ok in lista if ok]
            erro = f"{statistics.mean(certos):.1f} min" if certos else "-"
            print(f"  {metodo:<13} erro médio {erro:>9} (com destino certo)  "
                  f"destino certo em {100 * len(certos) / len(lista):.0f}%  "
                  f"({len(lista)} previsões)")


if __name__ == "__main__":
    main()

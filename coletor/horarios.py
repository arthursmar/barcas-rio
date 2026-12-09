#!/usr/bin/env python3
"""
Aprende, a partir do histórico, as rotas e os horários das barcas e prevê as
próximas partidas.

  Rotas:    traçado típico, distância e duração de cada travessia.
  Horários: em que horas costuma haver partida (dia útil, sábado, domingo),
            qual barca costuma fazê-la e quanto a travessia demora nesse horário.

Um horário só é aprendido depois de visto em pelo menos 3 dias do mesmo tipo.
Feriados não são reconhecidos: contam como o dia da semana em que caem.

Uso:
  python horarios.py            # rotas, horários e previsão para as próximas 2 h
  python horarios.py --avaliar  # acerto da previsão, testado contra o histórico
"""

import argparse
import math
import os
import statistics
import sys
from collections import Counter, namedtuple
from datetime import datetime, timedelta
from pathlib import Path

import barcas_rio_ais as base
import historico
import previsao

TIPOS_DIA = ("dia útil", "sábado", "domingo")

MINIMO_DIAS = 3
FREQUENCIA_MINIMA = 0.4    # fração dos dias observados em que a partida ocorreu
TOLERANCIA_MIN = 8         # partida até 8 min do usual conta como o mesmo horário
SEPARACAO_MIN = 7          # distância mínima entre dois horários da mesma rota
SUAVIZACAO_MIN = 2.5
PESO_POR_VEZ = 0.9         # ocorrências recentes pesam mais na escolha da barca
PONTOS_TRACADO = 40

# Horários fixos (pedido do arthur em 09/12): a linha do Cocotá tem poucas
# viagens, então fica travada nos horários vistos de 27/11 a 09/12 (a CHARITAS
# vai e volta 3 vezes por dia útil). O Anexo I do edital lista Praça XV→Cocotá
# 17:30, 18:40, 19:50 e Cocotá→Praça XV 07:00, 08:00, 09:20, mas a operação
# alterna os sentidos: 08:00 e 18:40 saem da outra ponta. Um horário aprendido
# perto destes (até TOLERANCIA_MIN) vale no lugar do fixo.
GRADE_FIXA = {
    ("dia útil", "Cocotá", "Praça XV"): ["07:05", "09:25", "18:40"],
    ("dia útil", "Praça XV", "Cocotá"): ["08:05", "17:35", "19:55"],
}
BARCA_FIXA = "710102046"         # CHARITAS, travada nessa linha (previsao.LINHA_FIXA)
DURACAO_FIXA_S = 55 * 60         # travessia do edital, se não houver viagem gravada

# faixa de 15 min: usada para saber se o coletor estava ligado naquela hora
FAIXA_S = 900

Horario = namedtuple("Horario", "tipo origem destino minuto dias dias_observados "
                                "barca barca_dias barcas duracao duracao_min duracao_max")


def tipo_do_dia(dia):
    return TIPOS_DIA[max(0, dia.weekday() - 4)]


partida = previsao.partida
saida_de, chegada_de, duracao = previsao.saida_de, previsao.chegada_de, previsao.duracao


def duracoes_de(viagens):
    """Tempos de viagem em ordem; sem posição no caminho, só se não houver outro."""
    medidas = [v for v in viagens if getattr(v, "medida", True)] or viagens
    return sorted(map(duracao, medidas))


def momento(ts):
    """(data local, minuto do dia)."""
    d = datetime.fromtimestamp(ts)
    return d.date(), d.hour * 60 + d.minute + d.second / 60


def instante(dia, minuto):
    return (datetime(dia.year, dia.month, dia.day) + timedelta(minutes=minuto)).timestamp()


def hhmm(minuto):
    m = int(round(minuto)) % 1440
    return f"{m // 60:02}:{m % 60:02}"


# --- rotas -----------------------------------------------------------------

def reamostrar(pontos, n=PONTOS_TRACADO):
    """n pontos igualmente espaçados ao longo do caminho, e o comprimento em metros."""
    acumulado = [0.0]
    for a, b in zip(pontos, pontos[1:]):
        acumulado.append(acumulado[-1] + previsao.distancia((a.lat, a.lon), (b.lat, b.lon)))
    total, saida, j = acumulado[-1], [], 0
    for i in range(n):
        alvo = total * i / (n - 1)
        while j < len(pontos) - 2 and acumulado[j + 1] < alvo:
            j += 1
        a, b = pontos[j], pontos[j + 1]
        trecho = acumulado[j + 1] - acumulado[j]
        f = 0 if trecho == 0 else min(1, max(0, (alvo - acumulado[j]) / trecho))
        saida.append((a.lat + f * (b.lat - a.lat), a.lon + f * (b.lon - a.lon)))
    return saida, total


def por_rota(viagens):
    grupos = {}
    for v in viagens:
        grupos.setdefault((v.origem, v.destino), []).append(v)
    return grupos


def aprender_rotas(viagens, tempos=None):
    """`viagens` desenham o traçado; `tempos` (por padrão as mesmas) medem a duração."""
    completas, grupos = por_rota(viagens), por_rota(viagens if tempos is None else tempos)
    rotas = {}
    for rota, todas in grupos.items():
        lista = completas.get(rota, [])[-previsao.VIAGENS_POR_ROTA:]
        amostras = [reamostrar(v.pontos) for v in lista]
        recentes = todas[-previsao.VIAGENS_POR_ROTA:]
        duracoes = duracoes_de(recentes)
        ultima = ([v for v in recentes if getattr(v, "medida", True)] or recentes)[-1]
        rotas[rota] = {
            "viagens": len(todas),
            "ultima": chegada_de(ultima),
            "ultima_duracao": duracao(ultima),
            # mediana ponto a ponto: ignora desvios ocasionais
            "tracado": [(round(statistics.median(a[i][0] for a, _ in amostras), 5),
                         round(statistics.median(a[i][1] for a, _ in amostras), 5))
                        for i in range(PONTOS_TRACADO)] if amostras else [],
            "km": statistics.median(total for _, total in amostras) / 1000 if amostras else None,
            "duracao": statistics.median(duracoes),
            "duracao_min": previsao.quantil(duracoes, 0.2),
            "duracao_max": previsao.quantil(duracoes, 0.8),
        }
    return rotas


def paradas_fora_das_estacoes(posicoes, barcas, minimo=20):
    """Lugares onde as barcas param muito, longe de qualquer estação conhecida.

    Pode ser estaleiro ou fundeio, ou uma estação com coordenada errada.
    """
    celulas = {}
    for mmsi, p in posicoes:
        if (mmsi in barcas and p.sog is not None and p.sog < 0.5
                and not base.station_at(p.lat, p.lon)):
            celulas.setdefault((round(p.lat, 3), round(p.lon, 3)), []).append(mmsi)
    saida = []
    for (lat, lon), lista in celulas.items():
        if len(lista) >= minimo:
            d, estacao = min((previsao.distancia((lat, lon), pos), n)
                             for n, pos in base.STATIONS.items())
            saida.append((len(lista), lat, lon, estacao, d))
    return sorted(saida, reverse=True)


# --- horários --------------------------------------------------------------

def picos(minutos):
    """Horas do dia em que as partidas se concentram."""
    densidade = Counter()
    alcance = int(3 * SUAVIZACAO_MIN)
    for m in minutos:
        for x in range(int(m) - alcance, int(m) + alcance + 2):
            densidade[x] += math.exp(-0.5 * ((x - m) / SUAVIZACAO_MIN) ** 2)
    maximos = [(x, v) for x, v in densidade.items()
               if v >= densidade.get(x - 1, 0) and v >= densidade.get(x + 1, 0)]
    escolhidos = []
    for x, _ in sorted(maximos, key=lambda i: (-i[1], i[0])):
        if all(abs(x - e) >= SEPARACAO_MIN for e in escolhidos):
            escolhidos.append(x)
    return sorted(escolhidos)


def aprender_grade(viagens, cobertura):
    """Lista de Horario. `cobertura` são as faixas de 15 min com coleta."""
    ligado = {}  # data -> minutos do dia com coleta
    for faixa in cobertura:
        dia, minuto = momento(faixa * FAIXA_S + FAIXA_S / 2)
        ligado.setdefault(dia, []).append(minuto)

    grupos = {}
    for v in viagens:
        dia, minuto = momento(saida_de(v))
        grupos.setdefault((tipo_do_dia(dia), v.origem, v.destino), []).append((minuto, dia, v))

    grade = []
    for (tipo, origem, destino), saidas in grupos.items():
        horas = picos([m for m, _, _ in saidas])
        vagas = {h: [] for h in horas}
        for s in saidas:
            perto = min(horas, key=lambda h: abs(h - s[0]))
            if abs(perto - s[0]) <= TOLERANCIA_MIN:
                vagas[perto].append(s)
        for lista in vagas.values():
            dias = {d for _, d, _ in lista}
            if len(dias) < MINIMO_DIAS:
                continue
            minuto = statistics.median(m for m, _, _ in lista)
            observados = {d for d, minutos in ligado.items() if tipo_do_dia(d) == tipo
                          and any(abs(m - minuto) <= 15 for m in minutos)} | dias
            if len(dias) / len(observados) < FREQUENCIA_MINIMA:
                continue
            pesos, vezes = Counter(), Counter()
            # Conta ocorrências, não dias corridos: no fim de semana há uma por
            # semana e a última não pode decidir sozinha.
            recentes = sorted(lista, key=lambda s: s[1], reverse=True)
            for idade, (_, _, v) in enumerate(recentes):
                pesos[v.mmsi] += PESO_POR_VEZ ** idade
                vezes[v.mmsi] += 1
            barca = pesos.most_common(1)[0][0]
            duracoes = duracoes_de([v for _, _, v in lista])
            grade.append(Horario(
                tipo, origem, destino, minuto, len(dias), len(observados),
                barca, vezes[barca], dict(vezes), statistics.median(duracoes),
                previsao.quantil(duracoes, 0.2), previsao.quantil(duracoes, 0.8)))
    grade += horarios_fixos(grade, viagens)
    return sorted(grade, key=lambda h: (TIPOS_DIA.index(h.tipo), h.minuto, h.origem))


def horarios_fixos(aprendidos, viagens):
    """Horario de GRADE_FIXA que não tenham um aprendido perto."""
    fixos = []
    for (tipo, origem, destino), horas in GRADE_FIXA.items():
        duracoes = duracoes_de([v for v in viagens
                                if (v.origem, v.destino) == (origem, destino)])
        if duracoes:
            meio, curta, longa = (statistics.median(duracoes), previsao.quantil(duracoes, 0.2),
                                  previsao.quantil(duracoes, 0.8))
        else:
            meio = curta = longa = DURACAO_FIXA_S
        for hora in horas:
            h, m = map(int, hora.split(":"))
            minuto = h * 60 + m
            if any((a.tipo, a.origem, a.destino) == (tipo, origem, destino)
                   and abs(a.minuto - minuto) <= TOLERANCIA_MIN for a in aprendidos):
                continue
            fixos.append(Horario(tipo, origem, destino, minuto, 0, 0, BARCA_FIXA, 0,
                                 {BARCA_FIXA: 0}, meio, curta, longa))
    return fixos


def saidas_registradas(previsor, barcas, desde):
    """(instante, origem, destino ou None) das partidas já vistas, inclusive em curso."""
    saidas = [(saida_de(v), v.origem, v.destino) for v in previsor.travessias(barcas)
              if v.chegada >= desde]
    for mmsi, seg in previsor.barcos.items():
        if mmsi in barcas and not seg.origem and seg.parada and seg.caminho:
            # Saiu e o sinal falhou depois: a partida continua valendo.
            (origem, antes), saindo = seg.parada, seg.caminho[0]
            quando = previsao.saida_projetada(origem, antes, saindo,
                                              previsao.velocidade_ms(seg.caminho))
            if quando >= desde:
                saidas.append((quando, origem, None))
        elif mmsi in barcas and seg.origem and len(seg.trecho) > 1:
            r = previsor.prever(mmsi, barcas, agora=seg.trecho[-1].ts)
            destino = r.get("destino") if r and r.get("confianca") != "baixa" else None
            saidas.append((partida(seg.trecho), seg.origem, destino))
    return saidas


def proximas_partidas(grade, saidas, agora, ouvindo_desde=None,
                      janela_min=120, atraso_max_min=15):
    """Partidas esperadas nas próximas horas e ainda não vistas.

    Horários que já passaram (até 15 min) só entram se a coleta estava ligada
    desde antes deles: sem isso não dá para saber se a barca saiu.
    """
    inicio = agora if ouvindo_desde is None else max(ouvindo_desde, agora - atraso_max_min * 60)
    hoje = datetime.fromtimestamp(agora).date()
    candidatos = []
    for dia in (hoje, hoje + timedelta(days=1)):
        for h in grade:
            if h.tipo == tipo_do_dia(dia):
                ts = instante(dia, h.minuto)
                if inicio <= ts <= agora + janela_min * 60:
                    candidatos.append((ts, h))

    # Cada partida vista ocupa um único horário: o mais próximo que combine.
    cumpridos = set()
    for quando, origem, destino in sorted(saidas, key=lambda s: s[0]):
        possiveis = [(abs(ts - quando), i) for i, (ts, h) in enumerate(candidatos)
                     if i not in cumpridos and h.origem == origem
                     and destino in (None, h.destino)
                     and abs(ts - quando) <= TOLERANCIA_MIN * 60]
        if possiveis:
            cumpridos.add(min(possiveis)[1])

    previstas = []
    for i, (ts, h) in enumerate(candidatos):
        if i in cumpridos:
            continue
        atraso = max(0, agora - ts)
        saida = ts + atraso  # se passou da hora, no mínimo sai agora
        previstas.append({
            "origem": h.origem, "destino": h.destino, "horario": ts,
            "atraso_s": atraso, "chegada": saida + h.duracao, "duracao_s": h.duracao,
            "barca": h.barca, "barca_dias": h.barca_dias,
            "dias": h.dias, "dias_observados": h.dias_observados,
            "fixo": h.dias == 0,  # da GRADE_FIXA, não aprendido
        })
    return sorted(previstas, key=lambda p: p["horario"])


def avaliar_grade(viagens, cobertura, cache=None, ultimos_dias=None):
    """Para cada dia, aprende só com os anteriores e compara com o que aconteceu.

    `cache` (um dicionário) evita refazer dias que não ganharam viagens novas.
    `ultimos_dias` limita a avaliação aos dias mais recentes.
    """
    por_dia = {}
    for v in viagens:
        por_dia.setdefault(momento(saida_de(v))[0], []).append(v)
    total = _placar_vazio()
    dias = sorted(por_dia)
    for dia in dias if ultimos_dias is None else dias[-ultimos_dias:]:
        chave = (dia, len(por_dia[dia]))
        r = cache.get(chave) if cache is not None else None
        if r is None:
            antes = [v for d, lista in por_dia.items() if d < dia for v in lista]
            r = _avaliar_dia(dia, por_dia[dia], antes, cobertura)
            if cache is not None:
                cache[chave] = r
        for campo, valor in r.items():
            total[campo] += valor
    return total


def _placar_vazio():
    return {"partidas": 0, "previstas": 0, "erro_min": [], "erro_duracao_min": [],
            "barca_certa": 0, "barca_mais_comum_certa": 0}


def _avaliar_dia(dia, viagens, antes, cobertura):
    r = _placar_vazio()
    grade = aprender_grade(antes, {f for f in cobertura if momento(f * FAIXA_S)[0] < dia})
    if not grade:
        return r
    usados = set()
    for v in sorted(viagens, key=saida_de):
        r["partidas"] += 1
        minuto = momento(saida_de(v))[1]
        perto = [(abs(h.minuto - minuto), i) for i, h in enumerate(grade)
                 if i not in usados and h.tipo == tipo_do_dia(dia)
                 and (h.origem, h.destino) == (v.origem, v.destino)
                 and abs(h.minuto - minuto) <= TOLERANCIA_MIN]
        if not perto:
            continue
        erro, i = min(perto)
        usados.add(i)
        h = grade[i]
        comum = Counter(a.mmsi for a in antes
                        if (a.origem, a.destino) == (v.origem, v.destino)).most_common(1)[0][0]
        r["previstas"] += 1
        r["erro_min"].append(erro)
        r["erro_duracao_min"].append(abs(h.duracao - duracao(v)) / 60)
        r["barca_certa"] += h.barca == v.mmsi
        r["barca_mais_comum_certa"] += comum == v.mmsi
    return r


# --- linha de comando ------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Rotas e horários aprendidos das barcas")
    ap.add_argument("--avaliar", action="store_true", help="mede o acerto contra o histórico")
    args = ap.parse_args()

    pasta = Path(__file__).resolve().parent
    os.chdir(pasta)
    if not Path(historico.ARQUIVO).exists():
        sys.exit("Ainda não há histórico. Deixe python painel.py rodando para coletar dados.")
    barcas = base.Tracker().barcas
    hist = historico.Historico()
    previsor = previsao.Previsor.do_historico(hist)
    viagens = previsor.travessias(barcas)
    nome = lambda m: barcas.get(m) or m

    if args.avaliar:
        r = avaliar_grade(viagens, previsor.cobertura)
        if not r["previstas"]:
            sys.exit(f"Ainda não dá para avaliar: são precisos mais de {MINIMO_DIAS} dias "
                     "do mesmo tipo com partidas nos mesmos horários.")
        n = r["previstas"]
        print(f"Partidas nos dias avaliados:   {r['partidas']}")
        print(f"Tinham horário aprendido:      {n} ({100 * n / r['partidas']:.0f}%)")
        print(f"Erro médio da hora de saída:   {statistics.mean(r['erro_min']):.1f} min")
        print(f"Erro médio da duração:         {statistics.mean(r['erro_duracao_min']):.1f} min")
        print(f"Barca certa:                   {100 * r['barca_certa'] / n:.0f}%")
        print(f"  (chutando a mais comum da rota: {100 * r['barca_mais_comum_certa'] / n:.0f}%)")
        return

    rotas = aprender_rotas([v for v in previsor.viagens if v.mmsi in barcas], viagens)
    if not rotas:
        print("Nenhuma travessia completa registrada ainda.")
    else:
        print("ROTAS APRENDIDAS")
        for (a, b), r in sorted(rotas.items()):
            print(f"  {a:>14} -> {b:<14} {r['viagens']:4} viagens  {r['km']:5.1f} km  "
                  f"{r['duracao'] / 60:5.1f} min (usual de {r['duracao_min'] / 60:.0f} "
                  f"a {r['duracao_max'] / 60:.0f})")

    agora = datetime.now().timestamp()
    grade = aprender_grade(viagens, previsor.cobertura)
    for tipo in TIPOS_DIA:
        do_tipo = [h for h in grade if h.tipo == tipo]
        if do_tipo:
            print(f"\nHORÁRIOS APRENDIDOS: {tipo}")
            for h in do_tipo:
                print(f"  {hhmm(h.minuto)}  {h.origem:>14} -> {h.destino:<14} "
                      f"visto em {h.dias}/{h.dias_observados} dias  "
                      f"{nome(h.barca)} ({h.barca_dias}x)  {h.duracao / 60:.0f} min")
    if not grade:
        print(f"\nNenhum horário aprendido: é preciso ver a mesma partida em "
              f"{MINIMO_DIAS} dias do mesmo tipo.")

    print(f"\nPREVISÃO ({datetime.now():%d/%m %H:%M})")
    em_curso = [(m, previsor.prever(m, barcas)) for m in previsor.barcos if m in barcas]
    em_curso = sorted([(r["chegada"], m, r) for m, r in em_curso
                       if r and r["situacao"] == "navegando"])
    for chegada, m, r in em_curso:
        print(f"  {nome(m):<16} chega em {r['destino']} às "
              f"{datetime.fromtimestamp(chegada):%H:%M}  ({r['metodo']}, confiança {r['confianca']})")
    partidas = proximas_partidas(grade, saidas_registradas(previsor, barcas, agora - 3600), agora)
    for p in partidas:
        atraso = f"  [{p['atraso_s'] / 60:.0f} min sem partida registrada]" \
            if p["atraso_s"] >= 180 else ""
        print(f"  {datetime.fromtimestamp(p['horario']):%H:%M} {p['origem']} -> {p['destino']}: "
              f"provável {nome(p['barca'])} ({p['barca_dias']} de {p['dias']} dias), chegada "
              f"{datetime.fromtimestamp(p['chegada']):%H:%M}{atraso}")
    if not em_curso and not partidas:
        print("  Nada a prever agora: nenhuma barca em movimento com dados recentes e nenhum "
              "horário aprendido nas próximas 2 horas.")

    fora = paradas_fora_das_estacoes(
        hist.ler(desde=agora - previsao.DIAS_DE_HISTORICO * 86400), barcas)
    if fora:
        print("\nPARADAS FREQUENTES FORA DAS ESTAÇÕES (estaleiro, fundeio ou coordenada errada)")
        for n, lat, lon, estacao, d in fora[:8]:
            print(f"  {lat:.3f},{lon:.3f}  {n} registros, a {d:.0f} m de {estacao}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Aprendizado diário da previsão de chegada.

Uma vez por dia o coletor roda este arquivo num processo à parte, com prioridade
baixa, sobre o histórico que ele mesmo mantém. Aqui:

  1. Mede o acerto das previsões das viagens das últimas 24 horas e das mais
     recentes (até VIAGENS_MEDIDAS), refazendo cada viagem só com as anteriores,
     com os parâmetros em uso. Acerto = destino certo e até 2 min de erro.
  2. Testa outros valores dos parâmetros ajustáveis (previsao.AJUSTAVEIS), um de
     cada vez, e fica com a combinação de maior acerto. Só troca os parâmetros se
     o acerto subir pelo menos GANHO_MINIMO_PP pontos e não cair no terço mais
     recente das viagens.
  3. Escolhe a faixa de horário mais estreita que contém a chegada real em pelo
     menos FAIXA_COBERTURA_ALVO das previsões.

O destino aprendido (viagem anterior, barca e hora) é recontado a cada viagem
nova, dentro de previsao.py; aqui só se ajusta quanto ele pesa.

Uso:
  python aprender.py --pasta DIR [--atuais '{"PESO_VELOCIDADE": 0.5}']
Escreve o resultado em JSON na saída padrão.
"""

import argparse
import json
import os
import sys
import time

import acerto
import barcas_rio_ais as base
import historico
import previsao

VIAGENS_MEDIDAS = 300
VIAGENS_MINIMAS = 60        # com menos, só mede: não ajusta
GANHO_MINIMO_PP = 0.5
FAIXA_COBERTURA_ALVO = 60   # % das chegadas dentro da faixa mostrada
RODADAS = 2


def carregar(pasta):
    os.chdir(pasta)  # barcas_mmsi.json e o histórico ficam lá
    barcas = base.Tracker().barcas
    p = previsao.Previsor.do_historico(historico.Historico(historico.ARQUIVO))
    return sorted((v for v in p.viagens if v.mmsi in barcas), key=lambda v: v.pontos[-1].ts)


def medir(viagens, ultimas=VIAGENS_MEDIDAS):
    """[(chegada, acertou, destino certo, chegada dentro da faixa ou None, (barca, origem, destino))]."""
    linhas = []
    for i in range(max(0, len(viagens) - ultimas), len(viagens)):
        v = viagens[i]
        anteriores = [a for a in viagens[:i] if a.pontos[-1].ts <= v.pontos[0].ts]
        chegada = v.pontos[-1].ts
        for trecho in previsao.amostras(v):
            r = previsao.estimar(v.mmsi, v.origem, trecho, anteriores)
            if not r or r["situacao"] != "navegando":
                continue
            certo = r["destino"] == v.destino
            erro = abs(r["chegada"] - chegada) / 60
            faixa = None
            if certo and r.get("chegada_min") is not None:
                faixa = r["chegada_min"] <= chegada <= r["chegada_max"]
            linhas.append((chegada, certo and erro <= acerto.TOLERANCIA_MIN, certo, faixa,
                           (v.mmsi, v.origem, v.destino)))
    return linhas


def _por_viagem(linhas):
    """Acerto médio das viagens: cada viagem vale o mesmo, curta ou longa.

    Uma viagem de Paquetá (60 min) gera ~3x mais previsões que uma de Arariboia
    (18 min) e, contada por previsão, puxa o número geral para si."""
    viagens = {}
    for chegada, acertou, *_, viagem in linhas:
        viagens.setdefault((chegada, viagem), []).append(acertou)
    if not viagens:
        return None
    return round(100 * sum(sum(a) / len(a) for a in viagens.values()) / len(viagens), 1)


def resumir(linhas):
    if not linhas:
        return None
    faixas = [f for _, _, _, f, _ in linhas if f is not None]
    sem_paqueta = [l for l in linhas if "Paquetá" not in l[4][1:]]
    return {
        "previsoes": len(linhas),
        "acerto_pct": round(100 * sum(l[1] for l in linhas) / len(linhas), 1),
        "destino_pct": round(100 * sum(l[2] for l in linhas) / len(linhas), 1),
        "faixa_pct": round(100 * sum(faixas) / len(faixas), 1) if faixas else None,
        "acerto_por_viagem_pct": _por_viagem(linhas),
        # Sem Paquetá, para comparar com os dias anteriores a 19/12.
        "acerto_sem_paqueta_pct": (round(100 * sum(l[1] for l in sem_paqueta) / len(sem_paqueta), 1)
                                   if sem_paqueta else None),
    }


def _avaliar(viagens, valores, guardados):
    chave = tuple(sorted(valores.items()))
    if chave not in guardados:
        previsao.aplicar_parametros(valores)
        guardados[chave] = medir(viagens)
    return guardados[chave]


def _acerto(linhas, desde=None):
    linhas = [l for l in linhas if desde is None or l[0] >= desde]
    return 100 * sum(l[1] for l in linhas) / len(linhas) if linhas else 0


def ajustar(viagens, atuais):
    """Busca, um parâmetro por vez, os valores de maior acerto. Devolve
    (escolhidos, linhas medidas com eles, linhas com os atuais)."""
    guardados = {}
    base_linhas = _avaliar(viagens, atuais, guardados)
    melhor, melhor_linhas = dict(atuais), base_linhas
    for _ in range(RODADAS):
        mudou = False
        for nome, opcoes in previsao.AJUSTAVEIS.items():
            if nome == "FAIXA_QUANTIL":
                continue  # não muda o acerto: escolhido à parte
            for valor in opcoes:
                teste = dict(melhor, **{nome: valor})
                linhas = _avaliar(viagens, teste, guardados)
                if _acerto(linhas) > _acerto(melhor_linhas) + 1e-9:
                    melhor, melhor_linhas, mudou = teste, linhas, True
        if not mudou:
            break

    # Só troca se o ganho for real e não piorar o período mais recente.
    if melhor != atuais:
        corte = sorted(l[0] for l in base_linhas)[2 * len(base_linhas) // 3]
        ganho = _acerto(melhor_linhas) - _acerto(base_linhas)
        if ganho < GANHO_MINIMO_PP or _acerto(melhor_linhas, corte) < _acerto(base_linhas, corte):
            melhor, melhor_linhas = dict(atuais), base_linhas

    # Faixa: a mais estreita que ainda cobre o alvo; se nenhuma cobre, a mais larga.
    opcoes = sorted(previsao.AJUSTAVEIS["FAIXA_QUANTIL"], reverse=True)  # estreita -> larga
    escolhida = opcoes[-1]
    for q in opcoes:
        linhas = _avaliar(viagens, dict(melhor, FAIXA_QUANTIL=q), guardados)
        cobertura = resumir(linhas)["faixa_pct"]
        if cobertura is not None and cobertura >= FAIXA_COBERTURA_ALVO:
            escolhida = q
            break
    melhor = dict(melhor, FAIXA_QUANTIL=escolhida)
    melhor_linhas = _avaliar(viagens, melhor, guardados)
    return melhor, melhor_linhas, base_linhas


def aprender(viagens, atuais, agora=None):
    agora = agora or time.time()
    atuais = dict(previsao.parametros(), **(atuais or {}))
    previsao.aplicar_parametros(atuais)
    atuais = previsao.parametros()
    saida = {"medido_em": agora, "viagens": len(viagens), "parametros_antes": atuais}
    if len(viagens) < VIAGENS_MINIMAS:
        linhas = medir(viagens)
        escolhidos, linhas_novas = atuais, linhas
    else:
        escolhidos, linhas_novas, linhas = ajustar(viagens, atuais)
    ontem = agora - 86400
    saida.update({
        "parametros": escolhidos,
        "mudou": {k: v for k, v in escolhidos.items() if atuais.get(k) != v},
        "antes": resumir(linhas),
        "depois": resumir(linhas_novas),
        "ultimas_24h": resumir([l for l in linhas if l[0] >= ontem]),
        "viagens_24h": sum(v.pontos[-1].ts >= ontem for v in viagens),
    })
    return saida


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pasta", required=True, help="pasta com o histórico e barcas_mmsi.json")
    ap.add_argument("--atuais", default="{}", help="parâmetros em uso, em JSON")
    ap.add_argument("--agora", type=float, help="instante de referência (para testes)")
    args = ap.parse_args()
    if args.agora:
        time.time = lambda: args.agora
    viagens = carregar(args.pasta)
    json.dump(aprender(viagens, json.loads(args.atuais), args.agora), sys.stdout,
              ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()

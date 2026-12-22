"""
Nível de acerto das previsões, medido nas viagens que já terminaram.

Para cada viagem, refaz as previsões de chegada que a ferramenta teria mostrado
no caminho (uma por minuto), usando só as viagens concluídas antes da partida,
e compara com a hora em que a barca de fato chegou.

Uma previsão conta como acerto se o destino estiver certo e o horário errar no
máximo TOLERANCIA_MIN minutos.
"""

import statistics

import horarios
import previsao

TOLERANCIA_MIN = 3
VIAGENS_MEDIDAS = 200  # só as mais recentes, para o número refletir o momento


def conferir(viagem, anteriores):
    """[(método, erro em segundos, destino certo, segundos que faltavam)] das previsões
    durante a viagem. Erro positivo: a chegada prevista ficou depois da real."""
    saida = []
    for trecho in previsao.amostras(viagem):
        r = previsao.estimar(viagem.mmsi, viagem.origem, trecho, anteriores)
        if r and r["situacao"] == "navegando":
            saida.append((r["metodo"], r["chegada"] - viagem.pontos[-1].ts,
                          r["destino"] == viagem.destino,
                          viagem.pontos[-1].ts - trecho[-1].ts))
    return saida


def resumir(previsoes):
    if not previsoes:
        return None
    certas = [abs(p[1]) / 60 for p in previsoes if p[2]]
    return {
        "previsoes": len(previsoes),
        "acerto_pct": 100 * sum(e <= TOLERANCIA_MIN for e in certas) / len(previsoes),
        "destino_pct": 100 * len(certas) / len(previsoes),
        "erro_min": sum(certas) / len(certas) if certas else None,
    }


class Placar:
    """Mede aos poucos, para não travar o painel."""

    def __init__(self):
        self.medidas = {}      # (mmsi, chegada) -> (rota, previsões)
        self._dias = {}        # cache por dia da avaliação de horários
        self._partidas = (None, None)
        self._chave = None
        self._resumo = None

    def atualizar(self, viagens, cobertura, por_vez=2, tempos=None):
        """`viagens` são as das barcas; `tempos`, todas as travessias delas.

        Devolve o resumo para o painel."""
        viagens = sorted(viagens, key=lambda v: v.pontos[-1].ts)
        tempos = viagens if tempos is None else tempos
        recentes = viagens[-VIAGENS_MEDIDAS:]
        chaves = {(v.mmsi, v.pontos[-1].ts): v for v in recentes}
        faltam = [k for k in chaves if k not in self.medidas]
        for k in faltam[:por_vez]:
            v = chaves[k]
            anteriores = [a for a in viagens if a.pontos[-1].ts <= v.pontos[0].ts]
            self.medidas[k] = ((v.origem, v.destino), conferir(v, anteriores))
        for k in [k for k in self.medidas if k not in chaves]:
            del self.medidas[k]

        pendentes = max(0, len(faltam) - por_vez)
        chave = (len(viagens), len(tempos), len(self.medidas), pendentes)
        if chave != self._chave:
            self._chave = chave
            self._resumo = self._montar(tempos, cobertura, pendentes)
        return self._resumo

    def _montar(self, viagens, cobertura, pendentes):
        todas, rotas = [], {}
        for rota, previsoes in self.medidas.values():
            todas += previsoes
            rotas.setdefault(rota, []).append(previsoes)
        por_rota = {}
        for (a, b), listas in rotas.items():
            r = resumir([p for lista in listas for p in lista])
            if r:
                por_rota[f"{a}>{b}"] = dict(r, viagens=sum(map(bool, listas)))

        return {
            "tolerancia_min": TOLERANCIA_MIN,
            "viagens": sum(bool(p) for _, p in self.medidas.values()),
            "pendentes": pendentes,
            "geral": resumir(todas),
            # Viagens de Paquetá (60 min, ~3x mais previsões) fora, para comparar
            # com os dias anteriores a 19/12.
            "sem_paqueta": resumir([p for rota, previsoes in self.medidas.values()
                                    if "Paquetá" not in rota for p in previsoes]),
            "historico": resumir([p for p in todas if p[0] == "histórico"]),
            "distancia": resumir([p for p in todas if p[0] == "distância"]),
            "rotas": por_rota,
            "partidas": self._medir_partidas(viagens, cobertura),
            "erros": self._resumir_erros(),
        }

    def _resumir_erros(self):
        """O que está errando, para a página /aprendizado: por tempo que faltava, por
        destino, por barca e por viagem, nas viagens medidas."""
        tol = TOLERANCIA_MIN

        def acertou(p):
            return p[2] and abs(p[1]) / 60 <= tol

        def grupo(previsoes):
            certas = [p for p in previsoes if p[2]]
            return {
                "previsoes": len(previsoes),
                "acerto_pct": round(100 * sum(map(acertou, previsoes)) / len(previsoes), 1),
                "destino_pct": round(100 * len(certas) / len(previsoes), 1),
                "erro_medio_min": (round(statistics.mean(abs(p[1]) for p in certas) / 60, 2)
                                   if certas else None),
                # Positivo: a previsão veio depois da chegada real.
                "vies_min": round(statistics.median(p[1] for p in certas) / 60, 2) if certas else None,
            }

        todas = [p for _, ps in self.medidas.values() for p in ps]
        if not todas:
            return None
        faixas = []
        limites = [(0, 5), (5, 10), (10, 20), (20, 40), (40, None)]
        for de, ate in limites:
            sel = [p for p in todas if p[3] >= de * 60 and (ate is None or p[3] < ate * 60)]
            if sel:
                faixas.append(dict(grupo(sel), de_min=de, ate_min=ate))
        erradas = [p for p in todas if not acertou(p)]
        destino_errado = {}
        por_barca, viagens = {}, []
        for (mmsi, chegada), (rota, ps) in self.medidas.items():
            if not ps:
                continue
            por_barca.setdefault(mmsi, []).extend(ps)
            for p in ps:
                if not p[2]:
                    k = f"{rota[0]}>{rota[1]}"
                    destino_errado[k] = destino_errado.get(k, 0) + 1
            certas = [abs(p[1]) / 60 for p in ps if p[2]]
            viagens.append({
                "mmsi": mmsi, "origem": rota[0], "destino": rota[1], "chegada": chegada,
                "previsoes": len(ps),
                "acerto_pct": round(100 * sum(map(acertou, ps)) / len(ps), 1),
                "destino_errado": sum(not p[2] for p in ps),
                "erro_max_min": round(max(certas), 1) if certas else None,
                "vies_min": (round(statistics.median(p[1] for p in ps if p[2]) / 60, 1)
                             if certas else None),
            })
        viagens.sort(key=lambda v: v["chegada"])
        piores = sorted((v for v in viagens if v["previsoes"] >= 3),
                        key=lambda v: (v["acerto_pct"], -v["previsoes"]))[:8]
        return {
            "geral": grupo(todas),
            "faixas": faixas,
            "adiantadas_pct": round(100 * sum(p[2] and p[1] < -tol * 60 for p in todas) / len(todas), 1),
            "atrasadas_pct": round(100 * sum(p[2] and p[1] > tol * 60 for p in todas) / len(todas), 1),
            "destino_errado": destino_errado,
            "por_barca": {m: grupo(ps) for m, ps in por_barca.items() if len(ps) >= 10},
            "piores_viagens": piores,
            "recentes": viagens[-40:],
        }

    def _medir_partidas(self, viagens, cobertura):
        if self._partidas[0] != len(viagens):
            h = horarios.avaliar_grade(viagens, cobertura, self._dias, ultimos_dias=14)
            n = h["previstas"]
            self._partidas = (len(viagens), None if not n else {
                "previstas": n,
                "barca_pct": 100 * h["barca_certa"] / n,
                "erro_min": sum(h["erro_min"]) / n,
                "cobertas_pct": 100 * n / h["partidas"],
            })
        return self._partidas[1]

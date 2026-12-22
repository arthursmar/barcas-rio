"""
Nível de acerto das previsões, medido nas viagens que já terminaram.

Para cada viagem, refaz as previsões de chegada que a ferramenta teria mostrado
no caminho (uma por minuto), usando só as viagens concluídas antes da partida,
e compara com a hora em que a barca de fato chegou.

Uma previsão conta como acerto se o destino estiver certo e o horário errar no
máximo TOLERANCIA_MIN minutos.
"""

import horarios
import previsao

TOLERANCIA_MIN = 3
VIAGENS_MEDIDAS = 200  # só as mais recentes, para o número refletir o momento


def conferir(viagem, anteriores):
    """[(método, erro em segundos, destino certo)] das previsões durante a viagem."""
    saida = []
    for trecho in previsao.amostras(viagem):
        r = previsao.estimar(viagem.mmsi, viagem.origem, trecho, anteriores)
        if r and r["situacao"] == "navegando":
            saida.append((r["metodo"], r["chegada"] - viagem.pontos[-1].ts,
                          r["destino"] == viagem.destino))
    return saida


def resumir(previsoes):
    if not previsoes:
        return None
    certas = [abs(e) / 60 for _, e, destino in previsoes if destino]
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

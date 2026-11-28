"""
Histórico de posições em SQLite (barcas_historico.db). É a matéria-prima da
previsão de chegada: quanto mais viagens gravadas, melhor a estimativa.
"""

import sqlite3
from collections import namedtuple

# ts: segundos desde 1970 (hora de recebimento); sog em nós; cog em graus.
# sog e cog são None quando o AIS não informa.
Ponto = namedtuple("Ponto", "ts lat lon sog cog")

ARQUIVO = "barcas_historico.db"
# Barco parado manda posições iguais o tempo todo: uma a cada 30 s basta.
INTERVALO_PARADO_S = 30


class Historico:
    def __init__(self, caminho=ARQUIVO):
        self.db = sqlite3.connect(str(caminho))
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS posicoes "
                        "(mmsi TEXT, ts REAL, lat REAL, lon REAL, sog REAL, cog REAL)")
        self.db.execute("CREATE INDEX IF NOT EXISTS por_barco ON posicoes (mmsi, ts)")
        self.db.commit()
        self._ultimo = {}
        self.ao_gravar = None  # chamado com (mmsi, ponto) para cada posição guardada

    def gravar(self, mmsi, p):
        ant = self._ultimo.get(mmsi)
        parado = p.sog is not None and p.sog < 1
        if (parado and ant and ant.sog is not None and ant.sog < 1
                and p.ts - ant.ts < INTERVALO_PARADO_S):
            return
        self._ultimo[mmsi] = p
        with self.db:
            self.db.execute("INSERT INTO posicoes VALUES (?,?,?,?,?,?)", (mmsi, *p))
        if self.ao_gravar:
            self.ao_gravar(mmsi, p)

    def ultimos(self, mmsi, limite):
        """Os pontos mais recentes de uma embarcação, do mais antigo ao mais novo."""
        consulta = ("SELECT ts, lat, lon, sog, cog FROM posicoes "
                    "WHERE mmsi = ? ORDER BY ts DESC LIMIT ?")
        return [Ponto(*r) for r in self.db.execute(consulta, (mmsi, limite))][::-1]

    def totais(self):
        """(posições gravadas, instante da primeira)."""
        return self.db.execute("SELECT COUNT(*), MIN(ts) FROM posicoes").fetchone()

    def ler(self, desde=0):
        """Gera (mmsi, Ponto) em ordem de embarcação e tempo."""
        consulta = ("SELECT mmsi, ts, lat, lon, sog, cog FROM posicoes "
                    "WHERE ts >= ? ORDER BY mmsi, ts")
        for mmsi, *resto in self.db.execute(consulta, (desde,)):
            yield mmsi, Ponto(*resto)

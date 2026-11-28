"""
Memória na nuvem, para o coletor rodar sem nenhum computador ligado.

Redis (Upstash, pela API REST): fila das posições ainda não enviadas ao banco,
resumo que o site lê e uma trava para só um coletor trabalhar por vez.
Postgres (Neon): histórico permanente, enviado algumas vezes por dia.

Nada é apagado da fila antes de o banco confirmar a gravação. Reenviar é seguro:
o banco ignora posições repetidas (mesmo MMSI e mesmo instante).
"""

import base64
import gzip
import json
import os
import signal
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import deque
from itertools import islice

FILA = "barcas:fila"
ESTADO = "barcas:estado"
TRAVA = "barcas:coletor"
ULTIMO_ENVIO = "barcas:ultimo_envio"
MMSI = "barcas:mmsi"
LOTE = 500                    # posições por comando
PENDENTES_MAX = 100_000       # em memória, se o Redis ficar fora do ar
REPETIR_ENVIO_S = 900         # depois de falha no banco

# Só renova ou solta a trava quem é o dono dela.
RENOVAR = ("if redis.call('get',KEYS[1])==ARGV[1] then "
           "return redis.call('expire',KEYS[1],ARGV[2]) else return 0 end")
SOLTAR = ("if redis.call('get',KEYS[1])==ARGV[1] then "
          "return redis.call('del',KEYS[1]) else return 0 end")


class ErroNuvem(Exception):
    pass


def avisar(texto):
    print(f"[nuvem] {texto}", flush=True)


class Redis:
    def __init__(self, url, token):
        self.url, self.token = url.rstrip("/"), token

    def __call__(self, *comando):
        pedido = urllib.request.Request(
            self.url, data=json.dumps(comando).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(pedido, timeout=15) as r:
                resposta = json.load(r)
        except urllib.error.HTTPError as e:
            raise ErroNuvem(f"o Redis respondeu {e.code}") from None
        except (OSError, ValueError) as e:
            raise ErroNuvem(f"Redis inacessível ({type(e).__name__})") from None
        if "error" in resposta:
            raise ErroNuvem(f"Redis: {str(resposta['error'])[:200]}")
        return resposta.get("result")


class Banco:
    """Cada operação abre e fecha a conexão, para o Neon poder adormecer."""

    def __init__(self, url):
        self.url = url

    def conectar(self):
        import psycopg  # só o coletor na nuvem precisa dele
        return psycopg.connect(self.url, connect_timeout=30)

    def _executar(self, acao):
        con = self.conectar()
        try:
            cursor = con.cursor()
            resultado = acao(cursor)
            con.commit()
            return resultado
        finally:
            con.close()  # sem commit, o banco desfaz

    def preparar(self):
        def acao(c):
            c.execute("CREATE TABLE IF NOT EXISTS posicoes ("
                      "mmsi text NOT NULL, ts double precision NOT NULL, "
                      "lat double precision NOT NULL, lon double precision NOT NULL, "
                      "sog double precision, cog double precision, PRIMARY KEY (mmsi, ts))")
            c.execute("CREATE TABLE IF NOT EXISTS barcas (mmsi text PRIMARY KEY, nome text)")
        self._executar(acao)

    def gravar(self, linhas):
        self._executar(lambda c: c.executemany(
            "INSERT INTO posicoes (mmsi, ts, lat, lon, sog, cog) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (mmsi, ts) DO NOTHING", linhas))

    def total(self):
        def acao(c):
            c.execute("SELECT COUNT(*) FROM posicoes")
            return c.fetchone()[0]
        return self._executar(acao)

    def ler(self, desde):
        def acao(c):
            c.execute("SELECT mmsi, ts, lat, lon, sog, cog FROM posicoes WHERE ts >= %s", (desde,))
            return [tuple(r) for r in c.fetchall()]
        return self._executar(acao)

    def barcas(self):
        def acao(c):
            c.execute("SELECT mmsi, nome FROM barcas")
            return dict(c.fetchall())
        return self._executar(acao)

    def gravar_barcas(self, barcas):
        self._executar(lambda c: c.executemany(
            "INSERT INTO barcas (mmsi, nome) VALUES (%s, %s) "
            "ON CONFLICT (mmsi) DO UPDATE SET nome = excluded.nome", list(barcas.items())))


def linha_valida(texto):
    try:
        mmsi, ts, lat, lon, sog, cog = json.loads(texto)
        numeros = (ts, lat, lon) + tuple(v for v in (sog, cog) if v is not None)
        if isinstance(mmsi, str) and all(isinstance(v, (int, float)) for v in numeros):
            return mmsi, ts, lat, lon, sog, cog
    except (ValueError, TypeError):
        pass
    return None


class Nuvem:
    def __init__(self, redis, banco, intervalo_s=20, envios_por_dia=4,
                 trava_s=90, fila_a_cada_s=60):
        self.redis, self.banco = redis, banco
        self.intervalo_s = intervalo_s
        self.entre_envios_s = 86400 / envios_por_dia
        self.trava_s = trava_s
        self.fila_a_cada_s = fila_a_cada_s
        self.id = uuid.uuid4().hex
        self.pendentes = deque(maxlen=PENDENTES_MAX)
        self._cadeado = threading.Lock()
        self.parar = threading.Event()
        self.painel = None            # definido quando o coletor estiver pronto
        self.barcas_novas = None      # lista de barcas a guardar

    # trava
    def pegar_trava(self):
        return self.redis("SET", TRAVA, self.id, "NX", "EX", self.trava_s) == "OK"

    def renovar_trava(self):
        """False só quando outro coletor é o dono."""
        return self.redis("EVAL", RENOVAR, 1, TRAVA, self.id, self.trava_s) == 1 or self.pegar_trava()

    def soltar_trava(self):
        self.redis("EVAL", SOLTAR, 1, TRAVA, self.id)

    # posições
    def enfileirar(self, mmsi, ponto):
        with self._cadeado:
            self.pendentes.append(json.dumps([mmsi, *ponto]))

    def descarregar(self):
        """Passa da memória para a fila do Redis."""
        while True:
            with self._cadeado:
                lote = list(islice(self.pendentes, LOTE))
            if not lote:
                return
            self.redis("RPUSH", FILA, *lote)
            with self._cadeado:
                for item in lote:
                    if self.pendentes and self.pendentes[0] is item:
                        self.pendentes.popleft()

    def enviar_ao_banco(self, entre_lotes=None):
        """Passa a fila do Redis para o banco. Devolve quantas posições enviou."""
        enviadas = 0
        while True:
            lote = self.redis("LRANGE", FILA, 0, LOTE - 1)
            if not lote:
                break
            linhas = [x for x in map(linha_valida, lote) if x]
            if linhas:
                self.banco.gravar(linhas)
            # Só agora, com o banco confirmado, sai da fila.
            self.redis("LTRIM", FILA, len(lote), -1)
            enviadas += len(linhas)
            if entre_lotes:
                entre_lotes()
            if len(lote) < LOTE:
                break
        self.redis("SET", ULTIMO_ENVIO, int(time.time()))
        return enviadas

    def publicar(self, resumo):
        self.redis("SET", ESTADO, base64.b64encode(gzip.compress(resumo, 6)).decode("ascii"))

    # partida
    def semear(self, arquivo):
        """Primeira vez: leva ao banco o histórico que veio junto no pacote."""
        if not os.path.exists(arquivo) or self.banco.total():
            return 0
        origem = sqlite3.connect(str(arquivo))
        try:
            linhas = origem.execute("SELECT mmsi, ts, lat, lon, sog, cog FROM posicoes").fetchall()
        finally:
            origem.close()
        # Numa só transação: ou entra tudo, ou tenta de novo na próxima partida.
        self.banco.gravar(linhas)
        return len(linhas)

    def ler_barcas(self):
        guardadas = dict(self.banco.barcas())
        texto = self.redis("GET", MMSI)
        if texto:
            guardadas.update(json.loads(texto))
        return guardadas

    def ler_historico(self, desde):
        """Banco + fila ainda não enviada, sem repetições, em ordem de tempo."""
        linhas = {(r[0], r[1]): r for r in self.banco.ler(desde)}
        inicio = 0
        while True:
            lote = self.redis("LRANGE", FILA, inicio, inicio + LOTE - 1)
            for r in filter(None, map(linha_valida, lote)):
                if r[1] >= desde:
                    linhas[(r[0], r[1])] = r
            if len(lote) < LOTE:
                return sorted(linhas.values(), key=lambda r: r[1])
            inicio += LOTE

    # rotina
    def rodar(self):
        """Roda numa thread própria até self.parar."""
        renovada = fila = publicado = time.monotonic()
        proximo_envio = None
        while not self.parar.wait(0.5):
            agora = time.monotonic()
            if agora - renovada >= self.trava_s / 3:
                try:
                    if not self.renovar_trava():
                        avisar("outro coletor assumiu; encerrando este")
                        self.parar.set()
                        os.kill(os.getpid(), signal.SIGTERM)
                        return
                    renovada = agora
                except ErroNuvem as e:
                    avisar(f"não renovei a trava: {e}")
                    renovada = agora - self.trava_s / 3 + min(5, self.trava_s / 6)
            if self.painel is None:
                continue
            if agora - publicado >= self.intervalo_s:
                publicado = agora
                self._tentar("publicar o resumo", lambda: self.publicar(self.painel.json))
            if agora - fila >= self.fila_a_cada_s:
                fila = agora
                self._tentar("gravar na fila", self.descarregar)
                if self.barcas_novas is not None:
                    novas = self.barcas_novas
                    if self._tentar("guardar a lista de barcas", lambda: self._guardar_barcas(novas)):
                        self.barcas_novas = None
            if proximo_envio is None:
                try:
                    ultimo = float(self.redis("GET", ULTIMO_ENVIO) or 0)
                    proximo_envio = agora + max(0, ultimo + self.entre_envios_s - time.time())
                except (ErroNuvem, ValueError):
                    pass
            elif agora >= proximo_envio:
                def enviar():
                    self.descarregar()
                    n = self.enviar_ao_banco(self.renovar_trava)
                    avisar(f"{n} posições enviadas ao banco")
                ok = self._tentar("enviar ao banco", enviar)
                proximo_envio = time.monotonic() + (self.entre_envios_s if ok else REPETIR_ENVIO_S)

    def _guardar_barcas(self, barcas):
        self.redis("SET", MMSI, json.dumps(barcas, ensure_ascii=False))
        self.banco.gravar_barcas(barcas)

    def _tentar(self, o_que, acao):
        try:
            acao()
            return True
        except Exception as e:  # uma falha de rede não pode parar o coletor
            detalhe = (str(e).splitlines() or [""])[0][:200]
            avisar(f"não consegui {o_que}: {type(e).__name__}: {detalhe}")
            return False

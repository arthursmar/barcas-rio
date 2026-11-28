"""Função da Vercel: entrega ao site o resumo que o coletor publicou no Redis."""

import base64
import gzip
import json
import os
import time
import urllib.request
from http.server import BaseHTTPRequestHandler


def variavel(*nomes):
    return next((os.environ[n].strip() for n in nomes if os.environ.get(n)), None)


def ler_resumo():
    url = variavel("UPSTASH_REDIS_REST_URL", "KV_REST_API_URL")
    # Para ler basta o token somente leitura, quando existir.
    token = variavel("UPSTASH_REDIS_REST_READ_ONLY_TOKEN", "KV_REST_API_READ_ONLY_TOKEN",
                     "UPSTASH_REDIS_REST_TOKEN", "KV_REST_API_TOKEN")
    pedido = urllib.request.Request(
        url.rstrip("/"), data=json.dumps(["GET", "barcas:estado"]).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(pedido, timeout=10) as r:
        valor = json.load(r).get("result")
    return json.loads(gzip.decompress(base64.b64decode(valor))) if valor else None


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            dados = ler_resumo()
        except Exception as e:  # o visitante não precisa ver o motivo
            print(f"estado: {type(e).__name__}")
            return self.responder(503, {"erro": "dados indisponíveis"}, "no-store")
        if dados is None:
            return self.responder(503, {"erro": "o coletor ainda não publicou dados"}, "no-store")
        dados["atraso_s"] = max(0, int(time.time() - dados["agora"]))
        # A mesma resposta serve a todos por alguns segundos: poupa o Redis.
        segundos = dados.get("publico", {}).get("intervalo_s", 20)  # o do coletor
        self.responder(200, dados, f"public, s-maxage={max(5, int(segundos))}")

    def responder(self, status, dados, cache):
        corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(corpo)

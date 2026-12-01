"""
Saídas sem sinal AIS: o site mostra onde a barca deve estar e quando deve chegar.

  Informadas:  quem tem a senha diz de onde ela saiu, a que horas e a que
               velocidade. A página fica no endereço do coletor, em /informar, e
               só existe quando SENHA_SAIDAS tem pelo menos 8 caracteres.
  Automáticas: nos dias úteis, nos horários de AUTO_HORARIOS, se nenhuma barca
               com sinal estiver em Cocotá nem fazendo a viagem de lá, supõe-se
               que a Gávea saiu.

São suposições, marcadas como tal: não entram no histórico nem no nível de acerto,
e somem assim que a barca der sinal ou algum tempo depois da chegada prevista.
"""

import hmac
import html
import json
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from urllib.parse import parse_qs

import barcas_rio_ais as base
import estimativa
import previsao

CHAVE = "barcas:saidas"      # no Redis, para sobreviver a reinícios do coletor
VALIDADE_S = 6 * 3600
SENHA_MIN = 8
CORPO_MAX = 2000             # bytes de um formulário
NOS_MIN, NOS_MAX = 3, 25
PASSADO_MAX_S = 2 * 3600     # saída informada com atraso
FUTURO_MAX_S = 3600          # ou com antecedência
APOS_CHEGADA_S = 600         # quanto tempo ainda aparece depois da chegada
SINAL_APOS_SAIDA_S = 120     # sinal AIS depois disto substitui a suposição
ERROS_MAX = 5                # senhas erradas seguidas...
BLOQUEIO_S = 600             # ...neste intervalo bloqueiam a página por esse tempo
NO_MS = 0.514444

# Saídas automáticas
AUTO_BARCA = "GAVEA"
AUTO_TRAJETO = "Cocotá>Praça XV"
AUTO_HORARIOS = ((7, 3), (8, 3), (9, 23))  # segunda a sexta; feriados não são reconhecidos
AUTO_NOS = (9.0, 9.7)      # velocidade da Gávea; também sugerida no formulário
# velocidade diferente em uma viagem só: "data hora da saída" -> nós
AUTO_AJUSTES = {"2026-12-01 08:03": (9.5, 9.9)}
AUTO_ANTES_S = 600       # barca vista em Cocotá desde 10 min antes da hora...
AUTO_DEPOIS_S = 1200     # ...até 20 min depois conta como barca presente
AUTO_DIFERENCA_S = 900   # barca no caminho que saiu até 15 min antes ou depois
AUTO_NA_LINHA_M = 400    # no caminho: perto da linha de Cocotá...
AUTO_MARGEM_M = 150      # ...e claramente mais perto dela que das outras
RECEPCAO_MAX_S = 300     # sem mensagens há mais tempo, não dá para dizer que não há barca


class Invalido(Exception):
    """Pedido recusado; a mensagem é mostrada a quem preencheu."""


def hora(ts):
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def instante(texto, agora):
    """"08:03" -> o instante com essa hora mais perto de agora (hora local)."""
    m = re.fullmatch(r"\s*(\d{1,2})[:h](\d{2})(?::\d{2})?\s*", texto or "")
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise Invalido("Informe o horário da saída, como 08:03.")
    hoje = datetime.fromtimestamp(agora).replace(
        hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0)
    ts = min(((hoje + timedelta(days=d)).timestamp() for d in (-1, 0, 1)),
             key=lambda t: abs(t - agora))
    if not -PASSADO_MAX_S <= ts - agora <= FUTURO_MAX_S:
        raise Invalido("O horário deve estar entre 2 horas atrás e 1 hora à frente.")
    return ts


def velocidade(texto):
    try:
        v = float((texto or "").strip().replace(",", "."))
    except ValueError:
        v = None
    if v is None or not NOS_MIN <= v <= NOS_MAX:
        raise Invalido(f"Informe a velocidade em nós, entre {NOS_MIN} e {NOS_MAX}.")
    return v


class Saidas:
    def __init__(self, senha, redis=None, url=None, relogio=time.time):
        self.senha = senha if senha and len(senha) >= SENHA_MIN else None
        self.redis, self.relogio = redis, relogio
        # Só um endereço https vira link no site.
        self.url = url.rstrip("/") + "/informar" if url and url.startswith("https://") else None
        self.rotas = {}  # "origem>destino" -> (linha, sentido)
        for r in estimativa.carregar():
            for origem, destino, sentido in ((r.de, r.para, 1), (r.para, r.de, -1)):
                if previsao.ligacao_possivel(origem, destino):
                    self.rotas[f"{origem}>{destino}"] = (r, sentido)
        self.barcas = None   # função que devolve {mmsi: nome}; None = ainda iniciando
        self.saidas = {}     # nome da barca -> saída
        self._erros = deque(maxlen=ERROS_MAX)
        self._cadeado = threading.RLock()

    @property
    def ativa(self):
        return self.senha is not None

    def iniciar(self, barcas):
        """O coletor está pronto: recupera as saídas guardadas e passa a atender."""
        if self.ativa and self.redis:
            try:
                guardadas = json.loads(self.redis("GET", CHAVE) or "[]")
                for s in guardadas:
                    if s["trajeto"] in self.rotas:
                        self.saidas[str(s["barca"])] = {
                            "barca": str(s["barca"]), "trajeto": s["trajeto"],
                            "saida": float(s["saida"]),
                            "nos": [float(s["nos"][0]), float(s["nos"][1])]}
            except Exception as e:  # sem isto o coletor funciona do mesmo jeito
                print(f"[saídas] não recuperei as saídas guardadas: {type(e).__name__}", flush=True)
        self.barcas = barcas

    # senha
    def conferir(self, senha):
        with self._cadeado:
            agora = self.relogio()
            if len(self._erros) == ERROS_MAX and agora - self._erros[-1] < BLOQUEIO_S:
                raise Invalido("Muitas senhas erradas. Tente de novo em alguns minutos.")
            if not (self.ativa and hmac.compare_digest(senha.encode("utf-8"),
                                                      self.senha.encode("utf-8"))):
                if self._erros and agora - self._erros[-1] >= BLOQUEIO_S:
                    self._erros.clear()
                self._erros.append(agora)
                raise Invalido("Senha incorreta.")
            self._erros.clear()

    # cálculo
    def horarios(self, s):
        """(chegada, mais cedo, mais tarde), contando a manobra."""
        linha = self.rotas[s["trajeto"]][0]
        lento, rapido = s["nos"]
        return tuple(s["saida"] + linha.comprimento / (v * NO_MS) + previsao.MANOBRA_S
                     for v in ((lento + rapido) / 2, rapido, lento))

    def situacao(self, s, agora):
        """(previsao, estimativa) no formato do resumo, para uma barca que já saiu."""
        linha, sentido = self.rotas[s["trajeto"]]
        origem, destino = s["trajeto"].split(">")
        lento, rapido = s["nos"]
        chegada, cedo, tarde = self.horarios(s)
        passou = agora - s["saida"]
        chegou = agora >= chegada
        total = linha.comprimento
        limite = total - estimativa.FOLGA_CHEGADA_M

        def metros(nos):
            return max(0, min(total, nos * NO_MS * passou))

        andado = total if chegou else min(metros((lento + rapido) / 2), limite)
        if lento == rapido:
            lento, rapido = lento * 0.95, rapido * 1.05
        minimo, maximo = (total - estimativa.FOLGA_CHEGADA_M, total) if chegou \
            else (metros(lento), metros(rapido))

        def na_linha(m):
            return m if sentido == 1 else total - m

        aqui = linha.ponto(na_linha(andado))
        de, ate = (andado - 60, andado) if andado >= 60 else (0, 60)
        rumo = previsao.rumo_entre(linha.ponto(na_linha(de)), linha.ponto(na_linha(ate)))
        arredondar = lambda pontos: [(round(a, 5), round(b, 5)) for a, b in pontos]
        comum = {"origem": origem, "destino": destino, "metodo": "informada",
                 "automatica": bool(s.get("automatica")),
                 "saida": s["saida"], "nos": s["nos"], "chegada": chegada}
        prevista = dict(comum, situacao="navegando", confianca="baixa", viagens=0,
                        chegada_min=cedo, chegada_max=tarde)
        posicao = dict(
            comum, lat=round(aqui[0], 5), lon=round(aqui[1], 5),
            rumo=round(rumo), outros_destinos=[],
            situacao="chegada provável" if chegou else "a caminho",
            sem_sinal_s=int(passou),
            caminho=arredondar(linha.entre(na_linha(0), na_linha(andado))),
            faixa=arredondar(linha.entre(na_linha(minimo), na_linha(maximo))))
        return prevista, posicao

    # saídas automáticas
    def horario_automatico(self, agora):
        """A saída automática que estaria em curso agora, ou None."""
        dia = datetime.fromtimestamp(agora)
        if dia.weekday() >= 5:
            return None
        for h, m in reversed(AUTO_HORARIOS):
            saida = dia.replace(hour=h, minute=m, second=0, microsecond=0).timestamp()
            if saida <= agora:
                nos = AUTO_AJUSTES.get(f"{dia:%Y-%m-%d} {h:02d}:{m:02d}", AUTO_NOS)
                s = {"barca": AUTO_BARCA, "trajeto": AUTO_TRAJETO, "saida": saida,
                     "nos": list(nos), "automatica": True}
                return s if agora <= self.horarios(s)[2] + APOS_CHEGADA_S else None
        return None

    def barca_em_cocota(self, saida, posicoes, barcas):
        """Alguma barca com sinal estava em Cocotá, ou fez a viagem de lá, nesse horário?"""
        linha, sentido = self.rotas[AUTO_TRAJETO]
        outras = [r for r, _ in self.rotas.values() if r is not linha]
        velocidade_ms = sum(AUTO_NOS) / 2 * NO_MS
        for mmsi, p in posicoes:
            if mmsi not in barcas or p.ts < saida - AUTO_ANTES_S:
                continue
            if base.station_at(p.lat, p.lon) == "Cocotá":
                if p.ts <= saida + AUTO_DEPOIS_S:
                    return True
                continue
            if p.sog is None or p.cog is None or p.sog < estimativa.VELOCIDADE_MIN_NOS:
                continue
            longe, metros, rumo = linha.projetar(p.lat, p.lon)
            if longe > AUTO_NA_LINHA_M:
                continue
            if sentido == -1:
                metros, rumo = linha.comprimento - metros, rumo + 180
            if previsao.diferenca_rumo(rumo, p.cog) > estimativa.DIFERENCA_RUMO_MAX:
                continue
            if abs(p.ts - metros / velocidade_ms - saida) > AUTO_DIFERENCA_S:
                continue
            if all(r.projetar(p.lat, p.lon)[0] >= longe + AUTO_MARGEM_M for r in outras):
                return True
        return False

    def automatica(self, dados, historico, informadas):
        """A saída suposta pelo horário, se nada indicar o contrário."""
        silencio = dados.get("ultima_mensagem_s")
        if historico is None or silencio is None or silencio > RECEPCAO_MAX_S:
            return None
        s = self.horario_automatico(dados["agora"])
        if not s:
            return None
        for outra in informadas.values():  # o que foi informado à mão vale mais
            diferenca = abs(outra["saida"] - s["saida"])
            if ((outra["barca"] == AUTO_BARCA and diferenca < 3600)
                    or (outra["trajeto"] == AUTO_TRAJETO and diferenca <= AUTO_DIFERENCA_S)):
                return None
        barcas = {e["mmsi"] for e in dados["embarcacoes"] if e["barca"]}
        posicoes = historico.ler(desde=s["saida"] - AUTO_ANTES_S)
        return None if self.barca_em_cocota(s["saida"], posicoes, barcas) else s

    # lista
    def _vencer(self, agora):
        for nome in [n for n, s in self.saidas.items()
                     if agora > self.horarios(s)[2] + APOS_CHEGADA_S]:
            del self.saidas[nome]

    def _guardar(self, texto):
        if not self.redis:
            return True
        try:
            self.redis("SET", CHAVE, texto, "EX", VALIDADE_S)
            return True
        except Exception as e:
            print(f"[saídas] não guardei: {type(e).__name__}", flush=True)
            return False

    def aplicar(self, dados, embarcacoes, historico=None):
        """Põe no resumo do site as saídas informadas e automáticas que estão valendo."""
        if self.ativa and self.url:
            dados["informar_url"] = self.url
        with self._cadeado:
            agora = dados["agora"]
            self._vencer(agora)
            valendo = dict(self.saidas) if self.ativa else {}
            suposta = self.automatica(dados, historico, valendo)
            if suposta:
                valendo[suposta["barca"]] = suposta
            for item in dados["embarcacoes"]:
                s = valendo.get(item["nome"]) if item["barca"] else None
                if not s or agora < s["saida"]:
                    continue
                visto = (embarcacoes.get(item["mmsi"]) or {}).get("visto") or 0
                if visto > s["saida"] + SINAL_APOS_SAIDA_S:
                    continue  # o sinal AIS vale mais que a suposição
                item["previsao"], item["estimativa"] = self.situacao(s, agora)
        return dados

    # pedidos
    def pedir(self, campos):
        """Trata um formulário já com a senha conferida. Devolve a mensagem."""
        with self._cadeado:
            texto = self._mudar(campos)
            copia = json.dumps(list(self.saidas.values()), ensure_ascii=False)
        # Fora do cadeado: uma rede lenta não pode atrasar o resumo do site.
        if not self._guardar(copia):
            texto += " Atenção: não consegui guardar; vale só até o coletor reiniciar."
        return texto

    def _mudar(self, campos):
        agora = self.relogio()
        self._vencer(agora)
        nome = campos.get("barca", "")
        if nome not in set(self.barcas().values()):
            raise Invalido("Escolha a barca.")
        if campos.get("acao") == "remover":
            if self.saidas.pop(nome, None) is None:
                raise Invalido(f"Não há saída informada para {nome}.")
            texto = f"Saída de {nome} removida."
        else:
            trajeto = campos.get("trajeto", "")
            if trajeto not in self.rotas:
                raise Invalido("Escolha o trajeto.")
            saida = instante(campos.get("hora"), agora)
            lento = velocidade(campos.get("nos"))
            ate = (campos.get("nos_ate") or "").strip()
            rapido = velocidade(ate) if ate else lento
            s = {"barca": nome, "trajeto": trajeto, "saida": saida,
                 "nos": sorted([lento, rapido])}
            chegada, cedo, tarde = self.horarios(s)
            if agora > tarde + APOS_CHEGADA_S:
                raise Invalido(f"Por esses dados ela já chegou, por volta das {hora(chegada)}.")
            self.saidas[nome] = s
            faixa = f" (entre {hora(cedo)} e {hora(tarde)})" if hora(cedo) != hora(tarde) else ""
            texto = (f"{nome}: saída de {trajeto.split('>')[0]} às {hora(saida)}. Chegada a "
                     f"{trajeto.split('>')[1]} prevista para {hora(chegada)}{faixa}. "
                     "Aparece no site em até um minuto"
                     + (", a partir da hora da saída." if saida > agora else "."))
        return texto

    # página
    def pagina(self, campos=None, mensagem="", erro=False):
        campos = campos or {}
        e = lambda t: html.escape(str(t), quote=True)

        def opcoes(pares, escolhida):
            return "".join(f'<option value="{e(v)}"{" selected" if v == escolhida else ""}>{e(t)}</option>'
                           for v, t in pares)

        with self._cadeado:
            agora = self.relogio()
            self._vencer(agora)
            nomes = sorted(set(self.barcas().values()))
            ativas = "".join(
                f"<li><b>{e(n)}</b> {e(s['trajeto'].replace('>', ' → '))}, saída {hora(s['saida'])}, "
                f"chegada prevista {hora(self.horarios(s)[0])}</li>"
                for n, s in sorted(self.saidas.items()))
        trajetos = sorted((t, t.replace(">", " → ")) for t in self.rotas)
        sugerida = [f"{v:.1f}".replace(".", ",") for v in AUTO_NOS]
        aviso = f'<p class="{"erro" if erro else "ok"}" role="status">{e(mensagem)}</p>' if mensagem else ""
        return PAGINA.format(
            aviso=aviso,
            barcas=opcoes([("", "escolha")] + [(n, n) for n in nomes], campos.get("barca", "")),
            trajetos=opcoes([("", "escolha")] + trajetos, campos.get("trajeto", "")),
            hora=e(campos.get("hora") or hora(agora)),
            nos=e(campos.get("nos", sugerida[0])), nos_ate=e(campos.get("nos_ate", sugerida[1])),
            ativas=f"<h2>Saídas informadas</h2><ul>{ativas}</ul>" if ativas else "")

    def responder(self, pedido):
        """Atende GET e POST de /informar. `pedido` é o BaseHTTPRequestHandler."""
        if self.barcas is None:
            return enviar(pedido, 503, "O coletor está iniciando. Tente de novo em um minuto.",
                          "text/plain")
        if pedido.command != "POST":
            return enviar(pedido, 200, self.pagina())
        try:
            tamanho = int(pedido.headers.get("Content-Length") or "")
        except ValueError:
            tamanho = -1
        if not 0 <= tamanho <= CORPO_MAX:
            return enviar(pedido, 413, "Pedido grande demais ou sem tamanho.", "text/plain")
        corpo = pedido.rfile.read(tamanho).decode("utf-8", "replace")
        campos = {k: v[0] for k, v in parse_qs(corpo, keep_blank_values=True).items()}
        senha = campos.pop("senha", "")
        try:
            self.conferir(senha)
            return enviar(pedido, 200, self.pagina(campos, self.pedir(campos)))
        except Invalido as falha:
            return enviar(pedido, 400, self.pagina(campos, str(falha), erro=True))


def enviar(pedido, status, texto, tipo="text/html"):
    corpo = texto.encode("utf-8")
    pedido.send_response(status)
    for nome, valor in (
            ("Content-Type", f"{tipo}; charset=utf-8"), ("Content-Length", str(len(corpo))),
            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
             "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")):
        pedido.send_header(nome, valor)
    pedido.end_headers()
    if pedido.command != "HEAD":
        pedido.wfile.write(corpo)


PAGINA = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Barcas Rio — informar saída</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ font: 16px/1.4 system-ui, sans-serif; max-width: 26rem; margin: 0 auto; padding: 1rem; }}
  h1 {{ font-size: 1.3rem; }} h2 {{ font-size: 1.05rem; }}
  label {{ display: block; margin: .7rem 0 .2rem; }}
  input, select, button {{ font: inherit; width: 100%; box-sizing: border-box; padding: .55rem; border-radius: 8px;
    border: 1px solid #8894a3; }}
  button {{ margin-top: .9rem; cursor: pointer; background: #1c5cab; color: #fff; border-color: #1c5cab; }}
  button.outro {{ background: transparent; color: inherit; }}
  .par {{ display: flex; gap: .6rem; }} .par div {{ flex: 1; }}
  .ok, .erro {{ padding: .6rem .8rem; border-radius: 8px; border: 2px solid #1d8a4a; }}
  .erro {{ border-color: #c0392b; }}
</style>
</head>
<body>
<h1>Informar saída de uma barca</h1>
<p>Para barcas sem sinal AIS. O site mostra a posição e a chegada como <b>estimativa</b>.</p>
{aviso}
<form method="post" action="/informar">
  <label for="barca">Barca</label><select id="barca" name="barca" required>{barcas}</select>
  <label for="trajeto">Trajeto</label><select id="trajeto" name="trajeto" required>{trajetos}</select>
  <label for="hora">Saiu às</label><input id="hora" name="hora" type="time" value="{hora}" required>
  <div class="par">
    <div><label for="nos">Velocidade (nós)</label><input id="nos" name="nos" inputmode="decimal" value="{nos}" required></div>
    <div><label for="nos_ate">até (opcional)</label><input id="nos_ate" name="nos_ate" inputmode="decimal" value="{nos_ate}"></div>
  </div>
  <label for="senha">Senha</label><input id="senha" name="senha" type="password" autocomplete="current-password" required>
  <button type="submit" name="acao" value="informar">Informar saída</button>
  <button type="submit" name="acao" value="remover" class="outro" formnovalidate>Remover a saída desta barca</button>
</form>
{ativas}
</body>
</html>
"""

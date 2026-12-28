"""Gera os ícones do PWA (public/icones/) a partir do desenho da barca do favicon."""
import math, os
from PIL import Image, ImageDraw
BG, AMA, VER = (6, 19, 31), (255, 194, 74), (51, 195, 180)
SAIDA = os.path.join(os.path.dirname(__file__), "..", "public", "icones")

def desenhar(tam, escala_logo, cantos):
    S = 4 * tam                      # supersampling
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if cantos: d.rounded_rectangle([0, 0, S - 1, S - 1], radius=S * 9 / 32, fill=BG)
    else: d.rectangle([0, 0, S, S], fill=BG)
    k = S / 32 * escala_logo; o = S * (1 - escala_logo) / 2
    P = lambda x, y: (o + x * k, o + y * k)
    d.polygon([P(6, 18), P(26, 18), P(22.5, 24), P(9.5, 24)], fill=AMA)
    cab = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(cab).rectangle([*P(11, 13), *P(21, 17)], fill=AMA + (178,))
    im = Image.alpha_composite(im, cab); d = ImageDraw.Draw(im)
    pts = []
    for i in range(0, 221):          # onda: x de 5 a 27
        x = 5 + 22 * i / 220
        y = 27 + 1.0 * math.sin((x - 5) / 5.5 * math.pi * 2) * 0.5 * -1
        pts.append(P(x, y))
    r = k
    for x, y in pts: d.ellipse([x - r, y - r, x + r, y + r], fill=VER)
    return im.resize((tam, tam), Image.LANCZOS)

os.makedirs(SAIDA, exist_ok=True)
desenhar(192, 1.0, True).save(f"{SAIDA}/icone-192.png", optimize=True)
desenhar(512, 1.0, True).save(f"{SAIDA}/icone-512.png", optimize=True)
desenhar(512, 0.66, False).save(f"{SAIDA}/icone-maskable-512.png", optimize=True)  # zona segura
desenhar(180, 0.9, False).convert("RGB").save(f"{SAIDA}/apple-touch-icon.png", optimize=True)

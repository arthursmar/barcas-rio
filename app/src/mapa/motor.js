// Mapa em canvas: base desenhada em vetor, barcas e estações em DOM por cima.
import geo from './geo.json'

const P = s => new Path2D(s)
const base = { terra: P(geo.terra), mata: P(geo.mata), praia: P(geo.praia), pistas: P(geo.pistas), via: P(geo.via), rua: P(geo.rua), ponte: P(geo.ponte), bairros: geo.bairros.map(b => ({ ...b, p: P(b.d) })) }
// fora do recorte, a terra continua
base.terra.rect(-4000, -4000, geo.w + 8000, 4001)
base.terra.rect(-4000, -1, 4001, geo.esq + 1)
base.terra.rect(geo.w - 1, -1, 4000, geo.dir + 1)

const CLARO = { mar: ['#bfe0ee', '#cde8f3'], raso: '#d6edf6', raso2: '#e0f2f8', terra: '#f6f7f5', lado: '#cfd8da', borda: '#b9c4c8', mata: '#e0ecdc', praia: '#f3ecd6', pista: '#d3dade', rua: '#e6eaeb', via: '#ffffff', viaB: '#cdd6da', nome: '#6b7a82', halo: '#ffffffd9', agua: '#6fa6bd', sombra: '#1f6f8f26', ponte: '#ffffff', ponteB: '#a9b8c0' }
const ESCURO = { mar: ['#0b2536', '#0e2c40'], raso: '#113449', raso2: '#143a50', terra: '#1d303b', lado: '#0a1a24', borda: '#40555f', mata: '#21392f', praia: '#38402f', pista: '#33454f', rua: '#273b46', via: '#3a505c', viaB: '#15262f', nome: '#93a8b2', halo: '#14242ed0', agua: '#4f8ba5', sombra: '#00000050', ponte: '#6d828d', ponteB: '#2c404b' }

const MARES = [['Baía de Guanabara', 880, 800, 17], ['Oceano Atlântico', 700, 1790, 17]]
const reduzido = () => matchMedia('(prefers-reduced-motion: reduce)').matches
const escuro = el => getComputedStyle(el).colorScheme.includes('dark') && (getComputedStyle(el).colorScheme === 'dark' || matchMedia('(prefers-color-scheme: dark)').matches)

export class Motor {
  constructor(canvas) {
    this.cv = canvas; this.tela = canvas.getContext('2d'); this.off = document.createElement('canvas'); this.cx = this.off.getContext('2d'); this.v = { x: 0, y: 0, k: 1 }; this.pinos = new Map(); this.etiquetas = new Map(); this.rotas = []; this.evitar = []
    this.w = this.h = this.andou = 0
  }
  medir() {
    const q = Math.min(2, devicePixelRatio || 1), w = this.cv.clientWidth, h = this.cv.clientHeight
    if (w === this.w && h === this.h) return false
    this.w = w; this.h = h; this.q = q; this.cv.width = w * q; this.cv.height = h * q
    this.mx = Math.round(w * .3); this.my = Math.round(h * .3)
    this.off.width = (w + 2 * this.mx) * q; this.off.height = (h + 2 * this.my) * q; this.feito = null
    return true
  }
  refazer() { this.feito = null; this.pedir() }
  pedir() { this.quadro ??= requestAnimationFrame(() => { this.quadro = null; this.desenhar() }) }
  parar() { cancelAnimationFrame(this.anima); cancelAnimationFrame(this.quadro); clearTimeout(this.nitido); this.quadro = null }

  // O fundo é desenhado com folga nas bordas e guardado; nos gestos só a imagem se move.
  desenhar() {
    if (!this.w) return
    const { q, w, h, mx, my, v, tela } = this
    let f = this.feito, r = f ? v.k / f.k : 0, l = f ? v.x - (mx + f.x) * r : 0, t = f ? v.y - (my + f.y) * r : 0
    if (!f || r < .7 || r > 1.5 || l > 0 || t > 0 || l + (w + 2 * mx) * r < w || t + (h + 2 * my) * r < h) {
      this.fundo(); f = this.feito = { ...v }; r = 1; l = -mx; t = -my
    }
    tela.setTransform(q, 0, 0, q, 0, 0)
    tela.drawImage(this.off, l, t, (w + 2 * mx) * r, (h + 2 * my) * r)
    clearTimeout(this.nitido)
    if (r !== 1) this.nitido = setTimeout(() => this.refazer(), 140)
    this.pintarPinos()
  }

  fundo() {
    const { cx, q } = this, w = this.w + 2 * this.mx, h = this.h + 2 * this.my, k = this.v.k, x = this.v.x + this.mx, y = this.v.y + this.my, C = escuro(this.cv) ? ESCURO : CLARO, px = 1 / k
    const mundo = (dy = 0) => cx.setTransform(q * k, 0, 0, q * k, q * x, q * (y + dy))
    cx.setTransform(q, 0, 0, q, 0, 0)
    const g = cx.createLinearGradient(0, 0, w, h); g.addColorStop(0, C.mar[1]); g.addColorStop(1, C.mar[0])
    cx.fillStyle = g; cx.fillRect(0, 0, w, h)
    cx.lineJoin = cx.lineCap = 'round'
    mundo()
    cx.strokeStyle = C.raso; cx.lineWidth = 13; cx.stroke(base.terra)
    cx.strokeStyle = C.raso2; cx.lineWidth = 6; cx.stroke(base.terra)
    // espessura da terra, como maquete
    const alt = Math.min(3, 1 + k * .6)
    mundo(alt); cx.fillStyle = C.lado; cx.fill(base.terra, 'evenodd')
    mundo(); cx.fillStyle = C.terra; cx.fill(base.terra, 'evenodd')
    cx.save(); cx.clip(base.terra, 'evenodd')
    cx.fillStyle = C.mata; cx.fill(base.mata, 'evenodd')
    cx.strokeStyle = C.rua; cx.lineWidth = Math.min(3, 1 + k * .5) * px; cx.stroke(base.rua)
    cx.strokeStyle = C.borda; cx.lineWidth = Math.min(1.4, .7 + k * .2) * px; cx.setLineDash([4 * px, 3 * px])
    for (const b of base.bairros) cx.stroke(b.p)
    cx.setLineDash([]); cx.restore()
    cx.fillStyle = C.praia; cx.fill(base.praia)
    cx.strokeStyle = C.pista; cx.lineWidth = Math.max(3 * px, 2.4); cx.stroke(base.pistas)
    const lv = Math.min(5, 1.6 + k * .8) * px
    cx.strokeStyle = C.viaB; cx.lineWidth = lv + 1.6 * px; cx.stroke(base.via)
    cx.strokeStyle = C.via; cx.lineWidth = lv; cx.stroke(base.via)
    // Ponte Rio–Niterói: sombra na água, pilares e pista
    const lp = Math.min(9, 3 + k * 1.4) * px
    mundo(5 + k); cx.strokeStyle = C.sombra; cx.lineWidth = lp; cx.stroke(base.ponte)
    mundo(1.5 + k * .5); cx.lineCap = 'butt'; cx.strokeStyle = C.ponteB; cx.lineWidth = lp; cx.stroke(base.ponte)
    mundo(); cx.strokeStyle = C.ponte; cx.stroke(base.ponte)
    cx.strokeStyle = C.viaB; cx.lineWidth = lp * .16; cx.stroke(base.ponte); cx.lineCap = 'round'
    for (const r of this.rotas) {
      cx.strokeStyle = C.halo; cx.lineWidth = 8 * px; cx.stroke(r.p)
      cx.strokeStyle = r.cor; cx.lineWidth = 4 * px; cx.stroke(r.p)
    }
    cx.setTransform(q, 0, 0, q, 0, 0)
    this.nomes(C, w, h, x, y, k)
  }

  nomes(C, w, h, x, y, k) {
    const { cx } = this, postos = [...this.evitar.map(([a, b, l, t]) => { const u = a * k + x, n = b * k + y; return [u + l, n - t, u + l + 108, n + t] })]
    const livre = r => r[2] > 0 && r[0] < w && r[3] > 0 && r[1] < h && !postos.some(o => r[0] < o[2] && r[2] > o[0] && r[1] < o[3] && r[3] > o[1])
    cx.textAlign = 'center'; cx.textBaseline = 'middle'
    for (const [n, a, b, t] of MARES) {
      const f = Math.min(30, t * Math.sqrt(k) * 1.15)
      cx.font = `italic 500 ${f}px Figtree, sans-serif`; cx.fillStyle = C.agua; cx.globalAlpha = .8
      n.split(' de ').map((s, i, l) => (l.length > 1 && !i ? `${s} de` : s)).forEach((s, i) => cx.fillText(s, a * k + x, b * k + y + i * f * 1.1)); cx.globalAlpha = 1
    }
    if (this.semNomes) return
    const f = Math.min(15, 10.5 + k * 1.1)
    cx.font = `500 ${f}px Figtree, sans-serif`; cx.lineWidth = 3; cx.strokeStyle = C.halo; cx.fillStyle = C.nome
    let n = 0
    for (const b of base.bairros) { // do maior para o menor
      if (n > 90) break
      const u = b.x * k + x, v = b.y * k + y
      if (u < -60 || u > w + 60 || v < -20 || v > h + 20) continue
      const lado = Math.sqrt(b.a) * k, linhas = b.n.length > 11 && b.n.includes(' ') ? quebrar(b.n) : [b.n]
      const l = Math.max(...linhas.map(s => cx.measureText(s).width)), a = linhas.length * f * 1.08
      if (l > lado * 1.35 || a > lado * 1.1) continue
      const r = [u - l / 2 - 4, v - a / 2 - 2, u + l / 2 + 4, v + a / 2 + 2]
      if (!livre(r)) continue
      postos.push(r); n++
      linhas.forEach((s, i) => { const t = v + (i - (linhas.length - 1) / 2) * f * 1.08; cx.strokeText(s, u, t); cx.fillText(s, u, t) })
    }
  }

  pintarPinos() {
    const { x, y, k } = this.v
    for (const [el, p] of this.pinos) {
      el.style.transform = `translate(${p.x * k + x}px, ${p.y * k + y}px)`
    }
    this.pintarEtiquetas()
  }
  // Etiquetas de tempo: em cima da barca, ou embaixo se bater em outra. As menos importantes somem se não couber.
  pintarEtiquetas() {
    const { x, y, k } = this.v, postos = this.evitar.map(([a, b, l, t]) => { const u = a * k + x, n = b * k + y; return l < 0 ? [u + l + 18, n - 13, u + 9, n + t + 4] : [u - 9, n - 13, u + 90, n + t + 4] })
    for (const [el, p] of [...this.etiquetas].sort((a, b) => a[1].ordem - b[1].ordem)) {
      const u = p.x * k + x, n = p.y * k + y, w = p.w / 2 + 1, h = p.h
      const lugares = [[0, -20 - h], [0, 20], [w + 20, -h / 2], [-w - 20, -h / 2], [0, -24 - 2 * h], [0, 24 + h]]
      const cabe = lugares.find(([a, b]) => !postos.some(o => u + a - w < o[2] && u + a + w > o[0] && n + b < o[3] && n + b + h > o[1]))
      const l = cabe ?? (p.ordem < 1e6 ? lugares[0] : null)
      el.style.visibility = l ? '' : 'hidden'
      if (!l) continue
      postos.push([u + l[0] - w, n + l[1], u + l[0] + w, n + l[1] + h])
      el.style.transform = `translate(${u + l[0] - w}px, ${n + l[1]}px)`
    }
  }
  etiqueta(el, p) { this.etiquetas.set(el, { ...p, w: el.offsetWidth, h: el.offsetHeight }); this.pedir(); return () => this.etiquetas.delete(el) }
  pino(el, p) { this.pinos.set(el, p); this.pedir(); return () => this.pinos.delete(el) }

  limitar(v) { // nunca perde a baía de vista
    const k = Math.min(9, Math.max(Math.max(this.w / 1500, .2), v.k)), m = .5
    const lim = (a, t, d) => Math.min(d * m, Math.max(d * (1 - m) - t * k, a))
    return { k, x: lim(v.x, geo.w, this.w), y: lim(v.y, geo.h, this.h) }
  }
  ir(v, anima) {
    cancelAnimationFrame(this.anima)
    if (!anima || reduzido()) { this.v = v; this.pedir(); return }
    const de = { ...this.v }, t = performance.now()
    const passo = n => {
      const u = Math.min(1, Math.max(0, (n - t) / 600)), e = 1 - (1 - u) ** 4
      this.v = { x: de.x + (v.x - de.x) * e, y: de.y + (v.y - de.y) * e, k: de.k + (v.k - de.k) * e }
      this.desenhar(); if (u < 1) this.anima = requestAnimationFrame(passo)
    }
    this.anima = requestAnimationFrame(passo)
  }
  caber(pts, [l, t, r, b], anima) {
    const w = this.w - l - r, h = this.h - t - b
    if (w < 20 || h < 20) return
    const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]), x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys)
    const k = Math.min(4, w / (x1 - x0 || 1), h / (y1 - y0 || 1))
    this.ir({ k, x: l + w / 2 - ((x0 + x1) / 2) * k, y: t + h / 2 - ((y0 + y1) / 2) * k }, anima)
  }
  centrar(p, baixo = 0, anima = true) { const k = Math.max(this.v.k, 1.7); this.ir({ k, x: this.w / 2 - p.x * k, y: (this.h - baixo) / 2 - p.y * k }, anima) }
  zoom(f, cx, cy, anima) { const v = this.v, k = this.limitar({ ...v, k: v.k * f }).k; this.ir(this.limitar({ k, x: cx - ((cx - v.x) * k) / v.k, y: cy - ((cy - v.y) * k) / v.k }), anima) }

  gestos(el) {
    const ps = new Map(); let vx = 0, vy = 0, ult = 0, toque = 0
    const pos = e => { const r = el.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top] }
    const baixo = e => { ps.set(e.pointerId, pos(e)); cancelAnimationFrame(this.anima); vx = vy = 0; if (ps.size === 1) this.andou = 0 }
    const move = e => {
      const a = ps.get(e.pointerId); if (!a) return
      const n = pos(e), o = [...ps].find(([i]) => i !== e.pointerId)?.[1], dx = n[0] - a[0], dy = n[1] - a[1]
      this.andou += Math.hypot(dx, dy)
      if (o) this.zoom(Math.hypot(n[0] - o[0], n[1] - o[1]) / (Math.hypot(a[0] - o[0], a[1] - o[1]) || 1), (n[0] + o[0]) / 2, (n[1] + o[1]) / 2)
      const m = o ? 2 : 1
      this.ir(this.limitar({ ...this.v, x: this.v.x + dx / m, y: this.v.y + dy / m }))
      vx = vx * .6 + dx * .4; vy = vy * .6 + dy * .4; ult = e.timeStamp; ps.set(e.pointerId, n)
    }
    const solta = e => {
      if (!ps.delete(e.pointerId) || ps.size) return
      setTimeout(() => { if (!ps.size) this.andou = 0 }, 60) // o clique do fim do arraste ainda vê a distância
      if (this.andou < 8) { if (e.timeStamp - toque < 300) { this.zoom(2, ...pos(e), true); toque = 0 } else toque = e.timeStamp; return }
      if (e.timeStamp - ult > 60 || reduzido()) return
      const desliza = () => { vx *= .94; vy *= .94; this.v = this.limitar({ ...this.v, x: this.v.x + vx, y: this.v.y + vy }); this.desenhar(); if (Math.hypot(vx, vy) > .3) this.anima = requestAnimationFrame(desliza) }
      this.anima = requestAnimationFrame(desliza)
    }
    const roda = e => { e.preventDefault(); this.zoom(Math.exp(-e.deltaY * .0015), ...pos(e)) }
    // o mapa cuida do próprio deslize; senão o Chrome engole o toque logo depois de arrastar
    const semDeslize = e => { if (e.cancelable) e.preventDefault() }
    el.addEventListener('touchmove', semDeslize, { passive: false })
    el.addEventListener('pointerdown', baixo); el.addEventListener('wheel', roda, { passive: false })
    addEventListener('pointermove', move); addEventListener('pointerup', solta); addEventListener('pointercancel', solta)
    return () => { el.removeEventListener('touchmove', semDeslize); el.removeEventListener('pointerdown', baixo); el.removeEventListener('wheel', roda); removeEventListener('pointermove', move); removeEventListener('pointerup', solta); removeEventListener('pointercancel', solta) }
  }
}

function quebrar(n) { // em duas linhas, o mais parelho possível
  const p = n.split(' '); let m = [n], d = 1e9
  for (let i = 1; i < p.length; i++) { const a = p.slice(0, i).join(' '), b = p.slice(i).join(' '), x = Math.max(a.length, b.length); if (x < d) { d = x; m = [a, b] } }
  return m
}

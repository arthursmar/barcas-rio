import { useEffect, useMemo, useState } from 'react'
import frota from '../../public/frota/frota.json'
import geo from './mapa/geo.json'
import { linhaDe } from './util.js'

const MOCKUP = import.meta.env.MODE === 'mockup'
const SEM_SINAL_S = 600
const PARADO_S = 120
const fichas = Object.fromEntries(frota.barcas.map(b => [b.ais, b]))

// latitude e longitude para as unidades do mapa (as mesmas do geo.json)
const N = -22.67, O = -43.3, K = 5000, cosN = Math.cos((N * Math.PI) / 180)
export const proj = (lat, lon) => [(lon - O) * cosN * K, (N - lat) * K]
const daGuanabara = lon => lon > -43.9

const nomeDe = e => fichas[e.nome]?.nome ?? (e.nome ? e.nome.toLowerCase().replace(/(^|\s)\S/g, c => c.toUpperCase()).replace(/\b(ocb|[ivx]+)\b/gi, c => c.toUpperCase()) : `MMSI ${e.mmsi}`)

export const nomeAis = n => nomeDe({ nome: fichas[n] ? n : fichas[n.toUpperCase()] ? n.toUpperCase() : n })

function medir(t) {
  const m = [0]
  for (let i = 1; i < t.length; i++) m.push(m[i - 1] + Math.hypot(t[i][0] - t[i - 1][0], t[i][1] - t[i - 1][1]))
  return m
}
function noTracado({ t, m }, f) {
  const a = f * m.at(-1)
  let i = 1
  while (i < m.length - 1 && m[i] < a) i++
  const k = (a - m[i - 1]) / (m[i] - m[i - 1] || 1), p = t[i - 1], q = t[i]
  return { x: p[0] + (q[0] - p[0]) * k, y: p[1] + (q[1] - p[1]) * k, g: (Math.atan2(q[0] - p[0], p[1] - q[1]) * 180) / Math.PI }
}

// Do /estado do site para o que as telas usam.
export function normalizar(d, relogio = Date.now() / 1000) {
  const atraso = d.atraso_s || 0, base = d.agora + atraso
  const parado = atraso > PARADO_S
  const estacoes = d.estacoes.filter(s => daGuanabara(s.lon)).map(s => ({ nome: s.nome, xy: proj(s.lat, s.lon) }))
  const daqui = new Set(estacoes.map(s => s.nome))
  const rotas = d.rotas.filter(r => daqui.has(r.origem) && r.tracado.length > 1).map(r => {
    const t = r.tracado.map(p => proj(...p))
    return { ...r, t, m: medir(t) }
  })
  const rota = (o, e) => rotas.find(r => r.origem === o && r.destino === e)
  const barcas = d.embarcacoes.filter(e => e.barca && (!e.posicao || daGuanabara(e.posicao.lon))).map(e => {
    const f = fichas[e.nome] ?? {}, p = e.posicao
    const b = { id: e.mmsi, ais: e.nome, nome: nomeDe(e), modelo: f.classe === 'MC25' ? 'c' : 'b', capacidade: f.capacidade, ano: f.ano,
      xy: p && proj(p.lat, p.lon), rumo: p?.rumo || 0, vel: p?.vel ?? 0, estacao: p?.estacao, idade: p ? p.idade_s + atraso : null }
    const v = !parado && e.previsao?.situacao === 'navegando' ? e.previsao : null
    const r = v && rota(v.origem, v.destino)
    if (r) {
      let k = 0, menor = Infinity
      r.t.forEach((q, i) => { const h = Math.hypot(q[0] - b.xy[0], q[1] - b.xy[1]); if (h < menor) { menor = h; k = i } })
      Object.assign(b, { v, rota: r, f0: r.m[k] / r.m.at(-1), linha: linhaDe(v) })
    } else if (!parado && e.estimativa) b.est = { ...e.estimativa, xy: proj(e.estimativa.lat, e.estimativa.lon) }
    return b
  })
  return { base, relogio, atraso, parado, estacoes, rotas, rota, barcas, partidas: parado ? [] : d.partidas, acerto: d.acerto, intervalo: d.publico?.intervalo_s ?? 30 }
}

export const temSinal = b => b.idade != null && b.idade < SEM_SINAL_S
export const fracao = (b, d, agora) => Math.min(1, b.f0 + ((1 - b.f0) * (agora - d.base)) / Math.max(1, b.v.chegada - d.base))
export const posicao = (b, d, agora) =>
  b.v ? noTracado(b.rota, fracao(b, d, agora)) : b.est ? { x: b.est.xy[0], y: b.est.xy[1], g: b.est.rumo || 0 } : { x: b.xy[0], y: b.xy[1], g: b.rumo }
export const atracadasEm = (d, agora, nome) => { const v = emViagem(d, agora); return d.barcas.filter(b => b.estacao === nome && temSinal(b) && !v.includes(b)) }
export const emViagem = (d, agora) => d.barcas.filter(b => b.v && b.v.chegada > agora - 20).sort((a, b) => a.v.chegada - b.v.chegada)

// Relógio de um segundo; no mockup, o tempo corre a partir do retrato e volta a cada 25 min.
export function useEstado() {
  const [d, setD] = useState(null), [falha, setFalha] = useState(false), [tic, setTic] = useState(() => Date.now() / 1000)
  useEffect(() => {
    let vivo = true, espera
    const buscar = async () => {
      if (MOCKUP) { setD(normalizar((await import('./retrato.json')).default)); return }
      let prox = 30
      if (!document.hidden) try {
        const r = await fetch('/estado', { cache: 'no-store', signal: AbortSignal.timeout(15000) })
        if (!r.ok) throw new Error(r.status)
        const n = normalizar(await r.json())
        if (vivo) { setD(n); setFalha(false) }
        prox = n.intervalo
      } catch { if (vivo) setFalha(true); prox = 5 }
      if (vivo) espera = setTimeout(buscar, prox * 1000)
    }
    buscar()
    const voltar = () => { if (!document.hidden && !MOCKUP) { clearTimeout(espera); buscar() } }
    document.addEventListener('visibilitychange', voltar)
    addEventListener('online', voltar)
    const r = setInterval(() => document.hidden || setTic(Date.now() / 1000), 1000)
    return () => { vivo = false; clearTimeout(espera); clearInterval(r); document.removeEventListener('visibilitychange', voltar); removeEventListener('online', voltar) }
  }, [])
  const passou = d ? Math.max(0, tic - d.relogio) : 0
  const agora = d ? d.base + (MOCKUP ? passou % 1500 : passou) : 0
  const velho = d ? d.atraso + (MOCKUP ? 0 : passou) : 0
  return useMemo(() => ({ d, agora, falha, mockup: MOCKUP, velho, parado: velho > PARADO_S }), [d, agora, falha, velho])
}
export { geo }

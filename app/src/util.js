import { prefs } from './prefs.js'

export const PXV = 'Praça XV'
// cor cheia, texto no claro, texto no escuro, nome
export const PALETA = {
  agua: ['#0b8f82', '#08756b', '#4fd6c6', 'Verde-água'],
  laranja: ['#e2512f', '#b93c1d', '#ff9a7d', 'Laranja'],
  roxo: ['#7357e0', '#5d3fc7', '#b7a5ff', 'Roxo'],
  verde: ['#3b8f40', '#2f7429', '#93dc83', 'Verde'],
  azul: ['#1f74d8', '#1559ab', '#86bdff', 'Azul'],
  rosa: ['#d63a83', '#a82362', '#ff97c4', 'Rosa'],
  ambar: ['#b97a00', '#835600', '#f3c255', 'Âmbar'],
  grafite: ['#51636e', '#43535d', '#b4c4cd', 'Grafite'],
}
export const LINHAS = ['Arariboia', 'Charitas', 'Cocotá', 'Paquetá']
const tom = l => PALETA[prefs.cores[l]]
export const linhaDe = v => (v.origem === PXV ? v.destino : v.origem)
export const cor = l => tom(l)?.[0] ?? '#8a9ba6'
export const corForte = l => tom(l)?.[1] ?? '#5d7684' // aguenta texto branco pequeno por cima
export const corTexto = l => (tom(l) ? `light-dark(${tom(l)[1]}, ${tom(l)[2]})` : 'var(--suave)')

const fmt = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Sao_Paulo' })
export const hora = t => fmt.format(t * 1000)
export const min = s => Math.max(0, Math.round(s / 60))
export const em = s => (min(s) < 1 ? 'agora' : `${min(s)} min`)
export const num = (v, c = 0) => v.toLocaleString('pt-BR', { minimumFractionDigits: c, maximumFractionDigits: c })
export const ha = s =>
  s < 90 ? 'agora há pouco' : s < 3600 ? `há ${min(s)} min` : s < 86400 ? `há ${Math.floor(s / 3600)} h`
    : `há ${Math.floor(s / 86400)} ${s < 172800 ? 'dia' : 'dias'}`
export const onde = e => (e === PXV ? 'na Praça XV' : `em ${e}`)

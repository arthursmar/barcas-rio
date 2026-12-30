import { useSyncExternalStore } from 'react'

const CHAVE = 'barcas:ajustes'
export const PADRAO = { tema: 'auto', barcas: '3d', bairros: true, local: false, cores: { Arariboia: 'agua', Charitas: 'laranja', Cocotá: 'roxo', Paquetá: 'verde' } }
const ouvintes = new Set()

export let prefs = PADRAO
try {
  const p = JSON.parse(localStorage.getItem(CHAVE))
  prefs = { ...PADRAO, ...p, cores: { ...PADRAO.cores, ...p?.cores } }
} catch { /* sem armazenamento */ }

function aplicarTema() {
  const { tema } = prefs, raiz = document.documentElement
  if (tema === 'auto') delete raiz.dataset.theme
  else raiz.dataset.theme = tema
  for (const m of document.querySelectorAll('meta[name=theme-color]')) {
    m.dataset.auto ??= m.content
    m.content = tema === 'auto' ? m.dataset.auto : tema === 'dark' ? '#0c1c27' : '#a9dcf0'
  }
}
aplicarTema()

export function ajustar(n) {
  prefs = { ...prefs, ...n }
  try { localStorage.setItem(CHAVE, JSON.stringify(prefs)) } catch { /* sem armazenamento */ }
  aplicarTema()
  ouvintes.forEach(f => f())
}
const ouvir = f => { ouvintes.add(f); return () => ouvintes.delete(f) }
export const usePrefs = () => useSyncExternalStore(ouvir, () => prefs)

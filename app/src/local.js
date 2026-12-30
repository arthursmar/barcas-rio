// Localização da pessoa: só é lida depois que ela liga, e não sai do aparelho.
import { useEffect, useState } from 'react'
import { proj } from './dados.js'
import { ajustar } from './prefs.js'
import { PXV } from './util.js'

const MOCKUP = import.meta.env.MODE === 'mockup'
const M_POR_UNIDADE = 111320 / 5000
const PASSO_M_MIN = 80 // 4,8 km/h
const DESVIO = 1.3 // as ruas não vão em linha reta
export const LONGE_M = 3000

export const metros = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]) * M_POR_UNIDADE
export const aPe = m => Math.max(1, Math.ceil((m * DESVIO) / PASSO_M_MIN))

export function useLocal(ligado) {
  const [l, setL] = useState({})
  useEffect(() => {
    if (!ligado) { setL(a => (a.erro ? a : {})); return }
    if (MOCKUP) { setL({ xy: proj(-22.905, -43.179), exemplo: true }); return }
    if (!navigator.geolocation) { setL({ erro: 'Este navegador não informa a localização.' }); ajustar({ local: false }); return }
    setL({ procurando: true })
    const id = navigator.geolocation.watchPosition(
      ({ coords: c }) => setL(c.accuracy > 1000 ? { erro: 'Sua localização está imprecisa demais para calcular.' } : { xy: proj(c.latitude, c.longitude) }),
      e => {
        if (e.code === 1) { setL({ erro: 'Localização bloqueada. Libere nas permissões do navegador.' }); ajustar({ local: false }) }
        else setL(a => (a.xy ? a : { erro: 'Não achei sua localização agora.' }))
      },
      { maximumAge: 30000, timeout: 15000 },
    )
    return () => navigator.geolocation.clearWatch(id)
  }, [ligado])
  return l
}

// De qual estação a pessoa está perto, e o que isso diz sobre a viagem.
const NITEROI = ['Arariboia', 'Charitas']
export function rotaPerto(xy, estacoes, linha) {
  const s = [...estacoes].sort((a, b) => metros(xy, a.xy) - metros(xy, b.xy))[0], m = s && metros(xy, s.xy)
  if (!s || m > 15000) return null
  if (s.nome === PXV) return { ida: true }
  if (s.nome === linha || (NITEROI.includes(s.nome) && NITEROI.includes(linha))) return { ida: false }
  return m < LONGE_M ? { linha: s.nome, ida: false } : null
}

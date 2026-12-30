import { useEffect, useRef } from 'react'

const COMECA_PX = 6, RAPIDO = .4 // px por ms

// Abre o <dialog> e deixa fechar puxando para baixo: segue o dedo, e solta por distância ou por velocidade.
export function useFolha() {
  const ref = useRef(null)
  useEffect(() => {
    const el = ref.current
    el.showModal()
    let g = null, arrastou = false
    const rola = () => el.scrollHeight > el.clientHeight + 1
    if (!rola()) el.style.touchAction = 'none'
    const baixo = e => {
      arrastou = false
      if (g || e.pointerType === 'mouse' || (rola() && !e.target.closest('.puxa'))) return
      if (e.clientY < el.getBoundingClientRect().top) return // toque no fundo escuro
      g = { id: e.pointerId, y: e.clientY, x: e.clientX, d: 0, v: 0, t: e.timeStamp }
    }
    const move = e => {
      if (e.pointerId !== g?.id) return
      const d = e.clientY - g.y
      if (!arrastou) {
        if (d < COMECA_PX || Math.abs(e.clientX - g.x) > d) return
        arrastou = true; g.y += COMECA_PX; el.setPointerCapture(g.id); el.style.transition = 'none'
        return
      }
      const n = d < 0 ? d * .15 : d
      g.v = (n - g.d) / Math.max(1, e.timeStamp - g.t); g.d = n; g.t = e.timeStamp
      el.style.translate = `0 ${Math.max(0, n)}px`
    }
    const solta = e => {
      if (e.pointerId !== g?.id) return
      const { d, v, t } = g, vel = e.timeStamp - t > 50 ? 0 : v
      g = null
      if (!arrastou) return
      void el.offsetHeight
      el.style.transition = el.style.translate = ''
      if (e.type !== 'pointercancel' && vel > -.2 && (vel > RAPIDO || d > el.offsetHeight * .4)) el.close()
    }
    const clique = e => { if (arrastou) { e.stopPropagation(); e.preventDefault(); arrastou = false } }
    // sem isto o Chrome vê um deslize e engole o toque seguinte
    const toque = e => { if (g && e.cancelable) e.preventDefault() }
    el.addEventListener('touchmove', toque, { passive: false })
    el.addEventListener('pointerdown', baixo); el.addEventListener('pointermove', move)
    el.addEventListener('pointerup', solta); el.addEventListener('pointercancel', solta); el.addEventListener('click', clique, true)
    return () => { el.removeEventListener('touchmove', toque); el.removeEventListener('pointerdown', baixo); el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', solta); el.removeEventListener('pointercancel', solta); el.removeEventListener('click', clique, true) }
  }, [])
  return ref
}

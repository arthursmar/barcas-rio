import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { Motor } from './motor.js'
import { posicao } from '../dados.js'
import { PXV, cor, corForte, linhaDe, min } from '../util.js'
import { usePrefs } from '../prefs.js'
import { Sprite } from '../Barca.jsx'

function Pino({ motor, x, y, className, children, ...resto }) {
  const el = useRef(null)
  useLayoutEffect(() => motor?.pino(el.current, { x, y }), [motor, x, y])
  const T = resto.onClick ? 'button' : 'div'
  return <T ref={el} className={`pino ${className}`} {...resto}>{children}</T>
}

// Quanto falta para a barca chegar; em destaque quando ela vem para o terminal da pessoa.
function Etiqueta({ motor, x, y, vem, falta, cor: c, texto, ...resto }) {
  const el = useRef(null), ordem = (vem ? 0 : 1e6) + falta
  useLayoutEffect(() => motor.etiqueta(el.current, { x, y, ordem }), [motor, x, y, ordem, texto])
  const T = resto.onClick ? 'button' : 'div'
  return <T ref={el} className={`eta num ${vem ? 'vem' : ''}`} style={{ '--c': c }} aria-hidden="true" tabIndex={resto.onClick && -1} {...resto}>{texto}</T>
}
const tempoDe = (b, agora, terminal) => {
  const v = b.v ?? (b.est?.chegada > agora ? b.est : null)
  if (!v) return null
  const falta = v.chegada - agora, vem = v.destino === terminal, m = min(falta), q = `${b.v ? '' : 'uns '}${m} min`
  return { vem, falta, texto: m < 1 ? 'chegando' : vem ? `chega em ${q}` : q, fala: `, ${m < 1 ? 'chegando' : `chega em ${q}`} para ${v.destino}` }
}

export default function Mapa({ ref, d, agora, linha, barcas, foco, aoTocar, vivo, enquadrar, terminal, atracadas, aoTocarEstacao, voce, className = '', style }) {
  const { cores, bairros } = usePrefs(), caixa = useRef(null), cv = useRef(null), [motor, setMotor] = useState(null), ajuste = useRef(enquadrar)
  useLayoutEffect(() => { ajuste.current = enquadrar })
  useLayoutEffect(() => {
    const m = new Motor(cv.current)
    setMotor(m)
    const obs = new ResizeObserver(() => { if (m.medir()) { ajuste.current(m); m.desenhar() } })
    obs.observe(cv.current)
    const tema = matchMedia('(prefers-color-scheme: dark)'), pedir = () => m.refazer()
    tema.addEventListener('change', pedir)
    const raiz = new MutationObserver(pedir); raiz.observe(document.documentElement, { attributes: true })
    document.fonts?.load('500 12px Figtree').then(pedir, () => {})
    const larga = vivo && m.gestos(caixa.current)
    return () => { obs.disconnect(); raiz.disconnect(); tema.removeEventListener('change', pedir); larga?.(); m.parar() }
  }, [vivo])
  useImperativeHandle(ref, () => motor, [motor])
  useEffect(() => {
    if (!motor) return
    motor.rotas = d.rotas.filter(r => r.origem === PXV && (!linha || r.destino === linha)).map(r => ({ cor: cor(linhaDe(r)), p: new Path2D('M' + r.t.map(p => p.join(' ')).join('L')) }))
    motor.semNomes = !bairros
    motor.evitar = d.estacoes.filter(s => !linha || s.nome === PXV || s.nome === linha).map(s => [...s.xy, [PXV, 'Cocotá'].includes(s.nome) ? -108 : 0, atracadas?.[s.nome] ? 22 : 14])
    motor.refazer()
  }, [motor, d, linha, cores, bairros])
  const primeira = useRef(true)
  useEffect(() => { if (primeira.current) { primeira.current = false; return } if (motor?.w) ajuste.current(motor, true) }, [linha, motor])

  return (
    <div className={`mapa ${className}`} ref={caixa} style={style}>
      <canvas ref={cv} aria-hidden="true" />
      {motor && d.estacoes.filter(s => !linha || s.nome === PXV || s.nome === linha).map(s => (
        <Pino key={s.nome} motor={motor} x={s.xy[0]} y={s.xy[1]} className={`est ${[PXV, 'Cocotá'].includes(s.nome) ? 'esq' : ''} ${s.nome === terminal ? 'meu' : ''}`} style={{ '--c': linha ? cor(linha) : s.nome === PXV ? '#12303f' : cor(s.nome) }}
          {...(aoTocarEstacao && { onClick: () => motor.andou < 8 && aoTocarEstacao(s.nome) })}><span>{s.nome}{atracadas?.[s.nome] > 0 && <small>{atracadas[s.nome]} {atracadas[s.nome] > 1 ? 'atracadas' : 'atracada'}</small>}</span></Pino>
      ))}
      {motor && voce && <Pino motor={motor} x={voce[0]} y={voce[1]} className="voce" role="img" aria-label="Você está aqui" />}
      {motor && barcas.map(b => {
        const p = posicao(b, d, agora)
        return (
          <Pino key={b.id} motor={motor} x={p.x} y={p.y} className={`bq ${b.v || b.est ? '' : 'parada'} ${b.est ? 'estimada' : ''} ${foco === b.id ? 'foco' : ''}`}
            {...(aoTocar && { onClick: () => motor.andou < 8 && aoTocar(b), 'aria-label': b.nome + (tempoDe(b, agora, terminal)?.fala ?? '') })}><Sprite b={b} rumo={p.g} /></Pino>
        )
      })}
      {motor && barcas.map(b => {
        const q = tempoDe(b, agora, terminal), p = q && posicao(b, d, agora)
        return q && <Etiqueta key={b.id} motor={motor} x={p.x} y={p.y} vem={q.vem} falta={q.falta} texto={q.texto} cor={corForte(b.linha ?? linhaDe(b.est))} {...(aoTocar && { onClick: () => motor.andou < 8 && aoTocar(b) })} />
      })}
    </div>
  )
}

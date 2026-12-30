import { useEffect, useRef } from 'react'
import Mapa from '../mapa/Mapa.jsx'
import { Foto, Trilho } from '../Barca.jsx'
import { atracadasEm, emViagem, fracao, posicao, temSinal } from '../dados.js'
import { cor, corTexto, em, hora } from '../util.js'

export default function TelaMapa({ estado, foco, setFoco, abrirFicha, abrirEstacao, voce, terminal }) {
  const { d, agora: t } = estado, motor = useRef(null), trilha = useRef(null), mexeu = useRef(false), espera = useRef(0)
  const viagens = emViagem(d, t), noMapa = [...d.barcas.filter(b => !viagens.includes(b) && (b.est || (b.xy && !b.v && temSinal(b) && (!b.estacao || b.id === foco?.id)))), ...viagens]
  const vindo = viagens.filter(b => b.v.destino === terminal).length
  const atracadas = Object.fromEntries(d.estacoes.map(s => [s.nome, atracadasEm(d, t, s.nome).length]))
  const tudo = (m, anima) => m.caber(d.rotas.flatMap(r => r.t), [84, 100, 70, 262], anima)
  const cartao = id => trilha.current.querySelector(`[data-b="${CSS.escape(id)}"]`)
  const focar = (b, rola) => setFoco({ id: b.id, rola })
  const enquadrar = (m, anima) => { const b = d.barcas.find(x => x.id === foco?.id); if (b) { m.v.k = 1.7; m.centrar(posicao(b, d, t), 170, false) } else tudo(m, anima) }
  const montou = useRef(false)
  useEffect(() => {
    const b = foco && d.barcas.find(x => x.id === foco.id)
    if (b && montou.current) motor.current?.centrar(posicao(b, d, t), 170)
    if (foco?.rola) { mexeu.current = false; cartao(foco.id)?.scrollIntoView({ behavior: montou.current ? 'smooth' : 'auto', inline: 'center', block: 'nearest' }) }
    montou.current = true
  }, [foco])

  const atual = useRef(null)
  useEffect(() => { atual.current = foco?.id })
  const rolou = () => {
    clearTimeout(espera.current)
    espera.current = setTimeout(() => {
      if (!mexeu.current) return
      const r = trilha.current.getBoundingClientRect(), c = r.left + r.width / 2, dist = n => { const q = n.getBoundingClientRect(); return Math.abs(q.left + q.width / 2 - c) }
      const n = [...trilha.current.children].sort((a, b) => dist(a) - dist(b))[0], b = n && d.barcas.find(x => x.id === n.dataset.b)
      if (b && b.id !== atual.current) focar(b)
    }, 130)
  }
  const mexer = () => { mexeu.current = true }

  return (
    <main className="tela cheia">
      <Mapa terminal={terminal} ref={motor} d={d} agora={t} barcas={noMapa} foco={foco?.id} vivo atracadas={atracadas} aoTocarEstacao={abrirEstacao} voce={voce} enquadrar={enquadrar} className="grande"
        aoTocar={b => { const c = cartao(b.id); if (!c) return abrirFicha(b); focar(b, true) }} />
      <div className="mtopo"><h1>{vindo || 'Nenhuma'} vindo para {terminal}</h1>
        <button className="redondo" aria-label="Ver a baía inteira" onClick={() => { setFoco(null); tudo(motor.current, true) }}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></svg></button></div>
      <div className="trilha" ref={trilha} tabIndex={0} aria-label="Barcas em viagem" onScroll={rolou} onPointerDown={mexer} onWheel={mexer}
        onKeyDown={e => { if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); mexer(); trilha.current.scrollBy({ left: (e.key === 'ArrowRight' ? 1 : -1) * trilha.current.clientWidth * .8, behavior: 'smooth' }) } }}>
        {viagens.map(b => (
          <button key={b.id} data-b={b.id} style={{ '--t': corTexto(b.linha) }} onClick={() => (foco?.id === b.id ? abrirFicha(b) : focar(b, true))}>
            <Foto b={b} linha={b.linha} /><strong>{b.nome}</strong><span className="em num">{em(b.v.chegada - t)}</span>
            <span className="apoio num">{b.v.origem} para {b.v.destino}, {hora(b.v.chegada)}</span><Trilho f={fracao(b, d, t)} cor={cor(b.linha)} />
          </button>
        ))}
      </div>
    </main>
  )
}

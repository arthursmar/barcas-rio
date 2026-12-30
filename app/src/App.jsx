import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { useEstado } from './dados.js'
import { ajustar, usePrefs } from './prefs.js'
import { rotaPerto, useLocal } from './local.js'
import { LINHAS, PXV, cor, corTexto } from './util.js'
import Nav, { TELAS } from './Nav.jsx'
import Ficha from './Ficha.jsx'
import Saidas from './telas/Saidas.jsx'
import TelaMapa from './telas/TelaMapa.jsx'
import Frota from './telas/Frota.jsx'
import Ajustes from './telas/Ajustes.jsx'
import Relatorios from './telas/Relatorios.jsx'
import Estacao from './Estacao.jsx'

const CHAVE = 'barcas:rota'
const lerRota = () => { try { const r = JSON.parse(localStorage.getItem(CHAVE)); if (LINHAS.includes(r?.linha)) return r } catch { /* sem armazenamento */ } return { linha: 'Charitas', ida: true } }
const daUrl = () => ([...TELAS, 'relatorios'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'saidas')

export default function App() {
  const estado = useEstado(), [rota, setRota] = useState(lerRota), [tela, setTela] = useState(daUrl), [foco, setFoco] = useState(null), [ficha, setFicha] = useState(null), [estacao, setEstacao] = useState(null)
  const prefs = usePrefs(), local = useLocal(prefs.local), decidiu = useRef(false)
  const atual = useRef(tela)

  const trocar = (t, f = null) => {
    const muda = () => { atual.current = t; setTela(t); setFoco(f && { id: f, rola: true }) }
    if (!document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) return muda()
    // o mapinha das saídas cresce até virar a tela do mapa
    document.documentElement.classList.toggle('cresce', [t, atual.current].sort().join() === 'mapa,saidas')
    document.startViewTransition(() => flushSync(muda)).ready.catch(() => {})
  }
  const ir = (t, f) => {
    if (t === atual.current && !f) return document.querySelector('.tela:not([hidden])')?.scrollTo({ top: 0, behavior: 'smooth' })
    try { history.pushState(null, '', `#${t}`) } catch { /* moldura sem histórico */ }
    trocar(t, f)
  }
  useEffect(() => { const v = () => trocar(daUrl()); addEventListener('popstate', v); return () => removeEventListener('popstate', v) }, [])
  // Abre no sentido de quem está perto da estação, sem passar por cima do que a pessoa já escolheu.
  useEffect(() => {
    if (decidiu.current || !local.xy || !estado.d) return
    decidiu.current = true
    const r = rotaPerto(local.xy, estado.d.estacoes, rota.linha)
    if (r) setRota(a => ({ ...a, ...r }))
  }, [local.xy, estado.d, rota.linha])
  useEffect(() => { // voltou depois de meia hora: é outra viagem
    let saiu = 0
    const v = () => { if (document.hidden) saiu = Date.now(); else if (saiu && Date.now() - saiu > 18e5) decidiu.current = false }
    document.addEventListener('visibilitychange', v)
    return () => document.removeEventListener('visibilitychange', v)
  }, [])
  const ligarLocal = v => { decidiu.current = true; ajustar({ local: v }) }
  const mudar = n => { decidiu.current = true; setRota(r => { const s = { ...r, ...n }; try { localStorage.setItem(CHAVE, JSON.stringify(s)) } catch { /* sem armazenamento */ } return s }) }
  const verNoMapa = b => ir('mapa', b?.id)

  const { d } = estado, terminal = rota.ida ? PXV : rota.linha
  return (
    <>
      <div className="app" style={{ '--cor': cor(rota.linha), '--txt': corTexto(rota.linha) }}>
        {!d ? <div className="carregando" role="status">{estado.falha ? 'Sem conexão. Tentando de novo.' : 'Procurando as barcas'}</div> : <>
          <Saidas estado={estado} {...rota} mudar={mudar} verNoMapa={verNoMapa} local={local} ligarLocal={() => ligarLocal(true)} visivel={tela === 'saidas'} />
          {tela === 'mapa' && <TelaMapa estado={estado} foco={foco} setFoco={setFoco} abrirFicha={b => setFicha(b.id)} abrirEstacao={setEstacao} voce={local.xy} terminal={terminal} />}
          {tela === 'frota' && <Frota estado={estado} abrirFicha={b => setFicha(b.id)} />}
          {tela === 'ajustes' && <Ajustes estado={estado} linhaAtual={rota.linha} local={local} ligarLocal={ligarLocal} abrirRelatorios={() => ir('relatorios')} />}
          {tela === 'relatorios' && <Relatorios estado={estado} linhaAtual={rota.linha} voltar={() => ir('ajustes')} />}
        </>}
        <Nav tela={tela === 'relatorios' ? 'ajustes' : tela} ir={ir} />
      </div>
      <aside className="legenda"><b>Proposta de redesenho para o Barcas Rio</b>Clique pelo app ao lado. No celular, este link abre em tela cheia.</aside>
      {estacao && d && <Estacao nome={estacao} meu={estacao === terminal} escolher={() => mudar(estacao === PXV ? { ida: true } : { linha: estacao, ida: false })} estado={estado} fechar={() => setEstacao(null)} abrirFicha={b => { setEstacao(null); setFicha(b.id) }} />}
      {ficha && d && <Ficha b={d.barcas.find(b => b.id === ficha)} estado={estado} linha={rota.linha} fechar={() => setFicha(null)} verNoMapa={verNoMapa} />}
    </>
  )
}

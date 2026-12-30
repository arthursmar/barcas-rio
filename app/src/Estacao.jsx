import { Foto } from './Barca.jsx'
import { useFolha } from './folha.js'
import { atracadasEm } from './dados.js'
import { PXV, cor, corTexto, em, hora } from './util.js'

export default function Estacao({ nome, estado: { d, agora: t }, fechar, abrirFicha, meu, escolher }) {
  const el = useFolha()
  const barcas = atracadasEm(d, t, nome), saidas = d.partidas.filter(p => p.origem === nome && p.horario >= t - 30).sort((a, b) => a.horario - b.horario).slice(0, 4)
  return (
    <dialog ref={el} aria-labelledby="enome" style={{ '--txt': corTexto(nome === PXV ? null : nome) }} onClose={() => setTimeout(fechar, 360)} onClick={e => e.target === el.current && el.current.close()}>
      <div className="miolo estacao"><h2 id="enome" className="puxa">{nome}</h2>
        <h3>Atracadas agora</h3>
        <ul className="lista">{barcas.map(b => <li key={b.id}><button onClick={() => abrirFicha(b)}><Foto b={b} /><strong>{b.nome}</strong></button></li>)}</ul>
        {!barcas.length && <p className="apoio">Nenhuma barca com sinal na estação.</p>}
        <h3>Próximas saídas</h3>
        <ul className="saidas num">{saidas.map(p => { const l = p.destino === PXV ? p.origem : p.destino; return <li key={p.destino + p.horario} style={{ '--c': cor(l) }}><time>{hora(p.horario)}</time><span>{p.destino}</span><b>{em(p.horario - t)}</b></li> })}</ul>
        {!saidas.length && <p className="apoio">Nada previsto nas próximas 2 horas.</p>}
        {meu && <p className="apoio meu-term">Este é o seu terminal. As barcas que vêm para cá ficam coloridas no mapa.</p>}
        <div className="acoes"><button data-fechar="" onClick={() => el.current.close()}>Fechar</button>{!meu && <button className="forte" onClick={() => { escolher(); el.current.close() }}>É o meu terminal</button>}</div></div>
    </dialog>
  )
}

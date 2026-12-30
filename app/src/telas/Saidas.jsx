import Mapa from '../mapa/Mapa.jsx'
import { Foto, Sinal, Trilho } from '../Barca.jsx'
import DaTempo from '../DaTempo.jsx'
import { emViagem, fracao, temSinal } from '../dados.js'
import { LINHAS, PXV, cor, corTexto, em, ha, hora, min, onde } from '../util.js'

const Digitos = ({ n }) => <b aria-label={n}>{[...String(n)].map((c, i) => <span key={`${i}${c}`} aria-hidden="true">{c}</span>)}</b>

function enquadrar(linha) {
  const alta = linha === 'Cocotá' || linha === 'Paquetá'
  return d => (m, anima) => m.caber(d.rota(PXV, linha).t, alta ? [112, 146, 104, 62] : [108, 150, 108, 78], anima)
}

export default function Saidas({ estado, linha, ida, mudar, verNoMapa, visivel, local, ligarLocal }) {
  const { d, agora: t, velho, parado, falha, mockup } = estado
  const o = ida ? PXV : linha, para = ida ? linha : PXV
  const ps = d.partidas.filter(p => p.origem === o && p.destino === para), prox = ps.find(p => p.horario >= t - 30)
  const viagens = emViagem(d, t), daLinha = viagens.filter(b => b.linha === linha), vem = daLinha.find(b => b.v.destino === para)
  const ruim = parado || falha

  return (
    <main className="tela" hidden={!visivel}>
      <div className="palco" onClick={e => !e.target.closest('.vai') && verNoMapa()}>
        <Mapa terminal={o} d={d} agora={t} linha={linha} barcas={daLinha} enquadrar={enquadrar(linha)(d)} className="mini" />
        <div className="vai">
          <div className="fio" aria-hidden="true"><i /></div>
          <h1><span><small>De</small>{o}</span><span><small>Para</small>{para}</span></h1>
          <button className="trocar" aria-label="Inverter o sentido" onClick={() => mudar({ ida: !ida })}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ transform: `rotate(${ida ? 0 : 180}deg)` }}><path d="M8 4v16M4 8l4-4 4 4M16 20V4M12 16l4 4 4-4" /></svg>
          </button>
        </div>
        <div className={`estado ${ruim ? 'ruim' : ''}`} role="status">{mockup ? 'Mockup' : ruim ? `Sem atualização ${ha(velho)}` : 'Ao vivo'}</div>
      </div>

      <div className="folha">
        <div className="linhas" role="group" aria-label="Escolha a linha">
          {LINHAS.map(l => <button key={l} data-l={l} aria-pressed={l === linha} style={{ '--c': cor(l), '--t': corTexto(l) }} onClick={() => mudar({ linha: l })}>{l}</button>)}
        </div>
        <Proxima key={linha} {...{ d, t, o, para, linha, prox, vem, parado, ps, local, ligarLocal }} />
        <section className="bloco">
          <h2>Próximos horários</h2>
          <ul className="horas">
            {ps.map(p => {
              const tarde = p.horario < t - 30
              return <li key={p.horario} className={tarde ? 'tarde' : p === prox ? 'ja' : ''}><time>{hora(p.horario)}</time><small className="num">{tarde ? 'Passou da hora, não vimos sair' : em(p.horario - t)}</small></li>
            })}
            {!ps.length && <li><small>{parado ? 'Esperando dados novos' : 'Nada nas próximas 2 horas'}</small></li>}
          </ul>
        </section>
        <section className="bloco">
          <h2>Na água agora</h2>
          <ul className="lista">
            {daLinha.map(b => (
              <li key={b.id}><button style={{ '--t': corTexto(linha) }} onClick={() => verNoMapa(b)}>
                <Foto b={b} linha={linha} />
                <span><strong>{b.nome}</strong><span className="apoio num">Para {b.v.destino}, {hora(b.v.chegada)}</span><Trilho f={fracao(b, d, t)} cor={cor(linha)} /></span>
                <span className="dir num">{em(b.v.chegada - t)}</span>
              </button></li>
            ))}
            {!daLinha.length && <li className="apoio nada">Nenhuma barca desta linha em viagem.</li>}
          </ul>
        </section>
      </div>
    </main>
  )
}

function Proxima({ d, t, o, para, linha, prox, vem, parado, ps, local, ligarLocal }) {
  if (prox) {
    const b = d.barcas.find(x => x.ais === prox.barca), nome = b?.nome ?? prox.barca, m = min(prox.horario - t)
    const nota = b?.v && b.v.chegada > t && b.v.destino === o ? `${nome} deve fazer a viagem e chega ${onde(o)} às ${hora(b.v.chegada)}`
      : b && b.estacao === o && temSinal(b) ? `${nome} já está atracada ${onde(o)}` : `Barca provável: ${nome}`
    return (
      <div className="prox">
        <Foto b={b} linha={linha} /><div className="rotulo">Deve sair em</div>
        <div className={`falta num ${m < 1 ? 'texto' : ''}`}>{m < 1 ? 'Saindo agora' : <><Digitos n={m} />min</>}</div>
        <div className="detalhe num">{hora(prox.horario)}, chega às {hora(prox.chegada)}</div>
        <div className="barca num"><Sinal /><span>{nota}</span></div>
        <DaTempo local={local} estacao={d.estacoes.find(s => s.nome === o)} saidas={ps} prox={prox} t={t} ligar={ligarLocal} />
      </div>
    )
  }
  if (vem) return (
    <div className="prox">
      <Foto b={vem} linha={linha} /><div className="rotulo">Já saiu, chega em</div>
      <div className="falta num"><Digitos n={min(vem.v.chegada - t)} />min</div>
      <div className="detalhe num">{vem.nome}, às {hora(vem.v.chegada)}</div>
      <div className="barca"><Sinal /><span>Nenhuma outra prevista em 2 horas</span></div>
    </div>
  )
  return (
    <div className="prox">
      <Foto linha={linha} />
      <div className="falta texto">{parado ? 'Sem previsão no momento' : 'Sem saída por agora'}</div>
      <div className="detalhe">{parado ? 'O sinal das barcas parou de chegar' : 'Nada previsto nas próximas 2 horas'}</div>
      <div className="barca num">A travessia leva uns {min(d.rota(o, para)?.duracao_s ?? 0)} min</div>
    </div>
  )
}

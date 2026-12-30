import { Foto } from '../Barca.jsx'
import { emViagem, temSinal } from '../dados.js'
import { corTexto, em, ha, hora } from '../util.js'

export default function Frota({ estado: { d, agora: t }, abrirFicha }) {
  const v = emViagem(d, t), resto = d.barcas.filter(b => !v.includes(b)), viva = resto.filter(temSinal)
  const sem = resto.filter(b => !temSinal(b)).sort((a, b) => (a.idade ?? 1e9) - (b.idade ?? 1e9))
  const grupos = [
    ['Em viagem', v, b => `Para ${b.v.destino}, chega às ${hora(b.v.chegada)}`],
    ['Atracadas', viva.filter(b => b.estacao), b => b.estacao],
    ['Fora das estações', viva.filter(b => !b.estacao), b => (b.vel < 1 ? 'Parada' : 'Em movimento, sem destino certo')],
    ['Sem sinal', sem, b => (b.est ? `Estimativa: a caminho de ${b.est.destino}, ${hora(b.est.chegada)}` : b.idade ? `Último sinal ${ha(b.idade)}` : 'Nenhuma posição registrada')],
  ]
  return (
    <main className="tela">
      <div className="cab"><h1>Frota</h1><p>{d.barcas.length - sem.length} de {d.barcas.length} barcas com sinal agora.</p></div>
      {grupos.map(([nome, bs, sub]) => bs.length > 0 && (
        <section key={nome} className="bloco lista"><h2>{nome}</h2><ul>
          {bs.map(b => {
            const l = bs === v ? b.linha : null
            return <li key={b.id}><button className={bs === sem ? 'quieta' : ''} style={{ '--t': corTexto(l) }} onClick={() => abrirFicha(b)}><Foto b={b} linha={l} /><span><strong>{b.nome}</strong><span className="apoio num">{sub(b)}</span></span>{l && <span className="dir num">{em(b.v.chegada - t)}</span>}</button></li>
          })}
        </ul></section>
      ))}
    </main>
  )
}

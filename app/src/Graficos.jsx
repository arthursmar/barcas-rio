import { useState } from 'react'

// Uma série por gráfico, na cor da linha. Tocar numa coluna mostra o valor dela; a tabela traz todos.
export function Colunas({ titulo, nota, dados, rotulo, max, cor }) {
  const [i, setI] = useState(null), topo = max ?? Math.max(...dados.map(x => x.v)), a = dados[i]
  return (
    <section className="bloco grafico" style={{ '--c': cor }}><h2>{titulo}</h2>
      <p className="apoio num leitura" aria-live="polite">{a ? <><b>{a.nome}</b> {a.texto}</> : nota}</p>
      <div className="colunas" onPointerLeave={e => e.pointerType === 'mouse' && setI(null)}>
        {dados.map((x, k) => <button key={x.nome} tabIndex={-1} aria-hidden="true" className={k === i ? 'viva' : ''} onClick={() => setI(k)} onPointerEnter={e => e.pointerType === 'mouse' && setI(k)}><i style={{ height: `${(100 * x.v) / topo}%` }} /></button>)}
      </div>
      <div className="eixo num" aria-hidden="true">{dados.map((x, k) => <span key={x.nome}>{rotulo(x, k) && <b>{rotulo(x, k)}</b>}</span>)}</div>
      <details><summary>Ver em tabela</summary><table className="num"><tbody>{dados.map(x => <tr key={x.nome}><th scope="row">{x.nome}</th><td>{x.texto}</td></tr>)}</tbody></table></details>
    </section>
  )
}

export function Barras({ titulo, nota, dados, max }) {
  const topo = max ?? Math.max(...dados.map(x => x.v))
  return (
    <section className="bloco grafico"><h2>{titulo}</h2>{nota && <p className="apoio">{nota}</p>}
      <ul className="barras num">{dados.map(x => <li key={x.nome} style={{ '--c': x.cor }}><div className="par"><span>{x.nome}</span><b>{x.texto}</b></div><span className="barra"><i style={{ width: `${(100 * x.v) / topo}%` }} /></span>{x.sub && <small>{x.sub}</small>}</li>)}</ul>
    </section>
  )
}

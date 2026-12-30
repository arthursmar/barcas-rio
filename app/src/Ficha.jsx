import { Foto } from './Barca.jsx'
import { useFolha } from './folha.js'
import { emViagem, temSinal } from './dados.js'
import { corTexto, ha, hora, num } from './util.js'

export default function Ficha({ b, estado: { d, agora }, linha, fechar, verNoMapa }) {
  const el = useFolha()
  const v = emViagem(d, agora).includes(b), viva = temSinal(b)
  const itens = [
    v && ['Destino', b.v.destino], v && ['Chegada', hora(b.v.chegada)], !v && viva && b.estacao && ['Atracada em', b.estacao],
    viva && ['Velocidade', `${num(b.vel * 1.852)} km/h`], ['Último sinal', b.idade == null ? 'Nenhum' : b.idade < 60 ? 'Agora' : ha(b.idade)],
    b.capacidade && ['Lotação', `${num(b.capacidade)} pessoas`], b.ano && ['Construída em', b.ano],
  ].filter(Boolean)
  return (
    <dialog ref={el} aria-labelledby="fnome" style={{ '--txt': corTexto(linha) }} onClose={() => setTimeout(fechar, 360)} onClick={e => e.target === el.current && el.current.close()}>
      <div className="doca puxa"><Foto b={b} linha={v ? b.linha : null} /></div>
      <div className="miolo"><h2 id="fnome">{b.nome}</h2>
        <dl className="num">{itens.map(([a, c]) => <div key={a}><dt>{a}</dt><dd>{c}</dd></div>)}</dl>
        <div className="acoes"><button data-fechar="" onClick={() => el.current.close()}>Fechar</button>{(v || b.est || viva) && <button className="forte" onClick={() => { el.current.close(); verNoMapa(b) }}>Ver no mapa</button>}</div></div>
    </dialog>
  )
}

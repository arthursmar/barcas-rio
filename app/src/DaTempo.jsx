import { LONGE_M, aPe, metros } from './local.js'
import { hora, num } from './util.js'

const EMBARQUE_MIN = 3
const Pessoa = () => <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="13" cy="4.500" r="2" /><path d="m9 21 2.500-6L9.500 12.500 11 8l3 2.500 3 1M11 8 7.500 10 7 13M13.500 15.500 16 21" /></svg>

export default function DaTempo({ local, estacao, saidas, prox, t, ligar }) {
  if (!local.xy) return (
    <div className="tempo">
      {local.procurando ? <span role="status"><Pessoa />Procurando você</span> : <button onClick={ligar}><Pessoa />{local.erro ? 'Tentar de novo' : 'Dá tempo de chegar?'}</button>}
      {local.erro && <small role="status">{local.erro}</small>}
    </div>
  )
  const m = metros(local.xy, estacao.xy), pe = aPe(m), folga = Math.floor((prox.horario - t) / 60) - pe
  const outra = saidas.find(p => p.horario > prox.horario && (p.horario - t) / 60 >= pe + EMBARQUE_MIN)
  const [tom, titulo, texto] = m > LONGE_M ? ['', `Você está a ${num(m / 1000)} km da estação`, 'Longe para ir a pé']
    : m < 120 ? ['bom', 'Você já está na estação', '']
      : folga >= EMBARQUE_MIN ? ['bom', 'Dá tempo', `Uns ${pe} min a pé, sobram ${folga}`]
        : folga >= 0 ? ['justo', 'Em cima da hora', `Uns ${pe} min a pé, vai rápido`]
          : ['justo', 'Essa não dá tempo', `Uns ${pe} min a pé${outra ? `, tente a das ${hora(outra.horario)}` : ''}`]
  return <div className={`tempo num ${tom}`} role="status"><span><Pessoa /><b>{titulo}</b></span><small>{texto}{local.exemplo && ' (exemplo)'}</small></div>
}

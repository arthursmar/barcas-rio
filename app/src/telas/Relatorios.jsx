import { useEffect, useMemo, useState } from 'react'
import { Barras, Colunas } from '../Graficos.jsx'
import { nomeAis } from '../dados.js'
import { LINHAS, PXV, cor, corTexto, hora, linhaDe, num } from '../util.js'

const MOCKUP = import.meta.env.MODE === 'mockup'
const MINIMO = 5 // abaixo disso, a mediana não diz nada
const quantil = (a, p) => { const s = [...a].sort((x, y) => x - y), i = (s.length - 1) * p, l = Math.floor(i); return s[l] + (s[Math.min(l + 1, s.length - 1)] - s[l]) * (i - l) }
const meio = a => quantil(a, .5)
const agrupar = (l, k) => { const g = new Map(); for (const x of l) { const c = k(x); g.has(c) ? g.get(c).push(x) : g.set(c, [x]) } return [...g] }
const fds = dia => new Date(`${dia}T12:00`).getDay() % 6 === 0
const curto = dia => `${dia.slice(8)}/${dia.slice(5, 7)}`
const pct = x => `${num(x, x < 100 && x >= 99.5 ? 1 : 0)}%`
const semBuraco = hs => { // hora com pouca viagem fica vazia, mas continua no eixo
  const m = new Map(hs.map(x => [x.h, x])), r = []
  if (hs.length) for (let h = hs[0].h; h <= hs.at(-1).h; h++) r.push(m.get(h) ?? { h, nome: `${h}h`, v: 0, texto: 'Poucas viagens medidas' })
  return r
}
const viagens = n => `${num(n)} ${n === 1 ? 'viagem' : 'viagens'}`

let guardado
function useRelatorio() {
  const [r, setR] = useState(guardado), [falha, setFalha] = useState(false), [vez, setVez] = useState(0)
  useEffect(() => {
    if (guardado && Date.now() - guardado.lido < 36e5) return
    let vivo = true
    const ler = MOCKUP ? import('../relatorio.json').then(m => m.default) : fetch('/api/relatorio', { signal: AbortSignal.timeout(20000) }).then(x => { if (!x.ok) throw new Error(x.status); return x.json() })
    ler.then(d => {
      guardado = {
        lido: Date.now(),
        t: d.t.map(([barca, origem, destino, dia, h, m, nos]) => ({ barca, origem, destino, dia, h, m, nos, linha: linhaDe({ origem, destino }) })).filter(x => LINHAS.includes(x.linha)),
        p: d.p.map(([estacao, dia, h, m]) => ({ estacao, dia, h, m })).filter(x => x.m <= 60 && (x.estacao === PXV || LINHAS.includes(x.estacao))),
      }
      if (vivo) { setR(guardado); setFalha(false) }
    }).catch(() => vivo && setFalha(true))
    return () => { vivo = false }
  }, [vez])
  return { r, falha: falha && !r, denovo: () => { setFalha(false); setVez(v => v + 1) } }
}

export default function Relatorios({ estado: { d }, linhaAtual, voltar }) {
  const { r, falha, denovo } = useRelatorio(), [aba, setAba] = useState('viagens'), [linha, setLinha] = useState(linhaAtual), [dias, setDias] = useState('')
  const dia = r && [...new Set(r.t.map(x => x.dia))].sort()
  return (
    <main className="tela">
      <div className="cab volta"><button className="redondo" aria-label="Voltar para Ajustes" onClick={voltar}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m15 5-7 7 7 7" /></svg></button><h1>Relatórios</h1></div>
      <div className="bloco"><div className="opcoes" role="group" aria-label="Assunto">{[['viagens', 'Viagens'], ['barcas', 'Barcas'], ['previsoes', 'Previsões']].map(([v, n]) => <button key={v} data-aba={v} aria-pressed={aba === v} onClick={() => setAba(v)}>{n}</button>)}</div></div>
      {aba === 'previsoes' ? <Previsoes d={d} /> : !r ? (
        <div className="bloco" role="status">{falha ? <><p>Não deu para carregar os relatórios.</p><button className="padrao" onClick={denovo}>Tentar de novo</button></> : <p className="apoio">Carregando os relatórios</p>}</div>
      ) : <>
        <div className="linhas" role="group" aria-label="Linha">{LINHAS.map(l => <button key={l} data-rel={l} aria-pressed={l === linha} style={{ '--c': cor(l), '--t': corTexto(l) }} onClick={() => setLinha(l)}>{l}</button>)}</div>
        <div className="bloco justo-topo"><div className="opcoes" role="group" aria-label="Dias">{[['', 'Todos os dias'], ['u', 'Dias úteis'], ['f', 'Fim de semana']].map(([v, n]) => <button key={v} data-dias={v} aria-pressed={dias === v} onClick={() => setDias(v)}>{n}</button>)}</div></div>
        {aba === 'viagens' ? <Viagens {...{ r, linha, dias }} /> : <Barcas {...{ r, linha, dias }} />}
        <p className="apoio rodape num">{viagens(r.t.length)} medidas pelo sinal das barcas, de {curto(dia[0])} a {curto(dia.at(-1))}. É o tempo real de travessia. O horário oficial não entra na conta, então aqui não dá para ver atraso.</p>
      </>}
      <section className="bloco atalhos"><a href="https://barcas-rio.vercel.app/dados/">Baixar os dados abertos<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m9 5 7 7-7 7" /></svg></a></section>
    </main>
  )
}
const nosDias = dias => x => !dias || (dias === 'f') === fds(x.dia)
const Pouco = () => <p className="apoio rodape">Poucas viagens com esse filtro para tirar uma média confiável.</p>

function Viagens({ r, linha, dias }) {
  const c = useMemo(() => {
    const l = r.t.filter(x => x.linha === linha && nosDias(dias)(x)), porDia = new Map(agrupar(l, x => x.dia)), todos = []
    const datas = r.t.map(x => x.dia).sort()
    for (const q = new Date(`${datas[0]}T12:00Z`); q <= new Date(`${datas.at(-1)}T12:00Z`); q.setUTCDate(q.getUTCDate() + 1)) todos.push(q.toISOString().slice(0, 10))
    return {
      sentidos: [[`Indo para ${linha}`, l.filter(x => x.destino === linha)], ['Voltando à Praça XV', l.filter(x => x.destino === PXV)]].map(([n, v]) => [n, v.map(x => x.m)]),
      horas: semBuraco(agrupar(l, x => x.h).filter(([, v]) => v.length >= MINIMO).sort((a, b) => a[0] - b[0]).map(([h, v]) => { const m = meio(v.map(x => x.m)); return { h, nome: `${h}h`, v: m, texto: `${num(m)} min, em ${viagens(v.length)}` } })),
      dias: todos.filter(q => nosDias(dias)({ dia: q })).map(q => { const n = porDia.get(q)?.length ?? 0; return { nome: curto(q), v: n, texto: viagens(n) } }),
    }
  }, [r, linha, dias])
  const salto = Math.ceil(c.horas.length / 7), ultimo = c.dias.length - 1, passo = Math.max(1, Math.round(ultimo / 4))
  return <>
    <div className="placar num">{c.sentidos.map(([n, v]) => <div key={n} style={{ '--c': cor(linha) }}><span>{n}</span>{v.length >= MINIMO ? <><b>{num(meio(v))}<small> min</small></b><span>8 em cada 10 levam de {num(quantil(v, .1))} a {num(quantil(v, .9))} min</span></> : <span>Poucas viagens medidas</span>}</div>)}</div>
    {c.horas.length > 1 ? <Colunas key={`h${linha}${dias}`} titulo="Duração por hora de saída" nota="Toque numa barra para ver os minutos" cor={cor(linha)} dados={c.horas} rotulo={(x, k) => k % salto === 0 && x.nome} /> : <Pouco />}
    {c.dias.some(x => x.v) && <Colunas key={`d${linha}${dias}`} titulo="Viagens por dia" nota="Só as que o sinal captou. Dia baixo pode ser falha de sinal." cor={cor(linha)} dados={c.dias} rotulo={(x, k) => k % passo === 0 && k <= passo * 4 && x.nome} />}
  </>
}

function Barcas({ r, linha, dias }) {
  const l = r.t.filter(x => x.linha === linha && nosDias(dias)(x) && x.nos != null)
  const vel = agrupar(l, x => x.barca).filter(([, v]) => v.length >= MINIMO).map(([b, v]) => { const k = meio(v.map(x => x.nos)) * 1.852; return { nome: nomeAis(b), v: k, texto: `${num(k)} km/h`, sub: `Travessia típica de ${num(meio(v.map(x => x.m)))} min, em ${viagens(v.length)}`, cor: cor(linha) } }).sort((a, b) => b.v - a.v)
  const par = agrupar(r.p.filter(nosDias(dias)), x => x.estacao).filter(([, v]) => v.length >= MINIMO).map(([e, v]) => { const m = meio(v.map(x => x.m)); return { nome: e, v: m, texto: `${num(m)} min`, cor: e === PXV ? 'var(--suave)' : cor(e) } }).sort((a, b) => b.v - a.v)
  return <>
    {vel.length ? <Barras titulo={`Mais rápidas na linha ${linha}`} nota="Velocidade média da travessia, contando as manobras" dados={vel} /> : <Pouco />}
    <Barras titulo="Tempo parada em cada estação" nota="Quanto a barca costuma ficar atracada entre viagens, em todas as linhas. Paradas de mais de 1 hora ficam de fora." dados={par} />
  </>
}

function Previsoes({ d }) {
  const a = d.acerto, e = a?.erros
  if (!e) return <p className="apoio rodape">A medida aparece depois das primeiras viagens completas.</p>
  const g = e.geral, nome = Object.fromEntries(d.barcas.map(b => [b.id, b.nome]))
  const rotas = Object.entries(a.rotas).map(([k, v]) => [...k.split('>'), v]).filter(([o, p]) => LINHAS.includes(linhaDe({ origem: o, destino: p })))
  return <>
    <div className="placar num"><div style={{ '--c': 'var(--cor)' }}><span>Previsões certas</span><b>{num(g.acerto_pct)}<small>%</small></b><span>Destino certo e até {a.tolerancia_min} min de erro</span></div>
      <div style={{ '--c': 'var(--cor)' }}><span>Erro médio</span><b>{num(g.erro_medio_min, 1)}<small> min</small></b><span>Nas últimas {viagens(a.viagens)}</span></div></div>
    <Barras titulo="Quanto mais perto, mais certeira" nota="Previsões certas conforme o tempo que falta para chegar" max={100} dados={e.faixas.map(f => ({ nome: f.ate_min == null ? `Mais de ${f.de_min} min` : `De ${f.de_min} a ${f.ate_min} min`, v: f.acerto_pct, texto: pct(f.acerto_pct), cor: 'var(--cor)' }))} />
    <Barras titulo="Por trajeto" max={100} dados={rotas.sort((x, y) => y[2].acerto_pct - x[2].acerto_pct).map(([o, p, v]) => ({ nome: `${o} para ${p}`, v: v.acerto_pct, texto: pct(v.acerto_pct), cor: cor(linhaDe({ origem: o, destino: p })) }))} />
    <Barras titulo="Por barca" max={100} dados={Object.entries(e.por_barca).filter(([m]) => nome[m]).sort((x, y) => y[1].acerto_pct - x[1].acerto_pct).map(([m, v]) => ({ nome: nome[m], v: v.acerto_pct, texto: pct(v.acerto_pct), cor: 'var(--cor)' }))} />
    {e.recentes?.length > 1 && <Colunas titulo={`Últimas ${e.recentes.length} viagens`} nota="Da mais antiga para a mais nova. Toque para ver." cor="var(--cor)" max={100} rotulo={() => null}
      dados={e.recentes.map(v => ({ nome: `${v.origem} para ${v.destino}, ${hora(v.chegada)}`, v: v.acerto_pct, texto: `${pct(v.acerto_pct)} certas` }))} />}
  </>
}

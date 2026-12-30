import { useState } from 'react'
import { Foto, Sprite } from '../Barca.jsx'
import { PADRAO, ajustar, usePrefs } from '../prefs.js'
import { LINHAS, PALETA, cor, corTexto, hora, num } from '../util.js'

const Seta = () => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m9 5 7 7-7 7" /></svg>
const Chave = ({ nome, sub, ligada, mudar }) => <label className="chave"><span>{nome}{sub && <small>{sub}</small>}</span><input type="checkbox" role="switch" checked={ligada} onChange={e => mudar(e.target.checked)} /></label>

export default function Ajustes({ estado: { d, mockup }, linhaAtual, local, ligarLocal, abrirRelatorios }) {
  const p = usePrefs(), [linha, setLinha] = useState(linhaAtual), g = d.acerto?.geral
  const pintar = c => {
    const dona = LINHAS.find(l => p.cores[l] === c) // cor já usada: as duas linhas trocam
    ajustar({ cores: { ...p.cores, ...(dona && { [dona]: p.cores[linha] }), [linha]: c } })
  }
  return (
    <main className="tela">
      <div className="cab"><h1>Ajustes</h1></div>
      <button className="abre" onClick={abrirRelatorios}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 20v-6M12 20V5M19 20v-9" /></svg><span><b>Relatórios</b><small>Duração das viagens, barcas mais rápidas e acerto das previsões</small></span><Seta /></button>
      <section className="bloco"><h2>Tema</h2>
        <div className="opcoes" role="group" aria-label="Tema">{[['auto', 'Automático'], ['light', 'Claro'], ['dark', 'Escuro']].map(([v, n]) => <button key={v} data-tema={v} aria-pressed={p.tema === v} onClick={() => ajustar({ tema: v })}>{n}</button>)}</div>
      </section>
      <section className="bloco"><h2>Barcas</h2>
        <div className="modos" role="group" aria-label="Desenho das barcas">
          <button data-modo="3d" aria-pressed={p.barcas === '3d'} onClick={() => ajustar({ barcas: '3d' })}><Amostra modo="3d" linha={linha} />Em 3D</button>
          <button data-modo="2d" aria-pressed={p.barcas === '2d'} onClick={() => ajustar({ barcas: '2d' })}><Amostra modo="2d" linha={linha} />Seta simples</button>
        </div>
      </section>
      <section className="bloco"><h2>Cor de cada linha</h2>
        <div className="linhas soltas" role="group" aria-label="Linha para pintar">{LINHAS.map(l => <button key={l} data-pinta={l} aria-pressed={l === linha} style={{ '--c': cor(l), '--t': corTexto(l) }} onClick={() => setLinha(l)}>{l}</button>)}</div>
        <div className="tintas"><Foto linha={linha} />
          <div className="cores" role="group" aria-label={`Cor da linha ${linha}`}>{Object.entries(PALETA).map(([c, [cheia, , , nome]]) => <button key={c} data-cor={c} aria-label={nome} aria-pressed={p.cores[linha] === c} style={{ '--c': cheia }} onClick={() => pintar(c)} />)}</div></div>
        <p className="apoio">Se a cor já for de outra linha, as duas trocam entre si.</p>
      </section>
      <section className="bloco"><h2>Mapa e localização</h2>
        <Chave nome="Nomes dos bairros" ligada={p.bairros} mudar={v => ajustar({ bairros: v })} />
        <Chave nome="Usar minha localização" sub={local.erro ?? 'Diz se dá tempo e abre no sentido certo. Não sai do seu aparelho.'} ligada={p.local} mudar={ligarLocal} />
      </section>
      <div className="bloco"><button className="padrao" onClick={() => ajustar({ ...PADRAO, local: p.local })}>Voltar ao padrão</button></div>
      <section className="bloco"><h2>Sobre</h2>
        {g && <p className="apoio">{Math.round(g.acerto_pct)} de cada 100 previsões acertam o destino e a chegada, com até {d.acerto.tolerancia_min} min de diferença. O erro médio é de {num(g.erro_min, 1)} min.</p>}
      </section>
      <p className="apoio rodape">Projeto independente, sem vínculo com a operadora. O sinal pode falhar: confirme horários nos canais oficiais. Sinal: AISStream. Mapa: © colaboradores do OpenStreetMap. Barcas em 3D ilustrativas, sem a pintura real.</p>
      {mockup && <p className="apoio rodape">Mockup com um retrato dos dados reais de {new Date(d.base * 1000).toLocaleDateString('pt-BR', { timeZone: 'America/Sao_Paulo' })} às {hora(d.base)}.</p>}
    </main>
  )
}
const Amostra = ({ modo, linha }) => <span className="amostra"><Sprite modo={modo} b={{ modelo: 'b', linha }} rumo={60} /></span>

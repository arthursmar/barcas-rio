import { usePrefs } from './prefs.js'
import { cor } from './util.js'

// Folhas em 3D: a barca sai branca e a cor da linha entra por uma máscara, então qualquer cor serve.
const modelo = b => (b?.modelo === 'c' ? 1 : 0)

export function Foto({ b, linha }) {
  const { barcas } = usePrefs()
  if (barcas === '2d') return <span className="fo plana" style={{ color: cor(linha) }}><Naviozinho /></span>
  const p = `${modelo(b) * 100}% 0`
  return <span className="fo" style={{ backgroundPosition: p }}><b className="tinta" style={{ background: cor(linha), maskPosition: p, WebkitMaskPosition: p }} /></span>
}
export function Sprite({ b, rumo, modo }) {
  const { barcas } = usePrefs()
  if ((modo ?? barcas) === '2d') return <i className="seta"><svg viewBox="0 0 24 24" style={{ rotate: `${rumo}deg`, color: cor(b.linha) }}><path d="M12 2.500 19.500 20.500 12 16.800 4.500 20.500Z" /></svg></i>
  const x = `${(((Math.round(rumo / 15) % 24) + 24) % 24 / 23) * 100}%`, m = modelo(b), p = `${x} ${m * 100}%`
  return <i className="sp" style={{ backgroundPosition: `${x} ${((m * 2 + (b.linha ? 0 : 1)) / 3) * 100}%` }}><b className="tinta" style={{ background: cor(b.linha), maskPosition: p, WebkitMaskPosition: p }} /></i>
}
export const Naviozinho = ({ className }) => <svg className={className} viewBox="0 0 30 22" aria-hidden="true"><path d="M14 1h2.500v5H14zM8 6h14v6H8zM2 13h26l-4 8H6z" fill="currentColor" /></svg>
export const Trilho = ({ f, cor }) => <span className="trilho" style={{ '--c': cor }}><i style={{ width: `${f * 100}%` }} /></span>
export const Sinal = () => <svg className="sinal" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 7a4 4 0 0 1 4 4" /><path d="M3 2.500A8.500 8.500 0 0 1 11.500 11" /></svg>

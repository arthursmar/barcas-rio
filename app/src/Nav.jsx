const ABAS = [
  ['saidas', 'Saídas', <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3.5 2" /></>],
  ['mapa', 'Mapa', <><path d="M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.800 12 21 12 21Z" /><circle cx="12" cy="9.5" r="2.4" /></>],
  ['frota', 'Frota', <path d="M3 14h18l-2.5 5h-13zM6.5 14V9.500h11V14M12 9.500V5" />],
  ['ajustes', 'Ajustes', <><path d="M4 7.500h8.500M17.500 7.500H20M4 16.500h2.500M11.500 16.500H20" /><circle cx="15" cy="7.500" r="2.500" /><circle cx="9" cy="16.500" r="2.500" /></>],
]
export const TELAS = ABAS.map(a => a[0])

// A onda desliza até a aba ativa e leva o ícone junto.
export default function Nav({ tela, ir }) {
  return (
    <nav className="nav" aria-label="Seções" style={{ '--i': TELAS.indexOf(tela) }}>
      <div className="onda" aria-hidden="true"><svg viewBox="0 0 164 25"><path d="M0 25C34 25 38 1 82 1S130 25 164 25Z" /></svg><i /></div>
      {ABAS.map(([id, nome, icone]) => (
        <button key={id} data-t={id} aria-current={tela === id ? 'page' : undefined} onClick={() => ir(id)}><svg viewBox="0 0 24 24" aria-hidden="true">{icone}</svg>{nome}</button>
      ))}
    </nav>
  )
}

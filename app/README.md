# App novo (proposta)

Versão do site pensada para celular, em React + Vite. Fica toda nesta pasta e não altera o site atual.

![Saídas, mapa, ajustes e relatórios](telas.webp)

```sh
cd app
npm install
npm run dev      # http://localhost:5173, com os dados ao vivo de barcas-rio.vercel.app
npm run build    # gera app/dist
npm run mockup   # gera app/dist-mockup, com dados congelados e sem servidor
```

- `src/telas`: Saídas, Mapa, Frota, Ajustes e Relatórios
- `src/mapa`: mapa próprio em canvas; `geo.json` vem do OpenStreetMap (© colaboradores, ODbL)
- `src/dados.js`: leitura de `/estado`
- `ferramentas`: scripts que geraram o mapa e as imagens das barcas

As barcas em 3D são ilustrativas, sem a pintura real.

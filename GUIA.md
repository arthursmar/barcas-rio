# Guia: replicar o barcas.rio para outra cidade ou linha

Este guia mostra como montar um site como o barcas.rio (mapa ao vivo e previsão de chegada) para outro serviço aquaviário: barcas, catamarãs, balsas, ferries, qualquer embarcação que transmita AIS. Serve para outra cidade, outra baía ou só outra linha.

Não há credenciais aqui. Chaves e senhas são digitadas só nos painéis dos serviços, nunca em arquivos, no GitHub ou em conversas.

Leia também o [PASSO-A-PASSO.md](PASSO-A-PASSO.md), que detalha a publicação do sistema do Rio na nuvem sem pagar nada. Este guia explica o que mudar para a sua realidade.

## 1. Como o sistema funciona

```
AISStream (WebSocket)
        │  posições AIS das embarcações na sua região
        ▼
Coletor (Render, Docker)  ── coletor/coletor.py
   • filtra as barcas, segmenta viagens, calcula previsões
   • aprende horários e destinos (aprender.py, 1x por dia, 4h)
        │                         │
        ▼                         ▼
Upstash Redis                Neon Postgres
 • resumo que o site mostra   • histórico completo de posições
 • fila de posições novas     • 4 envios por dia
        │
        ▼
Site (Vercel)  ── public/index.html + api/estado.py (lê o resumo no Redis)
```

Mais o **cron-job.org**, que visita o coletor para o Render não deixar o serviço adormecer.

A previsão de chegada (`coletor/previsao.py`) funciona assim, em resumo:

1. Cada posição AIS vira "parada numa estação" (a até 350 m) ou "em trânsito".
2. Dois pontos parados em estações diferentes formam uma **viagem** (origem → destino). O histórico de viagens alimenta a previsão.
3. Com a barca em trânsito, o sistema estima o destino (pela linha, pelo rumo e pelo que a barca costuma fazer naquele horário) e o tempo restante (pela distância, pela velocidade atual e pelas viagens anteriores na mesma rota).
4. Um **viés** por rota e tempo restante é descontado usando os erros anteriores.
5. A qualidade é medida com `coletor/acerto.py`: acerto = destino certo e chegada dentro de ±2 minutos. No Rio, depois de ajustes, ficou entre 76% e 88% conforme o período.

## 2. Antes de começar: confira se vale a pena

- **Cobertura AIS.** Abra o MarineTraffic ou o VesselFinder na sua região. Se as embarcações aparecem com posição atualizada com frequência, o AISStream provavelmente as recebe (ele depende de receptores terrestres voluntários). Sem cobertura, não há dados.
- **A embarcação transmite AIS?** Embarcações pequenas ou antigas podem não ter transmissor. Tipo AIS 60 a 69 indica passageiros.
- **Termos de uso.** Leia os termos do AISStream (mostrar os dados num site público), do Render, da Vercel (plano Hobby é só para uso não comercial) e do Neon/Upstash. Os termos mudam: confira na hora.
- **Linhas e horários oficiais.** O sistema aprende sozinho, mas ter o quadro oficial ajuda a validar.

## 3. Contas necessárias (todas com plano gratuito)

| Serviço | Para quê |
|---|---|
| GitHub | guardar o código (repositório privado) |
| AISStream (aisstream.io) | dados AIS ao vivo; crie uma **chave nova só para este site** |
| Render | roda o coletor 24 h |
| Upstash | Redis (resumo e fila) |
| Neon | Postgres (histórico) |
| Vercel | hospeda o site |
| cron-job.org | mantém o Render acordado |

Os limites gratuitos mudam. Antes de contar com eles, confira nos painéis os valores atuais. Referências usadas no Rio: 750 h/mês no Render (um serviço ligado 24 h consome ~744), cerca de 5 GB de tráfego de saída no Render, 500 mil comandos/mês no Upstash. O consumo do Rio ficou em cerca de 300 mil comandos e 1 a 2,5 GB de tráfego.

## 4. Passo 1: defina a sua região, estações e linhas

Tudo o que é específico do Rio está em poucos lugares. Comece por um papel, com estes dados da sua cidade:

1. **Caixa geográfica** (bounding box) que cobre toda a operação: `[[lat_min, lon_min], [lat_max, lon_max]]`. Seja justo: caixa maior significa mais mensagens e mais tráfego de saída no Render.
2. **Estações**: nome e coordenadas (lat, lon) de cada terminal. Pegue o ponto onde a barca realmente para (olhe o rastro no MarineTraffic ou o OpenStreetMap).
3. **Linhas**: quais pares de estações têm viagem de passageiros. Anote também as "ligações únicas" (terminais que só ligam a um outro, como Cocotá e Paquetá com a Praça XV) e os deslocamentos sem passageiros (reposicionamento), que não são linha.
4. **Barcas conhecidas** (MMSI e nome), se já souber. Se não souber, o sistema descobre.

### 4.1 Onde editar

| Arquivo | O que trocar |
|---|---|
| `coletor/barcas_rio_ais.py` | `BBOX_GUANABARA` (caixa), `STATIONS` (estações), `STATION_RADIUS_M` (raio de parada, 350 m), `KNOWN_MMSI` e `FLEET_NAMES` (frota) |
| `coletor/previsao.py` | `ROTAS` (pares de estações), `LIGACAO_UNICA`, `REPOSICIONAMENTO`, `LINHA_FIXA` (barca travada numa linha, por MMSI), `APROXIMACAO_LENTA` (estações de aproximação lenta) |
| `coletor/coletor.py` | a linha `caixas = [base.BBOX_GUANABARA]` (use a sua caixa) |
| `coletor/informadas.py` | constantes `AUTO_*` e a referência a "Cocotá": é um recurso específico do Rio (saídas informadas por visitantes). Se não for usar, deixe desligado (só ativa com `SENHA_SAIDAS`) |
| `coletor/rotas_osm.json` | desenho das linhas no mapa e para estimar posição de barca sem sinal (veja 4.2) |
| `public/index.html` | nomes das linhas e cores (`LINHAS`, variáveis `--l-...`, a legenda `.linha-cor`), título, textos, e a estação "principal" (`"Praça XV"`) |
| `coletor/Dockerfile` | `TZ=America/Sao_Paulo`: troque pelo fuso da sua cidade. Horários aprendidos usam a hora local |
| `coletor/horarios.py` | `TIPOS_DIA` (dia útil, sábado, domingo) e feriados, se o seu serviço for diferente |

Dica: procure por `Praça XV`, `Cocot`, `Paquet`, `Arariboia`, `Charitas` e `Guanabara` em todo o repositório (`grep -rn`) para achar o que sobrou.

Há ainda arquivos que são dados do Rio e **não devem ir para o seu repositório**: `coletor/historico_mac.db`, `coletor/semente.db` (histórico inicial do Rio). Apague ou substitua. Sem semente, o coletor começa do zero e vai aprendendo.

### 4.2 Linhas no mapa (`rotas_osm.json`)

O arquivo foi gerado a partir do OpenStreetMap (Overpass API), de relações `route=ferry`. Estrutura:

```json
{"fonte": "© OpenStreetMap contributors (ODbL)", "obtido_em": "AAAA-MM-DD",
 "rotas": [{"osm_way": 123, "de": "Estação A", "para": "Estação B",
            "pontos": [[lat, lon], [lat, lon]]}]}
```

Para a sua cidade, consulte o Overpass Turbo (overpass-turbo.eu) com algo como `[out:json]; relation["route"="ferry"]({{bbox}}); out geom;`, ou desenhe os pontos à mão. Se não houver rota no OSM, uma linha reta ou poucos pontos já resolvem. Mantenha a atribuição ao OpenStreetMap (licença ODbL).

## 5. Passo 2: teste localmente com a chave do AISStream

1. Crie uma chave nova em aisstream.io.
2. Rode a descoberta no seu computador:

   ```bash
   cd coletor
   pip install websockets
   export AISSTREAM_API_KEY="sua_chave"      # só no terminal, nunca em arquivo
   python barcas_rio_ais.py
   ```

3. Deixe rodar algumas horas (ou dias). Ele salva `barcas_mmsi.json` com as barcas identificadas e grava `barcas_historico.db` (SQLite) com as posições.
4. **Confira os MMSIs.** A descoberta automática pega embarcação de passageiros (tipo 60 a 69) que para em pelo menos duas estações. Pode pegar embarcação que não é da linha (turismo, rebocador de passageiros). Confira no MarineTraffic e ajuste `KNOWN_MMSI`.
5. Depois de alguns dias de histórico, meça a previsão:

   ```bash
   python previsao.py --avaliar
   python acerto.py
   ```

   Se as viagens não aparecem, o problema quase sempre é raio de estação errado, coordenada de estação errada ou caixa pequena demais.

Ajustes comuns na previsão (constantes no topo de `previsao.py`): `PESO_VELOCIDADE`, `VELOCIDADE_PISO_NOS`, `VELOCIDADE_PADRAO_NOS`, `MANOBRA_S`, `DISTANCIA_MAX_M`. O `aprender.py` ajusta alguns sozinho (veja `AJUSTAVEIS`). As velocidades das barcas do Rio (8 a 15 nós) podem não servir para a sua frota.

## 6. Passo 3: publique na nuvem

Siga o [PASSO-A-PASSO.md](PASSO-A-PASSO.md) com o seu repositório. Resumo da ordem:

1. **GitHub**: repositório **privado** com o código já adaptado (`render.yaml` e `vercel.json` na raiz).
2. **Upstash**: banco Redis (região mais perto do Render). Anote a URL, o token completo e o token somente leitura.
3. **Neon**: projeto Postgres e a *connection string* (`postgresql://...`). As tabelas são criadas sozinhas pelo coletor.
4. **Render**: *New > Blueprint*, aponte para o repositório. Variáveis pedidas:
   - `AISSTREAM_API_KEY`
   - `UPSTASH_REDIS_REST_URL` e `UPSTASH_REDIS_REST_TOKEN`
   - `DATABASE_URL`
   - opcional: `BARCAS_INTERVALO_S` (padrão 30 no `render.yaml`; menor gasta mais tráfego), `BARCAS_ENVIOS_POR_DIA` (padrão 4)

   Confirme que o plano é **Free**. Nos logs, o esperado é `[nuvem] histórico carregado` e `[conectado]`.
5. **cron-job.org** (veja seção 7).
6. **Vercel**: importe o mesmo repositório, *Framework Preset: Other*. Variáveis: `UPSTASH_REDIS_REST_URL` e `UPSTASH_REDIS_REST_READ_ONLY_TOKEN` (token **somente leitura**). Abra o endereço; o mapa aparece em até um minuto.
7. Quando o site funcionar, **desligue qualquer coletor que rode no seu computador**: cada um abre outra conexão com o AISStream.

## 7. Mantenha o Render acordado (importante)

O plano gratuito do Render **adormece** o serviço depois de 15 minutos sem acessos externos. Quando isso acontece, o coletor para de ouvir o AIS e o site mostra "dados sem atualização". Isso aconteceu no Rio.

Três defesas, todas já no código:

1. **Autovisita**: o coletor visita o próprio endereço público (`RENDER_EXTERNAL_URL`) a cada 8 minutos (`AUTOVISITA_S` em `coletor/coletor.py`).
2. **Despertador externo**: no cron-job.org, tarefa no endereço do coletor, a cada 5 minutos. Use o método **HEAD**. Com GET, o cron-job.org recebeu "output too large" e **desligou a tarefa sozinho**. Ative o aviso por e-mail em caso de falha e, de vez em quando, confira se a tarefa continua ativa.
3. **Health check** em `/saude` (configurado no `render.yaml`).

Lembre que a autovisita sozinha pode não bastar se o Render considerar só tráfego externo. Por isso as duas defesas juntas. Se o Render mudar as regras, ou se os termos proibirem essa prática, será preciso uma hospedagem sem adormecimento (por exemplo, o plano pago mais barato do Render ou uma VPS pequena). Leia render.com/terms.

## 8. Armadilhas aprendidas

- **Render adormece** (seção 7) e **reinicia** o serviço quando quiser. Por isso a fila de posições fica no Redis: **nunca apague a chave `barcas:fila`**, ali estão posições ainda não enviadas ao Neon.
- **Atualização com dois coletores.** Durante um deploy, o antigo e o novo rodam juntos por instantes. Existe uma trava no Redis (`barcas:coletor`): só um coleta; o outro espera.
- **Fuso horário.** Sem `TZ` certo no Dockerfile, os horários aprendidos (e a janela de aprendizado das 4h) ficam errados.
- **Uma chave AISStream, uma conexão.** Computador local e nuvem ligados ao mesmo tempo disputam a chave e duplicam dados.
- **Caixa geográfica grande demais** consome o tráfego gratuito. Comece justa.
- **Embarcações que não são da linha.** Não presuma que "passageiros" significa linha regular. Valide os MMSIs.
- **Reposicionamento**: viagens sem passageiros entre estações (no Rio, Charitas ↔ Arariboia) contaminam o histórico e as previsões. Declare-as em `REPOSICIONAMENTO`.
- **Barca que só faz uma linha.** Se a frota tem barcas dedicadas, use `LINHA_FIXA`: no Rio, travar a CHARITAS em Praça XV ↔ Cocotá reduziu muito os erros de destino (38 para 14).
- **Estação de ligação única** (ponta de linha) precisa de `LIGACAO_UNICA`, senão o sistema prevê destinos impossíveis.
- **Barcas lentas.** Um piso de velocidade único erra para barcas mais lentas (8 nós ou menos). Deixe o aprendizado ajustar ou use a velocidade típica da própria barca.
- **Espera para atracar** em terminais movimentados é a maior fonte de erro nas previsões acima de 20 minutos. Não prometa precisão que a medição não mostra.
- **Variáveis coladas com aspas ou espaços** quebram o coletor. O código limpa aspas e espaços, mas confira. `DATABASE_URL` deve começar com `postgresql://` (só o endereço, sem `psql`).
- **Histórico no computador não é o histórico completo.** O banco local para quando você desliga o painel. A fonte confiável é o Neon.
- **Sem pagar nada**: não cadastre forma de pagamento no Render se quiser garantia de não ser cobrado. Sem cartão, o serviço é suspenso quando a cota acaba.
- **Termos.** Vercel Hobby é não comercial e o conteúdo pode ser usado para treinar modelos de IA (procure a opção de recusar). Confira os termos do AISStream antes de publicar os dados.

## 9. Depois de no ar

- Meça a previsão toda semana. Exporte as posições do Neon (SQL Editor, resultado, baixar CSV), carregue num SQLite com a tabela `posicoes` e rode `acerto.py`.
- Registre onde erra (destino errado, espera para atracar, barcas lentas) e ajuste as constantes ou as regras de linha.
- O `aprender.py` roda uma vez por dia (4h, hora local) e reajusta parâmetros e horários aprendidos. Só confie nele com alguns dias de histórico (`MINIMO_DIAS` em `horarios.py`, `MINIMO_VIAGENS` em `previsao.py`).
- Consulte a conta dos serviços de vez em quando (horas do Render, comandos do Upstash). Se faltar cota, aumente `BARCAS_INTERVALO_S`.

## 10. Lista de verificação rápida

- [ ] Há cobertura AIS na região e as barcas transmitem
- [ ] Caixa, estações, rotas, ligações únicas e reposicionamentos definidos
- [ ] `TZ` do Dockerfile trocado
- [ ] `rotas_osm.json` e `index.html` (nomes e cores das linhas) adaptados
- [ ] Bancos `.db` do Rio removidos do seu repositório
- [ ] Chave AISStream nova, digitada só nos painéis
- [ ] Teste local por alguns dias e MMSIs conferidos
- [ ] Render (Free), Upstash, Neon e Vercel configurados
- [ ] cron-job.org com método HEAD, a cada 5 minutos, com alerta por e-mail
- [ ] Nenhum coletor local ligado
- [ ] Termos de uso lidos

Dados de linhas: © colaboradores do OpenStreetMap (ODbL).

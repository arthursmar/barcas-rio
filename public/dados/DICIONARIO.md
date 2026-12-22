# Dados abertos das barcas da Baía de Guanabara (barcas.rio)

Histórico de posições, viagens e paradas das barcas, coletado pelo projeto barcas.rio.

- **Fonte:** sinais AIS recebidos via [AISStream](https://aisstream.io) até 19/12/2026 e via [Open Waters](https://openwaters.io) a partir de então (a AISStream encerra em 31/12/2026). Paquetá só aparece bem a partir de 19/12, quando o sinal passou a ser captado. Coleta contínua pelo coletor do barcas.rio.
- **Período:** 27/11/2026 21:19 UTC a 22/12/2026 14:52 UTC (cerca de 3,5 semanas). Atualizado em 22/12/2026.
- **Embarcações:** barcas identificadas pelo projeto (MMSI → nome em `resumo_por_barca.csv`). Outras embarcações captadas na baía foram **excluídas**. ITAIPU, BRIZAMAR e ILHA GRANDE têm poucos dados.
- **Licença:** a definir pelo autor. Sugestão: CC BY 4.0 (citar "barcas.rio, dados AIS via AISStream"). Os dados derivam de sinais AIS públicos e vêm sem garantia.
- Não há credenciais nem dados pessoais nos arquivos.

## Cuidados ao usar

- O AIS chega com falhas e intervalos (em geral 1 a 5 minutos). Horários de partida e chegada são aproximados, na ordem de 1 a 2 minutos.
- Viagens são **detectadas automaticamente**: a barca para numa estação (menos de 1 nó, a até 350 m do ponto da estação) e depois para em outra. Viagens fora do tempo plausível para a rota (por exemplo, a barca que andou por aí ou foi e voltou sem parar numa estação) e viagens com sinal ruim ficam de fora ou com `dados_confiaveis = nao`.
- **Reposicionamento:** Charitas ↔ Arariboia não é linha comercial, só deslocamento da barca sem passageiros. Essas viagens estão em `viagens_barcas.csv` com `reposicionamento = sim` (6 casos); filtre-as para análise da operação.
- Horários em UTC e em Brasília (UTC−3). As coordenadas são WGS84.
- As estações são pontos aproximados: Praça XV, Arariboia, Charitas, Cocotá e Paquetá.

## posicoes_barcas.csv (114.497 linhas)
Uma linha por posição AIS recebida.

| coluna | descrição |
|---|---|
| mmsi | identificador AIS da embarcação |
| barca | nome da barca (pela lista de MMSI conferidos pelo projeto) |
| timestamp_utc | momento do recebimento (ISO 8601, UTC) |
| timestamp_brasilia | o mesmo, em horário de Brasília |
| epoch_s | segundos desde 1970 (UTC) |
| latitude, longitude | graus decimais, WGS84 (6 casas) |
| velocidade_nos | velocidade sobre o fundo (SOG) informada pelo AIS, em nós |
| rumo_graus | rumo sobre o fundo (COG), graus, 0 a 360 |

## viagens_barcas.csv (843 viagens, 837 comerciais + 6 reposicionamentos)
Uma linha por travessia entre duas estações.

| coluna | descrição |
|---|---|
| barca, mmsi | embarcação |
| origem, destino | estações |
| partida_utc / partida_brasilia | último momento parado na origem |
| chegada_utc / chegada_brasilia | primeira posição parada no destino |
| duracao_min | chegada − partida, em minutos |
| distancia_percorrida_km | soma das distâncias entre posições consecutivas (subestima se faltarem posições) |
| velocidade_media_nos | distância percorrida ÷ duração, em nós (inclui manobras de saída e atracação) |
| velocidade_media_sog_nos | média da velocidade (SOG) informada nas posições da viagem |
| velocidade_maxima_nos | maior SOG na viagem |
| tempo_parado_origem_antes_da_partida_min | quanto tempo a barca ficou parada na estação de origem antes de sair (a partir da primeira posição parada vista, sem buraco de sinal maior que 15 min) |
| tempo_parado_destino_apos_chegada_min | quanto ficou parada no destino depois de chegar, até voltar a andar |
| tempo_espera_para_atracar_min | tempo com menos de 1 nó, a até 1,5 km do destino e fora do raio da estação (350 m), antes de atracar. 0 quando não esperou |
| n_posicoes | posições AIS recebidas na viagem |
| dados_confiaveis | `sim` se há ao menos 4 posições, 8 min ou mais de duração e velocidade média até 30 nós; senão `nao` (14 viagens) |
| reposicionamento | `sim` para Charitas ↔ Arariboia (sem passageiros); `nao` nas demais |

## paradas_estacoes.csv (3.616 paradas)
Período contínuo da barca parada (menos de 1 nó) numa estação. Inclui paradas longas, como a noite ou a manutenção.

| coluna | descrição |
|---|---|
| barca, mmsi, estacao | embarcação e estação |
| inicio_utc/_brasilia, fim_utc/_brasilia | primeira e última posição do período |
| duracao_min | fim − início, em minutos |
| n_posicoes | posições no período |

## resumo_por_barca.csv
Uma linha por barca, com período de dados, dias com dados, número de posições e viagens comerciais, velocidade média, horas navegando em viagens, horas e mediana das paradas em estações, minutos de espera para atracar e número de reposicionamentos.

## Como foi gerado
Posições lidas da tabela `posicoes` do banco do coletor (campos: mmsi, ts, lat, lon, sog, cog) e arredondadas (lat/lon a 6 casas, velocidade e rumo a 0,1). Viagens, paradas e esperas calculadas pelo mesmo segmentador usado na previsão de chegada do barcas.rio (`coletor/previsao.py`).

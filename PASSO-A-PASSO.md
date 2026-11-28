# Barcas na internet sem pagar e sem computador ligado

## O que cada parte faz

| Parte | Serviço | Função |
|---|---|---|
| Coletor (`coletor/`) | Render, plano Free | ouve o AIS, aprende as viagens e guarda os dados |
| Site (`public/` e `api/`) | Vercel, plano Hobby | o mapa |
| Fila e resumo | Upstash Redis | posições recentes e o que o site mostra |
| Histórico | Neon | todas as posições, enviadas 4 vezes por dia |
| Despertador | cron-job.org | acessa o coletor a cada 5 minutos |

## Limitações do que é gratuito

- O Render **adormece** o serviço após 15 minutos sem acessos. O despertador evita
  isso. Não consegui ler os termos do Render para saber se essa prática é
  permitida: **leia render.com/terms antes**. O serviço pode ser suspenso.
- O Render pode **reiniciar** o coletor a qualquer momento, pode suspender
  serviços gratuitos com muito tráfego de saída e recomenda não usar o plano
  gratuito em produção. Podem ocorrer falhas na coleta.
- A **Vercel Hobby** é só para uso pessoal ou não comercial. Os termos permitem
  usar o conteúdo do projeto para treinar modelos de IA; procure a opção de
  recusar nas configurações.
- Confira os termos do **AISStream** sobre mostrar os dados num site público.
- Não cadastre forma de pagamento no Render se quiser garantia de não ser cobrado
  por tráfego: sem ela, o serviço é suspenso quando a cota acaba.

## Passo a passo (tudo pelo navegador)

Crie as contas nos planos gratuitos. **As chaves e senhas são digitadas só nos
painéis dos serviços**: não as coloque em arquivos nem em conversas.

### 1. GitHub
Crie um repositório **privado**. Em "uploading an existing file", arraste **o
conteúdo** da pasta extraída (não a pasta em si), para que `render.yaml` e
`vercel.json` fiquem na raiz. Confirme o envio.

### 2. Upstash
Crie um banco **Redis** no leste dos EUA. Na página do banco, na parte REST,
anote a URL, o token e o token somente leitura ("Read-Only").

### 3. Neon
Crie um projeto na região do leste dos EUA e copie a **connection string**
(começa com `postgresql://`).

### 4. AISStream
Crie uma **chave nova**, só para este site.

### 5. Render (coletor)
Escolha "New > Blueprint", conecte o repositório e preencha o que for pedido:

| Variável | Valor |
|---|---|
| `AISSTREAM_API_KEY` | a chave nova |
| `UPSTASH_REDIS_REST_URL` | URL do Upstash |
| `UPSTASH_REDIS_REST_TOKEN` | token do Upstash (o completo) |
| `DATABASE_URL` | connection string do Neon |

Confirme que o plano é **Free** e crie. Nos logs, o esperado:

    [nuvem] 1400 posições iniciais levadas ao banco
    [nuvem] histórico carregado: 1400 posições
    [conectado]

(os números variam; a primeira linha só aparece na primeira partida)

Copie o endereço do serviço, algo como `https://barcas-coletor.onrender.com`.

### 6. Despertador
Em cron-job.org, crie uma tarefa com o endereço do coletor seguido de `/saude`,
**a cada 5 minutos**. Ative o aviso por e-mail em caso de falha.

### 7. Vercel (site)
"Add New > Project", importe o repositório, "Framework Preset": **Other**. Antes
do deploy, em "Environment Variables", acrescente:

| Variável | Valor |
|---|---|
| `UPSTASH_REDIS_REST_URL` | URL do Upstash |
| `UPSTASH_REDIS_REST_READ_ONLY_TOKEN` | token **somente leitura** |

Faça o deploy e abra o endereço. O mapa aparece em até um minuto.

Depois que o site funcionar, desligue os painéis dos computadores: cada um abre
outra conexão com o AISStream.

## Consumo estimado (confira nos painéis)

| Item | Estimativa por mês | Limite gratuito consultado |
|---|---|---|
| Horas no Render | 744 | 750 (somando todos os seus serviços gratuitos) |
| Tráfego de saída do Render | 1 a 2,5 GB | 5 GB |
| Comandos no Redis | até cerca de 300 mil | 500 mil |

As visitas vindas de várias regiões aumentam o consumo do Redis. Se faltar cota,
aumente `BARCAS_INTERVALO_S` no Render.

## Se algo der errado

| Sintoma | O que ver |
|---|---|
| Site mostra "sem resposta do site" | o coletor ainda não publicou: logs do Render |
| "Dados sem atualização" | o coletor dormiu ou parou: despertador e logs do Render |
| `Falta a variável ...` | cadastre a variável e faça novo deploy |
| `[erro]` nos logs | chave do AISStream recusada |
| Erro 404 em `/estado` na Vercel | a função em `api/` não foi publicada: envie a mensagem do deploy |

Numa atualização, o coletor antigo ainda roda por cerca de um minuto, e o novo
espera. Se um coletor cair de repente, o próximo assume em cerca de 90 segundos,
e podem se perder as posições do último minuto.

**Não apague a fila do Redis** (`barcas:fila`): ali estão posições ainda não
enviadas ao Neon.

Linhas das barcas: © colaboradores do OpenStreetMap (ODbL).

# mimorag

**Novo:** [Arquitetura e uso do RAG antes da leitura](ARQUITETURA.md). Use `-ProjetoRag` para ativar a busca MCP no projeto. `RESULTADOS-RAG-V2.json` compara as três rotas com a CLI oficial.
Proxy local sem dependências externas de Python. Feito para o **Xiaomi MiMo Code** (não CUDA, não precisa de GPU). É um redutor conservador de contexto: não tenta comprimir tudo.

**Versão 0.3.0:** teste contrabalançado [de tokens reais da Xiaomi](EVIDENCIAS.md), [histórico de versões](CHANGELOG.md) e [processo de releases](VERSIONAMENTO.md).
O projeto não é afiliado à Xiaomi.

## Benchmark real na API Xiaomi

Em um benchmark controlado com `mimo-v2.6-pro`, o RAG reduziu em **83,8% os tokens de entrada** frente ao envio direto. A API da Xiaomi retornou as contagens no campo `usage`.

| Modo | Tokens de entrada | Tokens totais | Redução de entrada vs. direto |
| --- | ---: | ---: | ---: |
| Direto | 11.997 | 12.016 | — |
| Só proxy | 3.885 | 3.904 | 67,6% |
| RAG + proxy | 1.947 | 1.966 | **83,8%** |

**Metodologia:** seis casos sintéticos, três modos para cada caso e 18 chamadas reais no total, sem streaming. A ordem dos três modos foi contrabalançada pelas seis permutações possíveis. As **18 respostas foram exatas**; a saída somou 19 tokens em cada modo e o provedor reportou zero tokens de entrada servidos por cache. O RAG enviou trechos recuperados localmente; não mediu turnos extras nem a seleção automática da ferramenta pela CLI.

O RAG poupou **10.050 tokens de entrada** frente ao direto, **49,9%** frente ao proxy sozinho e **83,6%** no total de entrada e saída frente ao direto. São resultados deste benchmark, não uma projeção de créditos, preço ou ganho em qualquer projeto real. O teste de bytes com inferência simulada abaixo é separado.

Para reproduzir, use `mimorag provar --live --confirm-paid` com o plano e o modelo da sua conta, como no começo rápido. O teste pode consumir até 18 chamadas de inferência.

### Começo rápido

1. Instale Node.js 18+, Python 3.10+ e Xiaomi MiMo Code.
2. Instale o pacote `.tgz` com npm na seção abaixo.
3. Na raiz do projeto Git, rode `mimorag start --repo . --plan token-sgp --model mimo-v2.6-pro`. Troque o plano pela região do seu painel. Para API avulsa use `--plan api`.
4. Para auditar os tokens recebidos da Xiaomi, rode `mimorag provar --live --confirm-paid --plan token-sgp --model mimo-v2.6-pro --output RESULTADO-XIAOMI.json`. Usa até **18 chamadas reais** (6 casos × 3 modos), com chave digitada no terminal ou em variável local segura. Para simulação sem credencial, rode apenas `mimorag provar`.

## Correção 0.2.1 para Windows

- Fecha explicitamente conexões SQLite e tenta novamente a limpeza quando o arquivo está em uso. Se outro processo mantiver o bloqueio, o aviso não invalida o encerramento e não afeta o repositório ou o histórico do MiMo.
- Para retomar pelo proxy: `mimorag start --repo . --plan token-sgp --model mimo-v2.6-pro --session ses_ID`. Use o plano/cluster do painel, não a região em que você está fisicamente.
- No Token Plan, a chave é `tp-` ou `ttp-` e o plano do comando é `token-sgp`, `token-ams` ou `token-cn`. A chave `sk-` e `--plan api` são para a API avulsa. O launcher detecta a troca desses tipos antes de conectar; não tenta inferir o cluster.
- Validação: testes de bloqueio temporário e persistente simulados em Linux, incluindo preservação do resultado ao sair. A atualização não foi executada no Windows do usuário.

## Instalar e chamar com mimorag

Pacote npm local. Requisitos: Node.js 18+, Python 3.10+ e Xiaomi MiMo Code.
O arquivo `mimorag-0.3.0.tgz` é o pacote instalável (não extraia o tarball).

```powershell
npm install -g .\mimorag-0.3.0.tgz
mimorag --version
mimorag teste-local
```

Sem instalar globalmente, com o tarball na pasta atual:

```powershell
npx --package .\mimorag-0.3.0.tgz -- mimorag --help
```

Depois da instalação, no diretório do projeto:

```powershell
mimorag start --repo . --plan api --model mimo-v2.6-pro
```

Teste dos três modos na Xiaomi, com confirmação (três chamadas):

```powershell
mimorag testar --plan api --model mimo-v2.6-pro --output ABC.json
```

Para desinstalar: `npm uninstall -g mimorag`. O launcher não publica nada,
não muda seu login e cria uma configuração temporária. Se o Windows ainda
não reconhecer `mimorag`, reabra o terminal e confira o diretório
reportado por `npm prefix -g` no PATH. Se a política do PowerShell bloquear
o shim .ps1 do npm, tente `mimorag.cmd --help`.

## Medição da v2 (sem cobrança)

| Xiaomi MiMo Code 0.1.18, sessão controlada | Bytes enviados |
|---|---:|
| Leitura normal, sem proxy de contexto | 123.980 |
| Só proxy de contexto (v1) | 95.018 |
| Busca local primeiro + proxy (v2) | 68.166 |

Foram quatro chamadas em cada coluna, mesma resposta exata. Nesta tarefa
o RAG reduziu **28,26%** do tráfego adicional sobre a v1 e **45,02%**
comparado ao direto. A CLI e a ferramenta MCP foram reais; o destino de
inferência foi simulado e selecionou o uso das ferramentas. Não é uma
medição de tokens da Xiaomi ou da frequência com que o modelo escolhe
buscar sozinho. Fonte dos números: `RESULTADOS-RAG-V2.json`.

## Referência do proxy original, sem consumir sua quota

Teste A/B com o binário publicado pela Xiaomi, **MiMo Code 0.1.18**, duas leituras reais da CLI, quatro chamadas por sessão (incluindo a geração de título), respostas em SSE. O destino de inferência foi um **simulador local**, que só respondia corretamente se encontrasse o valor literal no trecho enviado.

| Métrica | Sem compactação | Com compactação | Redução |
|---|---:|---:|---:|
| Bytes de entrada, sessão inteira | 123.980 | 95.018 | 23,36% |
| Bytes de entrada, última chamada | 51.174 | 22.230 | 56,56% |
| Unidades lexicais estimadas, sessão inteira | 30.286 | 23.255 | 23,22% |

A resposta foi `11` nos dois modos. Três fixtures isoladas também passaram via HTTP (JSON e SSE), mas com contexto sintético mais repetitivo: consulte `RESULTADOS-OFFLINE.json`. Os números de bytes são medidos no tráfego; **unidades lexicais não são tokens faturados da Xiaomi**. O simulador não executa um LLM nem prova qualidade geral. O teste da CLI foi no Linux; o script de inicialização é para PowerShell no Windows e não foi executado nesse Windows.

## Alternativa: rodar o script PowerShell no Windows

Pré-requisitos: Python 3.10 ou posterior (`python --version`), MiMo Code e chave da Xiaomi. Abra o PowerShell no diretório do **seu projeto**, extraia este ZIP para uma pasta conhecida e ajuste os caminhos:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Ferramentas\mimo-rag-proxy\Iniciar-MiMoRAG.ps1" -Plan api -Model "mimo-v2.6-pro"
```

- `-Plan api` é a API avulsa. Para Token Plan, use `token-cn`, `token-sgp` ou `token-ams`, conforme a URL do painel. Selecione um ID exato disponível no seu plano; o comando traz um exemplo.
- Se o seu binário não está no PATH, acrescente `-MimoExe "C:\caminho\mimo.exe"`. Se o Python está em outro local, use `-PythonExe "C:\caminho\python.exe"`.
- Digite a chave no prompt oculto, não no chat. Não é necessário redefinir o login global. O script inicia um processo local, cria a config temporária para o provedor `mimorag` via `MIMOCODE_CONFIG`, seleciona esse modelo e restaura as variáveis ao fechar. A chave da Xiaomi vai só ao proxy, não ao processo da CLI iniciado pelo script.
- O proxy deve estar no mesmo computador da CLI (`127.0.0.1:8798`). Sem interceptação TLS, sem modificar `HTTP_PROXY`/PATH, sem suporte ao modo Auto/OAuth como destino. Ele usa a chave própria do plano da Xiaomi. Se a porta estiver ocupada, use `-Port 8799`.
- Para começar em observação, use `-Mode observe`: registra a economia estimada, mas envia a entrada original. `-Mode off` é o controle. O padrão é `-Mode on`.

## Medir os tokens reais da sua conta

Rode o mesmo comando **com `-SomenteProxy`**, digite a chave no prompt e então confirme o teste digitando `A`. Ele faz **duas chamadas reais** (uma por modo), com dados de teste, sem mandar código do seu projeto. Consulte o JSON `AB-*.json` criado na pasta da ferramenta. O A/B só passa se o valor retornado for o esperado nos dois modos e houver redução de `usage.prompt_tokens`.

Confira também `usage.total_tokens` e `prompt_tokens_details.cached_tokens` para entender o gasto do seu plano. Entrada menor não garante redução equivalente na fatura: cache, saída, raciocínio e regras do plano também contam. Se o teste falhar ou não houver redução, não trate a economia como validada. Em trabalho real, compare sessões iniciadas com contextos equivalentes e o uso no painel. A métrica `input_lexical_*` é apenas aproximação; `usage`, quando retornado, vem do provedor.

## Como preserva o contexto

- Só considera resultados longos de ferramentas de leitura e busca conhecidas (`read`, `grep` etc.), anteriores à rodada mais recente. Indexa blocos de linhas em memória por requisição, ranqueia com SQLite FTS5/BM25 e envia excertos **literais**, com marcação explícita das omissões. Se SQLite não incluir FTS5, a compactação cai para comparação lexical local.
- Mantém instruções, mensagens do usuário/assistente, nomes, argumentos e IDs das ferramentas. Imagens, execução de shell, blocos com cache explícito, resultados sem correspondência e pedidos de contexto integral passam inteiros. Pode perder informação de textos cortados; peça leitura integral ou use `-Mode off` ao fazer revisão exaustiva ou quando a ação depender de um arquivo inteiro.
- Não adiciona uma chamada de IA para resumir. Por padrão não grava prompts nem resultados. Arquivos de métricas guardam tamanho, duração, modo, código HTTP e campos numéricos de uso. A CLI do MiMo ainda pode manter seu histórico normal.
- O tráfego autorizado continua chegando ao endpoint oficial Xiaomi. O proxy não faz anonimização ou DLP. Não exponha a porta para a rede. Garantias se limitam a escuta local, autenticação local, destinos Xiaomi fixos e ausência de redirecionamento/retentativa no proxy.

## RAG opcional do repositório

Por padrão o proxy não lê seus arquivos, exceto o que a CLI coloca na requisição. Se quiser um índice **local** para consulta sob demanda, rode:

```powershell
python .\rag.py --db "$env:LOCALAPPDATA\mimorag-projeto.sqlite" index "C:\Projetos\meu-jogo"
python .\rag.py --db "$env:LOCALAPPDATA\mimorag-projeto.sqlite" search "BoneAttachment3D Socket_Hand_R"
```

Use o caminho real do projeto. Modo padrão indexa arquivos rastreados por Git. `--scan` só deve ser usado numa árvore autorizada: inclui não rastreados e não interpreta `.gitignore`. O índice ignora nomes, pastas e padrões de segredo comuns, mas o filtro não é garantia. Reindexe após mudar arquivos. O SQLite guarda trechos em texto local; não compartilhe o banco. O resultado da busca só chega ao modelo se você ou o agente o usar explicitamente.

## Teste grátis do pacote

```powershell
python .\test_context.py
python .\bench.py
python .\bench_mimocode.py --binary "C:\caminho\mimo.exe"
```

O último é o teste opcional da CLI, usa diretório temporário com arquivos artificiais e um provedor de teste, sem credenciais. Pode consultar metadados próprios do MiMo se a distribuição da CLI o fizer, mas o chat da prova roda só no host local. Rode em uma cópia descartável se preferir.

## Fontes oficiais
- [MCP: servidor local por stdio](https://ts.sdk.modelcontextprotocol.io/v2/serving/stdio)
- [Xiaomi MiMo Code: provedor OpenAI compatível customizado](https://github.com/XiaomiMiMo/MiMo-Code)
- [Xiaomi: endpoint e uso em Chat Completions](https://mimo.mi.com/docs/en-US/api/chat/openai-api-post)
- [Xiaomi: clusters e autenticação do Token Plan](https://mimo.mi.com/docs/en-US/tokenplan/Token%20Plan/quick-access)

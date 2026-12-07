# MiMo RAG Proxy v2: buscar antes, compactar depois

```text
Projeto local (arquivos Git selecionados)
    └─ indexação local -> SQLite FTS5 (caminho, linha, trecho, versão)
                                        ↑ busca de símbolo via MCP stdio
MiMo Code -> recebe só alguns trechos --┘
    └─ próxima chamada -> proxy local -> MiMo Xiaomi
                          └─ recorta resultados antigos longos elegíveis
```

**Na prática:** pergunte “onde está `THRUST_IMPACT_FRAME`?”. Em vez de abrir
um arquivo inteiro, o MiMo tem uma ferramenta de busca local para encontrar
o símbolo. Ela devolve o caminho e algumas linhas literais. Se faltarem
evidências ou a tarefa envolver edição, o agente deve conferir o arquivo
atual, lendo só as linhas necessárias. Arquivos que mudaram de tamanho ou
data desde a indexação não são usados como resposta.

**RAG (retrieval-augmented generation)** é entregar ao modelo a informação
buscada, quando ele precisa dela. O índice é uma busca textual (BM25/FTS5
com preferência por identificadores exatos), não um banco vetorial. Para
código, símbolos, nomes de arquivos e mensagens de erro são bons pontos de
partida. Não precisa gerar embeddings, rodar GPU ou gastar tokens para
indexar. Conceitos vagos e sinônimos podem exigir uma busca mais específica.

**A parte que economiza antes:** a tarefa pode terminar sem mandar o arquivo
inteiro. Há uma chamada de ferramenta local, sem uma chamada extra de LLM
só para resumir; ainda existe o ciclo normal de ferramenta da CLI. O modelo
pode escolher a leitura normal, dependendo da tarefa e das instruções.
**A parte que economiza depois:** o proxy original trabalha sobre o histórico
de resultados longos de leitura, preservando a rodada mais recente e casos
que pedem contexto integral. Isso ajuda se o agente abrir arquivos grandes
mesmo com a busca disponível.

Não é um cache de respostas e não é memória semântica de conversas. O
benchmark mede o ganho de **usar** a busca, não a frequência com que o modelo
vai escolhê-la naturalmente.

## Ativar no Windows

A partir da pasta do projeto, ajuste o caminho do script e o plano/modelo:

```powershell
$kit = 'C:\Ferramentas\mimo-rag-proxy-v2'
powershell -NoProfile -ExecutionPolicy Bypass -File "$kit\Iniciar-MiMoRAG.ps1" -ProjetoRag "$PWD" -Plan api -Model "mimo-v2.6-pro"
```

- Com `-ProjetoRag`, o launcher cria o índice temporário e registra a
  ferramenta local `mimoragrepo_buscar` só nesta execução. Sem a opção, o
  comportamento é o proxy anterior. O MiMo Code normalmente pode mostrar
  a ferramenta em `mimo mcp` quando iniciado com a mesma configuração.
- Padrão: arquivos de código/texto rastreados pelo Git, nenhum binário,
  cache, arquivo com padrão comum de segredo ou caminho fora da raiz. O
  índice usa o conteúdo do disco, inclusive alterações ainda não
  commitadas em arquivos já rastreados. Se arquivos sensíveis existirem
  no Git, não aponte o índice para eles. O filtro não é uma garantia de
  detecção de segredo. Só trechos recuperados entram no contexto, mas a
  CLI ainda tem suas próprias ferramentas de arquivo.
- `-IncluirForaDoGit` é explícito para pastas sem Git: inclui arquivos
  não rastreados e não interpreta `.gitignore`. Use apenas em uma pasta
  selecionada e apropriada para o provedor.
- `-TetoRag 1250` é o limite em caracteres por busca, não tokens. Menor
  pode exigir mais chamadas; maior custa mais se o texto for enviado.
- O índice temporário é atualizado ao iniciar a sessão, não em segundo
  plano. Se editou bastante, reinicie para atualizar. O banco é removido
  ao encerrar normalmente. O script não altera a configuração global.

## Validar a economia real

Execute o launcher com `-SomenteProxy` e escolha **B**. Isso autoriza
**três chamadas** na sua conta: contexto original, proxy sozinho e
contexto previamente reduzido por busca local. Usa um projeto sintético,
sem código seu. Compare `usage.prompt_tokens`, `total_tokens` e
`cached_tokens` no `ABC-*.json`. As três respostas também precisam
coincidir com o valor esperado. Escolher **A** mantém o A/B anterior
de duas chamadas. `-Plan token-sgp`, `token-ams` ou `token-cn` é usado
para Token Plan conforme a URL do painel Xiaomi.

Para qualidade: use busca local para localizar/entender; leia blocos
adjacentes para editar; use o modo sem compactação ao fazer auditoria
ou comparação integral. Em produção o cache pode beneficiar o contexto
não modificado, então compare o painel, não somente o total bruto de
entrada. Nenhuma inferência Xiaomi foi faturada nos testes que acompanham
o pacote.

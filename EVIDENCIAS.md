# O que sabemos sobre a economia

## Tráfego com a CLI real e inferência simulada

Teste controlado com **Xiaomi MiMo Code 0.1.18**, quatro chamadas por modo e a mesma resposta do simulador. A integração usou HTTP/SSE e busca MCP local reais. A inferência foi simulada: esta tabela mede **bytes enviados**, não tokens faturados nem a qualidade do modelo em tarefas reais.

| Modo | Bytes enviados | Redução comparada com direto |
|---|---:|---:|
| Direto | 123.980 | — |
| Somente proxy | 95.018 | 23,36% |
| RAG antes da leitura + proxy | 68.166 | 45,02% |

O terceiro modo reduziu 28,26% frente ao proxy sozinho. Arquivos brutos sintéticos: [RESULTADOS-RAG-V2.json](RESULTADOS-RAG-V2.json). Para repetir com o binário oficial já instalado:

```powershell
mimorag testar-cli --binary (Get-Command mimo).Source
```

## Como demonstrar tokens reais

A prova ao vivo usa o campo `usage.prompt_tokens` do modelo Xiaomi, não uma estimativa por caracteres. Compare no mesmo modelo e conta: conteúdo integral, corte pelo proxy e recuperação por trechos. A prova contrabalança as ordens, usa fixtures sintéticas e só aceita a economia quando todas as respostas esperadas são preservadas. Compare também `total_tokens`, saída e `cached_tokens` quando disponíveis. Tokens totais, créditos e preço faturado não são necessariamente a mesma coisa.

Sem credenciais de teste no CI: nenhum segredo nem código privado do projeto é necessário. O JSON produzido não inclui chave, prompts, respostas em texto ou caminhos privados. **Ainda não há relatório real Xiaomi publicado**. Não use o resultado simulado como prova de faturamento.

```powershell
mimorag provar --live --confirm-paid --plan token-sgp --model mimo-v2.6-pro --output RESULTADO-XIAOMI.json
```

Troque a região pela URL fornecida pelo Token Plan; para API avulsa use `--plan api`. O teste real exige chave local e a opção de confirmação explícita; pode consumir até 18 chamadas de inferência da quota. Consulte [uso retornado pela API Xiaomi](https://mimo.mi.com/docs/en-US/api/chat/openai-api-post) e [endpoints do Token Plan](https://mimo.mi.com/docs/en-US/tokenplan/Token%20Plan/quick-access).

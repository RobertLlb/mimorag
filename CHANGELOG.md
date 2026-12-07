# Histórico de versões

As versões seguem SemVer: `MAJOR.MINOR.PATCH`.

## v0.3.0
- Teste repetível dos tokens retornados pela Xiaomi, com casos sintéticos, ordem contrabalançada e verificação da resposta.
- Guias de instalação, segurança e interpretação da evidência.
- CI sem chaves no Windows e Linux, e workflow de releases com pacote npm e SHA-256 (sem publicação automática no npm público).

## v0.2.1
- Fechamento explícito de conexões SQLite e tolerância a arquivos temporários bloqueados no Windows.
- Retomada de sessão pelo proxy e validação do tipo de chave de API versus Token Plan.
- Versão usada com sucesso pelo autor no Windows, conforme relato; isso não comprova consumo real de tokens.

## v0.2.0
- Comando global `mimorag`, pacote npm, busca local de código via MCP, proxy de contexto.
- Benchmark com CLI oficial e provedor simulado.

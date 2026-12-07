# Versionamento

- `main` é o ramo principal. Use uma branch por alteração.
- `package.json` é a fonte da versão. Atualize `CHANGELOG.md`, rode `npm test` e inspecione `npm pack --dry-run`.
- `PATCH` corrige um bug compatível; `MINOR` adiciona uma função compatível; `MAJOR` quebra a interface anterior.
- Faça uma tag anotada no commit da versão. Não reescreva tags existentes.
- O workflow de tag roda testes no Windows/Linux, verifica a correspondência com `package.json` e publica o `.tgz` e o SHA-256 nos GitHub Releases. Ele não publica no npm público.
- Se o GitHub Actions estiver desatualizado ou desligado, rode `npm test` e `npm pack` localmente e crie a release manualmente.

Exemplo de atualização depois dos testes:

```powershell
git add package.json CHANGELOG.md
git commit -m "Consolida a versão"
npm version patch -m "Release %s"
git push origin main
git push origin --tags
```

Antes de confirmar, revise o diff e não inclua credenciais, logs de sessões, bancos SQLite ou artefatos vindos de projetos privados. Os dados de teste do repositório são sintéticos. O repositório é público para inspeção; até que o mantenedor adote uma licença, `UNLICENSED` não concede licença geral de redistribuição.

#!/usr/bin/env node
'use strict';

const path = require('node:path');
const fs = require('node:fs');
const { spawnSync } = require('node:child_process');
const root = path.join(__dirname, '..');
const version = require('../package.json').version;
const [action, ...args] = process.argv.slice(2);

function usage() {
  console.log(`mimorag ${version}  |  Proxy local + RAG para Xiaomi MiMo Code

  mimorag start --repo . --plan api --model mimo-v2.6-pro
  mimorag start --model mimo-v2.6-pro --mode observe
  mimorag start --repo . --plan token-sgp --model mimo-v2.6-pro --session ses_ID
  mimorag testar --model mimo-v2.6-pro --plan api
  mimorag provar [--live --confirm-paid --plan token-sgp --model mimo-v2.6-pro]
  mimorag teste-local
  mimorag testar-cli --binary CAMINHO_DO_MIMO
  mimorag rag --db INDEX.sqlite index .
  mimorag rag --db INDEX.sqlite search "Socket_Hand_R"

Python 3.10+ e Node.js 18+. Com --repo, indexa arquivos Git rastreados.
Windows: --mimo pode indicar o caminho absoluto para mimo.exe.
MIMORAG_PYTHON pode indicar o executável do Python.
A chave Xiaomi é digitada no prompt oculto, não na linha de comando.`);
}

function findPython() {
  const requested = process.env.MIMORAG_PYTHON;
  const fallback = process.platform === 'win32' ? [['py','-3'],['python']] : [['python3'],['python']];
  const candidates = requested ? [[requested]] : fallback;
  for (const [bin,...opts] of candidates) {
    const r = spawnSync(bin, [...opts,'-c','import sys; print("MIMORAG_OK" if sys.version_info >= (3, 10) else "MIMORAG_OLD")'],
      {encoding:'utf8', timeout:4000, windowsHide:true});
    if (r.status === 0 && r.stdout.trim() === 'MIMORAG_OK') return [bin,opts];
  }
  console.error('mimorag: Python 3.10+ não encontrado. Instale o Python ou defina MIMORAG_PYTHON.');
  process.exit(2);
}

function run(py, opts, file, parameters) {
  const script = path.join(root,file);
  if (!fs.existsSync(script)) throw new Error('Arquivo do pacote ausente: '+file);
  const r = spawnSync(py,[...opts,script,...parameters],{
    stdio:'inherit',env:{...process.env,PYTHONUTF8:'1',PYTHONDONTWRITEBYTECODE:'1'}});
  if (r.error) {
    console.error('mimorag:',r.error.message);
    return 2;
  }
  return r.status ?? (r.signal === 'SIGINT' ? 130 : 2);
}

if (!action || action === '--help' || action === '-h') {
  usage();
} else if (action === '--version' || action === '-v') {
  console.log(version);
} else if (['start','testar','teste-local','testar-cli','rag','provar'].includes(action)) {
  const [py,opts] = findPython();
  let code = 0;
  if (action === 'start' || action === 'testar') code=run(py,opts,'launch.py',[action,...args]);
  if (action === 'provar') code=run(py,opts,'benchmark_proof.py',args);
  if (action === 'rag') code=run(py,opts,'repo_rag.py',args);
  if (action === 'testar-cli') code=run(py,opts,'bench_rag_mimocode.py',args);
  if (action === 'teste-local') {
    for (const f of ['test_context.py','test_rag_v2.py','test_launch.py','test_benchmark_proof.py','bench.py','benchmark_proof.py']) {
      code=run(py,opts,f,[]);
      if (code!==0) break;
    }
  }
  process.exitCode=code;
} else {
  console.error('mimorag: comando desconhecido:',action);
  usage();
  process.exitCode=2;
}

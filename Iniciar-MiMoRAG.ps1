[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Model,
    [ValidateSet('api','token-cn','token-sgp','token-ams')][string]$Plan='api',
    [ValidateSet('on','off','observe')][string]$Mode='on',
    [ValidateRange(1024,65535)][int]$Port=8798,
    [string]$PythonExe='python',
    [string]$MimoExe='',
    [string]$ProjetoRag='',
    [ValidateRange(500,2300)][int]$TetoRag=1250,
    [switch]$IncluirForaDoGit,
    [switch]$SomenteProxy
)
$ErrorActionPreference='Stop'
$Root=$PSScriptRoot
$Python=(Get-Command $PythonExe -ErrorAction Stop).Source
if (!$SomenteProxy -and !$MimoExe) {
    foreach ($name in @('mimo','mimocode')) {
        $found=Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) { $MimoExe=$found.Source; break }
    }
    if (!$MimoExe) { throw 'MiMo Code nao encontrado. Informe -MimoExe com o caminho do seu mimo.exe.' }
}
if ($Model -match '[\s"\x00-\x1f]') { throw 'ID de modelo invalido.' }
$oldKey=$env:MIMO_API_KEY
$oldLocal=$env:MIMO_RAG_LOCAL_KEY
$oldConfig=$env:MIMOCODE_CONFIG
$oldUtf=$env:PYTHONUTF8
$tmp=Join-Path ([IO.Path]::GetTempPath()) ('mimo-rag-'+[Guid]::NewGuid().ToString('N'))
$null=[System.IO.Directory]::CreateDirectory($tmp)
$server=$null
try {
    $env:PYTHONUTF8='1'
    if (!$env:MIMO_API_KEY) {
        $pw=Read-Host 'Chave Xiaomi MiMo (nao envie no chat)' -AsSecureString
        $env:MIMO_API_KEY=[System.Net.NetworkCredential]::new('', $pw).Password
    }
    if (!$env:MIMO_API_KEY) { throw 'Chave ausente.' }
    $env:MIMO_RAG_LOCAL_KEY=(& $Python -c 'import secrets; print(secrets.token_hex(24))').Trim()
    if ($LASTEXITCODE -ne 0 -or $env:MIMO_RAG_LOCAL_KEY.Length -ne 48) { throw 'Python 3 indisponivel.' }
    $listener=Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($listener) { throw "Porta $Port ocupada. Escolha outra com -Port." }
    $cfg=Join-Path $tmp 'mimo-rag-config.json'
    $confArgs=@($Model, $Port, $cfg)
    if ($ProjetoRag -and !$SomenteProxy) {
        $repo=(Resolve-Path -LiteralPath $ProjetoRag).Path
        $db=Join-Path $tmp 'repo-v2.sqlite'
        $argsRag=@('--db',$db,'index',$repo)
        if ($IncluirForaDoGit) { $argsRag+='--scan' }
        & $Python (Join-Path $Root 'repo_rag.py') @argsRag
        if ($LASTEXITCODE -ne 0) { throw 'Falha no indice local. Rode sem -ProjetoRag para usar somente o proxy.' }
        $confArgs+=@('--repo-db',$db,'--budget',$TetoRag)
    }
    & $Python (Join-Path $Root 'config.py') @confArgs
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao montar config temporaria.' }
    $runId=[Guid]::NewGuid().ToString('N')
    $metrics=Join-Path $Root ("metrics-$runId.jsonl")
    $arg=@(('"{0}"' -f (Join-Path $Root 'proxy.py')),'--plan',$Plan,'--model',$Model,'--port',$Port,'--mode',$Mode,'--metrics',('"{0}"' -f $metrics))
    $server=Start-Process -FilePath $Python -ArgumentList $arg -PassThru -NoNewWindow
    # The client only needs the local token; it must not inherit the API key.
    Remove-Item Env:MIMO_API_KEY -ErrorAction SilentlyContinue
    $ready=$false
    for ($i=0; $i -lt 30; $i++) {
        if ($server.HasExited) { break }
        try {
            $auth=@{Authorization=('Bearer '+$env:MIMO_RAG_LOCAL_KEY)}
            $m=Invoke-RestMethod -Uri "http://127.0.0.1:$Port/v1/models" -Headers $auth -TimeoutSec 1
            if ($m.data[0].id -eq $Model) { $ready=$true; break }
        } catch { Start-Sleep -Milliseconds 250 }
    }
    if (!$ready) { throw 'Proxy nao respondeu com este modelo e token.' }
    Write-Host "Metricas (sem prompts): $metrics"
    if ($SomenteProxy) {
        Write-Host 'A = A/B do proxy (2 chamadas); B = comparar direto, proxy e RAG (3 chamadas da sua quota); ENTER = sair.'
        $choice=Read-Host
        if ($choice -ieq 'A') {
            & $Python (Join-Path $Root 'bench.py') --live --port $Port --model $Model --output (Join-Path $Root "AB-$runId.json")
            if ($LASTEXITCODE -ne 0) { Write-Warning 'A/B nao confirmou economia com resposta preservada. Confira o JSON.' }
        } elseif ($choice -ieq 'B') {
            if ($Mode -ne 'on') { throw 'A comparacao entre os 3 modos exige -Mode on.' }
            & $Python (Join-Path $Root 'bench_live_rag.py') --port $Port --model $Model --output (Join-Path $Root "ABC-$runId.json")
            if ($LASTEXITCODE -ne 0) { Write-Warning 'O teste nao confirmou ganho adicional preservando a resposta. Confira o JSON.' }
        }
    } else {
        $env:MIMOCODE_CONFIG=$cfg
        & $MimoExe --model "mimorag/$Model"
        if ($LASTEXITCODE -ne 0) { Write-Warning "MiMo saiu com codigo $LASTEXITCODE." }
    }
} finally {
    if ($server -and !$server.HasExited) { Stop-Process -Id $server.Id -ErrorAction SilentlyContinue }
    $env:MIMO_API_KEY=$oldKey
    $env:MIMO_RAG_LOCAL_KEY=$oldLocal
    $env:MIMOCODE_CONFIG=$oldConfig
    $env:PYTHONUTF8=$oldUtf
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}

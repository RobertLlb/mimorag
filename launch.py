"""Portable npm wrapper: one loopback proxy, one temporary configuration."""
import argparse,getpass,json,os,re,secrets,shutil,sqlite3,subprocess,sys,tempfile,threading,time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from proxy import Proxy,PLANS
from config import client_config
from repo_rag import index
from bench_live_rag import run as real_benchmark

def check_key_plan(key,plan):
    if key.startswith(('tp-','ttp-')) and plan=='api':
        raise ValueError('Chave do Token Plan: use --plan token-sgp, token-ams ou token-cn conforme a URL do seu painel.')
    if key.startswith('sk-') and plan!='api':
        raise ValueError('Chave da API avulsa (sk-): use --plan api. Para usar os créditos do Token Plan, gere a chave tp-/ttp- no próprio plano.')

def cleanup_session(path):
    # Remove first the ephemeral client config (its local token already stopped working).
    # On Windows a child MCP process or another reader may take a moment to close SQLite.
    config=path/'mimorag.json'
    for delay in (0,.05,.10,.20,.40,.65):
        if delay:time.sleep(delay)
        try:
            config.unlink(missing_ok=True)
        except OSError:pass
        try:
            shutil.rmtree(path)
            return True
        except FileNotFoundError:
            if not path.exists():return True
        except OSError:pass
    print('mimorag: sessão encerrada. Um arquivo temporário ainda está aberto; '
          'a limpeza pode ser feita depois, quando o processo liberar o arquivo. '+str(path),file=sys.stderr)
    return False

def cli():
    p=argparse.ArgumentParser(description='MiMo Code via proxy de contexto e RAG local')
    p.add_argument('action',choices=('start','testar'))
    p.add_argument('--model',required=True,help='ID de um modelo disponível na sua conta Xiaomi')
    p.add_argument('--plan',choices=PLANS,default='api')
    p.add_argument('--port',type=int,default=8798)
    p.add_argument('--mode',choices=('on','off','observe'),default='on')
    p.add_argument('--mimo',help='Executável mimo ou mimocode')
    p.add_argument('-s','--session',help='ID da sessão MiMo a retomar sem sair do proxy')
    p.add_argument('--repo',type=Path,help='Projeto Git para habilitar a ferramenta MCP')
    p.add_argument('--scan',action='store_true',help='Indexar também fora do Git. Use apenas numa pasta selecionada.')
    p.add_argument('--budget',type=int,default=1250,help='Teto de caracteres por busca no índice')
    p.add_argument('--metrics',type=Path,help='Salvar métricas numéricas de sessão em JSONL')
    p.add_argument('--output',type=Path,help='Salvar o relatório A/B/C do teste ao vivo')
    p.add_argument('--confirmar',action='store_true',help='No teste, autoriza 3 chamadas reais sem perguntar')
    a=p.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,120}',a.model):
        p.error('ID de modelo inválido.')
    if not 1024<=a.port<=65535 or not 500<=a.budget<=2300:
        p.error('Porta ou teto de caracteres fora dos limites.')
    if a.session and (a.action!='start' or not re.fullmatch(r'ses_[A-Za-z0-9_-]{1,180}',a.session)):
        p.error('--session exige start e um ID ses_… válido.')
    if a.scan and not a.repo:p.error('--scan exige --repo.')
    if a.action=='testar' and a.mode!='on':p.error('A prova A/B/C exige --mode on.')
    executable=None
    if a.action=='start':
        if a.mimo:
            executable=shutil.which(a.mimo) or (str(Path(a.mimo).absolute()) if Path(a.mimo).is_file() else None)
        else:
            executable=shutil.which('mimo') or shutil.which('mimocode')
        if not executable:p.error('MiMo Code não encontrado; informe --mimo CAMINHO_DO_EXECUTÁVEL.')
    else:
        if not a.confirmar:
            if not sys.stdin.isatty():p.error('Teste ao vivo requer confirmação interativa ou --confirmar.')
            if input('Medir com três chamadas reais na sua conta Xiaomi? Digite SIM: ').strip().casefold()!='sim':
                print('Teste cancelado, nenhuma chamada feita.');return
    key=os.environ.get('MIMO_API_KEY')
    if not key and not sys.stdin.isatty():
        p.error('Sem terminal interativo para digitar chave; defina MIMO_API_KEY fora da linha de comando.')
    key=(key or getpass.getpass('Chave Xiaomi MiMo (não cole no chat): ')).strip()
    if not key or not all(33<=ord(c)<=126 for c in key):p.error('Chave inválida ou ausente.')
    try:check_key_plan(key,a.plan)
    except ValueError as e:p.error(str(e))
    local=secrets.token_hex(24)
    conf=SimpleNamespace(local_key=local,upstream_key=key,mode=a.mode,destination=urlsplit(PLANS[a.plan]),
                         model=a.model,min_chars=3600,budget=3000,keep_recent=1,timeout=180,metrics=a.metrics)
    db=None
    path=None
    try:
        path=Path(tempfile.mkdtemp(prefix='mimorag-'))
        with Proxy(('127.0.0.1',a.port),conf) as px:
            if a.repo and a.action=='start':
                db=path/'repo.sqlite'
                info=index(db,a.repo,a.scan)
                print('Índice local:',json.dumps(info,ensure_ascii=False),flush=True)
                if not info['arquivos']:
                    raise ValueError('Nenhum arquivo elegível no índice. Confira a raiz Git ou rode sem --repo.')
            th=threading.Thread(target=px.serve_forever,daemon=True);th.start()
            try:
                if a.action=='testar':
                    old=os.environ.get('MIMO_RAG_LOCAL_KEY')
                    os.environ['MIMO_RAG_LOCAL_KEY']=local
                    try:report=real_benchmark(a.port,a.model)
                    finally:
                        if old is None:os.environ.pop('MIMO_RAG_LOCAL_KEY',None)
                        else:os.environ['MIMO_RAG_LOCAL_KEY']=old
                    text=json.dumps(report,ensure_ascii=False,indent=2)
                    print(text)
                    if a.output:
                        with a.output.open('x',encoding='utf-8') as f:f.write(text+'\n')
                    return int(not report.get('resultado_preservado') or (report.get('reducao_prompt_tokens_pct_rag_vs_proxy') or 0)<=0)
                config=path/'mimorag.json'
                config.write_text(json.dumps(client_config(a.model,a.port,local,db,sys.executable,a.budget)),encoding='utf-8')
                env=os.environ.copy()
                env.pop('MIMO_API_KEY',None)
                env.pop('MIMOCODE_CONFIG_CONTENT',None)
                env['MIMOCODE_CONFIG']=str(config)
                local_hosts='127.0.0.1,localhost'
                env['NO_PROXY']=','.join(x for x in (env.get('NO_PROXY',''),local_hosts) if x)
                env['no_proxy']=','.join(x for x in (env.get('no_proxy',''),local_hosts) if x)
                print(f'mimorag local: http://127.0.0.1:{a.port}/v1',flush=True)
                args=[executable,'--model','mimorag/'+a.model]
                if a.session:args.extend(['-s',a.session])
                return subprocess.call(args,env=env)
            finally:
                px.shutdown();th.join()
    except KeyboardInterrupt:
        return 130
    except subprocess.CalledProcessError:
        print('mimorag: falha ao listar o Git. Confira a pasta ou escolha --scan de forma explícita.',file=sys.stderr)
    except (OSError,ValueError,sqlite3.Error) as e:
        print(f'mimorag: {e}',file=sys.stderr)
    finally:
        if path is not None:cleanup_session(path)
    return 2

if __name__=='__main__':raise SystemExit(cli())

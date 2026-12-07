"""Run the actual Xiaomi CLI against a sandboxed local deterministic provider."""
import argparse, json, os, subprocess, tempfile, threading, time, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from context import encoded, approx
from proxy import Proxy
from bench import project_text
from repo_rag import index

class Driver(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def do_POST(self):
        assert self.headers["api-key"]=="fake-provider-fixture" and not self.headers.get("Authorization")
        p=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        messages=p['messages']
        results=[m for m in messages if m.get('role')=='tool']
        query='Qual o valor de THRUST_IMPACT_FRAME? Responda só com o número.'
        assert any(query in str(m.get('content')) for m in messages if m.get('role')=='user')
        self.server.observed.append({
            'tool_messages':len(results),
            'rag_marker':any('[MIMO-RAG:' in str(m.get('content')) for m in results),
            'repo_marker':any('[RAG local:' in str(m.get('content')) for m in results),
            'request_body_bytes':int(self.headers['Content-Length']),
            'lex':approx(p),
            'last_tool_intact':bool(results and 'Confirmação auxiliar' in str(results[-1].get('content'))),
            'fact_in_tool':any('const THRUST_IMPACT_FRAME = 11;' in str(m.get('content')) for m in results),
        })
        fn=None
        title=not any(o.get('function',{}).get('name') in ('read','read_file','mcp_tool_use') for o in (p.get('tools') or []))
        if title:
            delta={'role':'assistant','content':'Teste de contexto'}
            stop='stop'
        elif len(results)<2:
            funcs={o['function']['name']:o['function'] for o in p.get('tools',[]) if isinstance(o.get('function'),dict)}
            if self.server.rag and not results:
                matches=[k for k in funcs if k.startswith('mimoragrepo') and k.endswith('buscar')]
                if matches:
                    tool=matches[0]
                    arguments={'query':'THRUST_IMPACT_FRAME'}
                elif 'mcp_tool_use' in funcs:
                    tool='mcp_tool_use'
                    arguments={'name':'mimoragrepo_buscar','arguments':{'query':'THRUST_IMPACT_FRAME'}}
                else:
                    self.send_error(400,'Local RAG tool missing');return
            else:
                matches=[k for k in funcs if k.lower() in ('read','read_file')]
                if not matches:
                    self.send_error(400,'No read tool');return
                tool=matches[0]
                properties=funcs[tool].get('parameters',{}).get('properties',{})
                key=next((k for k in ('filePath','path','file_path') if k in properties),'filePath')
                path=self.server.directory/('main.ts' if not results else 'meta.txt')
                arguments={key:str(path)}
            call={'index':0,'id':'call_fixture_'+str(len(results)),'type':'function',
                  'function':{'name':tool,'arguments':json.dumps(arguments)}}
            delta={'role':'assistant','tool_calls':[call]}
            fn=call
            stop='tool_calls'
        else:
            answer='11' if self.server.observed[-1]['fact_in_tool'] else 'MISS'
            delta={'role':'assistant','content':answer}
            stop='stop'
        basic={'id':'chatcmpl-'+str(len(self.server.observed)), 'created':int(time.time()),'model':p['model']}
        usage={'prompt_tokens':approx(p),'completion_tokens':6,'total_tokens':approx(p)+6}
        if p.get('stream'):
            basic['object']='chat.completion.chunk'
            body=b''.join(b'data: '+encoded({**basic,**x})+b'\n\n' for x in (
                {'choices':[{'index':0,'delta':delta,'finish_reason':None}]},
                {'choices':[{'index':0,'delta':{},'finish_reason':stop}]},
                {'choices':[],'usage':usage})) + b'data: [DONE]\n\n'
        else:
            msg=dict(delta);msg.setdefault('content',None)
            if fn:msg['tool_calls']=[{k:v for k,v in fn.items() if k!='index'}]
            body=encoded({**basic,'object':'chat.completion','choices':[{'index':0,'message':msg,'finish_reason':stop}],'usage':usage})
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream' if p.get('stream') else 'application/json')
        self.send_header('Content-Length',str(len(body)));self.end_headers()
        self.wfile.write(body)

def trial(binary, root, mode, rag=False):
    from config import client_config
    root.mkdir()
    project=root/'project';project.mkdir()
    (project/'main.ts').write_text(project_text('THRUST_IMPACT_FRAME','11'),encoding='utf-8')
    (project/'meta.txt').write_text('Confirmação auxiliar',encoding='utf-8')
    stub=ThreadingHTTPServer(('127.0.0.1',0),Driver)
    stub.directory=project;stub.observed=[];stub.rag=rag
    model='fixture-mimo';key='auth-local-integracao'
    cfg=SimpleNamespace(local_key=key,upstream_key='fake-provider-fixture',mode=mode,
        destination=urlsplit(f'http://127.0.0.1:{stub.server_port}/v1'),model=model,min_chars=3600,budget=3000,
        keep_recent=1,timeout=15,metrics=None)
    px=Proxy(('127.0.0.1',0),cfg)
    for server in (stub,px):
        threading.Thread(target=server.serve_forever,daemon=True).start()
    env=os.environ.copy()
    for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy'):
        env.pop(k,None)
    env.update({f'XDG_{k.upper()}_HOME':str(root/k) for k in ('data','cache','config','state')})
    for k in ('data','cache','config','state'):(root/k).mkdir()
    env.update(HOME=str(root),MIMOCODE_DISABLE_BUILTIN_SKILLS='true', MIMOCODE_DISABLE_AGENTS_SKILLS='true',
            OPENCODE_DISABLE_MODELS_FETCH='true',MIMOCODE_DISABLE_MODELS_FETCH='true',MIMOCODE_DISABLE_AUTOUPDATE='true',
            MIMOCODE_DISABLE_CLAUDE_CODE='true', NO_PROXY='127.0.0.1,localhost')
    path=root/'custom.json'
    db=None
    if rag:
        db=root/'repo.sqlite'
        index(db,project,True)
    config=client_config(model,px.server_port,key,repo_db=db,python_exe=sys.executable)
    config['permission']={'*':'deny','read':'allow','mimoragrepo_*':'allow'}
    path.write_text(json.dumps(config),encoding='utf-8')
    env['MIMOCODE_CONFIG']=str(path)
    try:
        proc=subprocess.run([str(binary),'run','--model','mimorag/'+model,'--format','json',
                             'Qual o valor de THRUST_IMPACT_FRAME? Responda só com o número.'],
                             env=env,cwd=project,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=100)
        if proc.returncode or len(px.records)<3 or not any('11'==str(x.get('part',{}).get('text','')).strip() for x in events(proc.stdout)):
            raise RuntimeError(json.dumps({'returncode':proc.returncode,'requests':stub.observed,'metrics':list(px.records),
                                           'output':proc.stdout[-3500:],'stderr':proc.stderr[-3000:]},ensure_ascii=False))
        return {'requests':stub.observed,'metrics':list(px.records)}
    finally:
        for server in (stub,px):
            server.shutdown();server.server_close()

def events(s):
    for line in s.splitlines():
        try:
            x=json.loads(line)
            if isinstance(x,dict):yield x
        except ValueError: pass

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--binary',type=Path,required=True)
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        off=trial(a.binary.resolve(),root/'off','off')
        on=trial(a.binary.resolve(),root/'on','on')
        first=trial(a.binary.resolve(),root/'rag','on',rag=True)
    off['requests'].sort(key=lambda x:x['tool_messages'])
    on['requests'].sort(key=lambda x:x['tool_messages'])
    first['requests'].sort(key=lambda x:x['tool_messages'])
    assert off['requests'][-1]['fact_in_tool'] and on['requests'][-1]['fact_in_tool']
    assert on['requests'][-1]['last_tool_intact']
    assert on['requests'][-1]['rag_marker'] and not off['requests'][-1]['rag_marker']
    assert first['requests'][-1]['repo_marker'] and first['requests'][-1]['fact_in_tool']
    assert first['requests'][-1]['last_tool_intact']
    rows=[]
    for mode,result in [('off',off),('somente_proxy',on),('rag_primeiro_e_proxy',first)]:
        rows.append({'modo':mode,'chamadas':len(result['requests']),'bytes_ultima':result['requests'][-1]['request_body_bytes'],
                     'bytes_total':sum(r['request_body_bytes'] for r in result['requests']),
                     'lex_ultima':result['requests'][-1]['lex'],
                     'lex_total':sum(r['input_lexical_sent'] for r in result['metrics'])})
    output={'teste':'CLI Xiaomi MiMo Code real; API de inferência simulada localmente',
            'resposta_preservada':'11','resultados':rows,'reducao_bytes_ultima_pct':round(100*(1-rows[1]['bytes_ultima']/rows[0]['bytes_ultima']),2),
            'reducao_bytes_total_pct_vs_direto':round(100*(1-rows[2]['bytes_total']/rows[0]['bytes_total']),2),
            'reducao_bytes_total_pct_vs_so_proxy':round(100*(1-rows[2]['bytes_total']/rows[1]['bytes_total']),2),
            'reducao_bytes_ultima_pct_rag_vs_direto':round(100*(1-rows[2]['bytes_ultima']/rows[0]['bytes_ultima']),2)}
    report=json.dumps(output,ensure_ascii=False,indent=2)
    print(report)
    if a.output:a.output.write_text(report+'\n',encoding='utf-8')

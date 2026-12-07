"""Wire-level A/B fixture (offline) and opt-in real provider billing check."""
import argparse
import json
from pathlib import Path
import os
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from types import SimpleNamespace
import threading
import time
from urllib.parse import urlsplit
from context import encoded, compact, approx
from proxy import Proxy

FIXTURES=[
 ('godot','THRUST_IMPACT_FRAME','11','Qual o valor de THRUST_IMPACT_FRAME? Responda só com o número.'),
 ('python','CHUNK_BUDGET_DEFAULT','3000','Qual o valor de CHUNK_BUDGET_DEFAULT? Responda só com o número.'),
 ('typescript','InventorySlotLimit','25','Qual o valor de InventorySlotLimit? Responda só com o número.')
]
def project_text(term,value,short=False):
    parts=[f'// module ({i})\nconst module_option_{i:03d} = {i}; // parâmetros auxiliares usados no módulo.\n' for i in range(56 if short else 290)]
    parts[len(parts)//2]+=f'const {term} = {value}; // parâmetro solicitado\n'
    return ''.join(parts)
def fixture(model,case=FIXTURES[0],short=False,stream=False,question=None):
    name,term,answer,q=case
    m={'model':model,'stream':stream,'messages':[
        {'role':'system','content':'Responda usando o arquivo lido. Não execute ferramentas novas.'},
        {'role':'user','content':question or q},
        {'role':'assistant','content':None,'tool_calls':[{'id':'call_historico','type':'function','function':{'name':'read','arguments':'{"path":"params.txt"}'}}]},
        {'role':'tool','tool_call_id':'call_historico','content':'<path>params.txt</path>\n<type>file</type>\n<content>\n'+project_text(term,answer,short)+'</content>'},
        {'role':'assistant','content':None,'tool_calls':[{'id':'call_recente','type':'function','function':{'name':'read','arguments':'{"path":"metadata.txt"}'}}]},
        {'role':'tool','tool_call_id':'call_recente','content':'Versão da cena: 1. Finalize a resposta numérica solicitada.'}],
        'tools':[{'type':'function','function':{'name':'read','description':'Leitura do arquivo local.','parameters':{'type':'object','properties':{'path':{'type':'string'}},'required':['path']}}}]}
    if stream:m['stream_options']={'include_usage':True}
    return m

def request(port,key,payload,bypass=False):
    client=http.client.HTTPConnection('127.0.0.1',port,timeout=180)
    head={'Authorization':'Bearer '+key,'Content-Type':'application/json'}
    if bypass:head['X-MiMo-RAG']='0'
    try:
        client.request('POST','/v1/chat/completions',body=encoded(payload),headers=head)
        r=client.getresponse()
        return r.status, r.read(), r.getheader('X-MiMo-RAG-Request')
    finally:client.close()

class Stub(BaseHTTPRequestHandler):
    """Stub only answers with a known literal if it survived in forwarded content."""
    def log_message(self,*a):pass
    def do_POST(self):
        assert self.path=='/v1/chat/completions'
        assert not self.headers.get('Authorization')
        assert self.headers['api-key']=='fixture-upstream-not-real'
        raw=self.rfile.read(int(self.headers['Content-Length']))
        p=json.loads(raw); found=None
        for case in FIXTURES:
            _,term,val,q=case
            if p['messages'][1]['content']==q and f'const {term} = {val};' in raw.decode():
                found=val
        msg=found or 'MISS'
        u={'prompt_tokens':approx(p),'completion_tokens':1}
        self.server.requests.append(p)
        sse=p.get('stream')
        if sse:
            body=(b'data: '+encoded({'choices':[{'index':0,'delta':{'content':msg}}]})+b'\n\n'
                +b'data: '+encoded({'choices':[],'usage':u})+b'\n\ndata: [DONE]\n\n')
        else:
            body=encoded({'choices':[{'message':{'content':msg}}],'usage':u})
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream' if sse else 'application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

def wait_rec(px,req):
    for _ in range(400):
        with px.lock:
            rec=next((x for x in px.records if x['id']==req),None)
        if rec:return rec
        time.sleep(.005)
    raise AssertionError('metrics missing')

def run_offline():
    model='fixture-mimo'
    upstream=ThreadingHTTPServer(('127.0.0.1',0),Stub);upstream.requests=[]
    cfg=SimpleNamespace(local_key='fixture-proxy-not-real',upstream_key='fixture-upstream-not-real',
                        mode='on',destination=urlsplit(f'http://127.0.0.1:{upstream.server_port}/v1'),
                        model=model,min_chars=3600,budget=3000,keep_recent=1,timeout=12,metrics=None)
    px=Proxy(('127.0.0.1',0),cfg)
    for app in (upstream,px):
        threading.Thread(target=app.serve_forever,daemon=True).start()
    report={}
    try:
        for idx,case in enumerate(FIXTURES):
            label,term,answer,q=case
            p=fixture(model,case,stream=idx%2==1)
            b1,b0=(),()
            for bypass in (True,False):
                status,body,r=request(px.server_port,cfg.local_key,p,bypass)
                assert status==200
                assert ('"content":"'+answer+'"').encode() in body
                assert b'[DONE]' in body if p['stream'] else True
                rec=wait_rec(px,r)
                assert rec['usage']['prompt_tokens']>0
                if bypass:b0=(rec,body)
                else:b1=(rec,body)
            a,b=b0[0],b1[0]
            assert b['input_lexical_sent']<a['input_lexical_sent']*.60
            assert b['wire_sent_bytes']<a['wire_sent_bytes']*.60
            assert upstream.requests[-2]==p
            x=upstream.requests[-1]
            assert x['messages'][:3]==p['messages'][:3] and x['messages'][4:]==p['messages'][4:] and x['tools']==p['tools']
            assert x['messages'][3]['tool_call_id']=='call_historico'
            report[label]={'formato':'SSE' if p['stream'] else 'JSON','resposta_calculada_no_simulador':answer,
                'bytes_sem':a['wire_sent_bytes'],'bytes_com':b['wire_sent_bytes'],
                'unidades_lexicais_sem':a['input_lexical_sent'],'unidades_lexicais_com':b['input_lexical_sent'],
                'reducao_bytes_pct':round(100*(1-b['wire_sent_bytes']/a['wire_sent_bytes']),2),
                'reducao_lexical_pct':round(100*(1-b['input_lexical_sent']/a['input_lexical_sent']),2)}
        # Full-context request and operational guardrails.
        q=fixture(model,question='Leia o arquivo completo, sem cortar nada.')
        assert compact(q)[1]==0
        p=fixture(model,question='Consulte XylophoneAurora77')
        assert compact(p)[1]==0
        p=fixture(model)
        p['messages'][2]['tool_calls'][0]['function']['name']='bash'
        assert compact(p)[1]==0
        p=fixture(model);p['messages'][3]['content']+='\nTraceback (most recent call last):'
        assert compact(p)[1]==0
        unauthorized=request(px.server_port,'bad-local-token',fixture(model))
        assert unauthorized[0]==401
        cfg.mode='observe'
        status,body,r=request(px.server_port,cfg.local_key,fixture(model))
        rec=wait_rec(px,r)
        assert status==200 and rec['candidate_edits']==1 and rec['wire_sent_bytes']==rec['wire_before_bytes']
        assert upstream.requests[-1]==fixture(model)
        return {'teste':'proxy HTTP + upstream simulado local; nenhuma API paga','casos':report,
            'protecoes':['resposta integral solicitada','busca sem evidência','bash intacto','traceback intacto',
                          'token local obrigatório','modo observe não modifica o tráfego','identificadores e tools preservados']}
    finally:
        for app in (px,upstream):
            app.shutdown();app.server_close()

def live(port,model):
    # Small, same fixture for A/B. No repository data enters the probe.
    key=os.environ['MIMO_RAG_LOCAL_KEY']
    p=fixture(model,short=True)
    p['max_completion_tokens']=64
    # Disable thinking for this exact-answer harness (MiMo OpenAI compatibility).
    p['thinking']={'type':'disabled'}
    reqs=[]
    for bypass in (True,False):
        status,body,r=request(port,key,p,bypass)
        if status!=200:
            return {'teste':'Xiaomi ao vivo','status':status,'etapa':'sem proxy de contexto' if bypass else 'com compactação',
                'erro':f'HTTP {status}. Confira modelo, endpoint, saldo ou plano. Não houve nova tentativa.'}
        data=json.loads(body)
        choices=data.get('choices') or []
        ans=(choices[0].get('message',{}).get('content') or '').strip() if choices else ''
        reqs.append({'modo':'sem compactação' if bypass else 'com compactação','resposta_correta':ans=='11',
                 'usage':data.get('usage'),'proxy_request_id':r})
    a,b=reqs
    ua=a['usage'] or {};ub=b['usage'] or {}
    aa=ua.get('prompt_tokens');bb=ub.get('prompt_tokens')
    passq=all(x['resposta_correta'] for x in reqs)
    return {'teste':'Xiaomi ao vivo / prompt sintético, 2 chamadas','resposta_preservada':passq,
            'prompts_com_uso_informado':bool(aa and bb),
            'reducao_prompt_tokens_pct':round(100*(1-bb/aa),2) if aa and bb else None,'resultados':reqs,
            'nota':'Compare cache hit/miss, total e painel; economia de input não equivale a preço ou quota.'}

def cli():
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true',help='Faz duas chamadas pagas/da sua quota')
    p.add_argument('--port',type=int,default=8798)
    p.add_argument('--model')
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.live and not a.model:p.error('--live exige --model (modelo exato do proxy)')
    report=live(a.port,a.model) if a.live else run_offline()
    text=json.dumps(report,ensure_ascii=False,indent=2)
    print(text)
    if a.output:a.output.write_text(text+'\n',encoding='utf8')
    if a.live and ('erro' in report or not report.get('resposta_preservada') or (report.get('reducao_prompt_tokens_pct') or 0)<=0):
        raise SystemExit(1)

if __name__=='__main__':cli()

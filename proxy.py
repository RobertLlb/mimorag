#!/usr/bin/env python3
import argparse, hmac, http.client, json, os, secrets, socket, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from context import approx, compact, encoded

PLANS={'api':'https://api.xiaomimimo.com/v1', **{f'token-{r}':f'https://token-plan-{r}.xiaomimimo.com/v1' for r in ('cn','sgp','ams')}}
MAX_BODY=12*1024*1024
MAX_REPLY=24*1024*1024
ROUTES={'/v1/chat/completions'}

class Proxy(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self, addr, config):
        self.conf=config
        self.records=deque(maxlen=500)
        self.lock=threading.Lock()
        self.slots=threading.BoundedSemaphore(8)
        super().__init__(addr, Handler)
    def note(self,x):
        with self.lock:
            self.records.append(x)
            if self.conf.metrics:
                try:
                    with self.conf.metrics.open('a',encoding='utf-8') as f:
                        f.write(json.dumps(x,ensure_ascii=False)+'\n')
                except OSError:
                    pass

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    server_version='MiMoRAG/1'
    def setup(self):
        super().setup()
        self.connection.settimeout(30)
    def log_message(self,*_):
        pass
    def check(self,auth=True):
        host=self.headers.get('Host','')
        if host not in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'):
            self.reply(403,{'error':{'message':'Host local inválido.'}},close=True);return False
        if auth and not hmac.compare_digest(self.headers.get('Authorization','').encode(),
                                            ('Bearer '+self.server.conf.local_key).encode()):
            self.reply(401,{'error':{'message':'Token local inválido.'}},close=True);return False
        return True
    def reply(self,status,data=None,body=None,kind='application/json',close=False,extra=None):
        body=encoded(data) if body is None else body
        self.send_response(status)
        self.send_header('Content-Type',kind)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        for k,v in (extra or {}).items():self.send_header(k,v)
        if close:
            self.send_header('Connection','close');self.close_connection=True
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if not self.check(self.path!='/health'):
            return
        if self.path=='/health':
            self.reply(200,{'status':'ok','scope':'local','mode':self.server.conf.mode})
        elif self.path=='/stats':
            with self.server.lock:
                rec=list(self.server.records)
            self.reply(200,{'recent_requests':rec})
        elif self.path=='/v1/models':
            m=self.server.conf.model
            self.reply(200,{'object':'list','data':[{'id':m,'object':'model','owned_by':'xiaomi'}]})
        else:
            self.reply(404,{'error':{'message':'Rota não disponível.'}})
    def do_POST(self):
        if not self.check():return
        if self.path not in ROUTES:
            self.reply(404,{'error':{'message':'Ao configurar o cliente, use /v1/chat/completions.'}},close=True);return
        if self.headers.get('Transfer-Encoding') or self.headers.get('Content-Encoding','identity')!='identity':
            self.reply(400,{'error':{'message':'Envie JSON não comprimido com Content-Length.'}},close=True);return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=MAX_BODY:raise ValueError()
        except ValueError:
            self.reply(413,{'error':{'message':'Tamanho do corpo inválido.'}},close=True);return
        if not self.server.slots.acquire(blocking=False):
            self.reply(429,{'error':{'message':'Proxy local ocupado.'}},close=True);return
        try:
            self.forward(n)
        except (BrokenPipeError,ConnectionResetError):
            self.close_connection=True
        finally:
            self.server.slots.release()
    def forward(self,n):
        cfg=self.server.conf
        start=time.monotonic()
        try:
            raw=self.rfile.read(n)
            if len(raw)!=n:raise ValueError()
            payload=json.loads(raw)
            if not isinstance(payload,dict) or not isinstance(payload.get('messages'),list):
                raise ValueError()
        except (ValueError,UnicodeError,OSError,RecursionError):
            return self.reply(400,{'error':{'message':'JSON de chat inválido.'}},close=True)
        if payload.get('model')!=cfg.model:
            return self.reply(400,{'error':{'message':'O modelo não corresponde ao modelo configurado no proxy.'}})
        if self.headers.get('X-MiMo-RAG') not in (None,'0'):
            return self.reply(400,{'error':{'message':'X-MiMo-RAG aceita apenas 0 para bypass.'}})
        override=self.headers.get('X-MiMo-RAG')=='0'
        mode='off' if override else cfg.mode
        optimized,edits=payload,0
        if mode!='off':
            try:
                optimized,edits=compact(payload,cfg.min_chars,cfg.budget,cfg.keep_recent)
            except (ValueError,TypeError,RecursionError):
                # Never break otherwise valid provider traffic when extraction is unavailable.
                optimized,edits=payload,0
        wire=optimized if mode=='on' else payload
        before, estimated=approx(payload), approx(optimized) if edits else approx(payload)
        sent_estimate=estimated if wire is optimized and mode=='on' else before
        body=raw if not edits or mode!='on' else encoded(wire)
        request_id=secrets.token_hex(8)
        rec={'id':request_id,'mode':mode,'candidate_edits':edits,'input_lexical_before':before,
             'input_lexical_candidate':estimated,'input_lexical_sent':sent_estimate,
             'wire_before_bytes':len(raw),'wire_sent_bytes':len(body),'status':502}
        host=cfg.destination.hostname;port=cfg.destination.port
        conn=(http.client.HTTPSConnection if cfg.destination.scheme=='https' else http.client.HTTPConnection)(
            host,port=port,timeout=cfg.timeout)
        sent_headers=False
        try:
            conn.request('POST',cfg.destination.path.rstrip('/')+'/chat/completions',body=body,headers={
                'api-key':cfg.upstream_key,'Content-Type':'application/json','Accept-Encoding':'identity',
                'Accept':'text/event-stream, application/json'})
            resp=conn.getresponse()
            rec['status']=resp.status
            kind=resp.getheader('Content-Type','application/json')
            headers={'X-MiMo-RAG-Request':request_id}
            if 'text/event-stream' in kind and 200<=resp.status<300:
                self.send_response(resp.status)
                self.send_header('Content-Type',kind)
                self.send_header('Cache-Control','no-store')
                self.send_header('X-MiMo-RAG-Request',request_id)
                self.send_header('Connection','close');self.close_connection=True
                self.end_headers();sent_headers=True
                total=0
                while True:
                    line=resp.readline(1024*1024+1)
                    if not line:break
                    total+=len(line)
                    if len(line)>1024*1024 or total>MAX_REPLY:
                        rec['error']='stream_limit'; break
                    self.wfile.write(line);self.wfile.flush()
                    if line.startswith(b'data:'):
                        observe_usage(line[5:],rec)
                        if line[5:].strip()==b'[DONE]':rec['stream_done']=True
            else:
                answer=resp.read(MAX_REPLY+1)
                if len(answer)>MAX_REPLY:
                    rec['error']='response_limit'; rec['status']=502
                    self.reply(502,{'error':{'message':'Resposta acima do limite do proxy.'}});return
                observe_usage(answer,rec)
                self.reply(resp.status,body=answer,kind=kind,extra=headers)
        except (OSError,http.client.HTTPException,ValueError):
            rec['error']='transport_or_connection_closed'
            if not sent_headers:
                try:self.reply(502,{'error':{'message':'Falha ao acessar o destino configurado; não houve nova tentativa.'}},close=True)
                except OSError:pass
        finally:
            conn.close()
            rec['ms']=round((time.monotonic()-start)*1000)
            self.server.note(rec)

def observe_usage(data,rec):
    try:
        u=json.loads(data).get('usage')
        if not isinstance(u,dict):return
        safe={}
        for key in ('prompt_tokens','completion_tokens','total_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens',
                    'input_tokens','output_tokens','cached_tokens'):
            if type(u.get(key)) is int and u[key]>=0:safe[key]=u[key]
        for key in ('prompt_tokens_details','completion_tokens_details'):
            if isinstance(u.get(key),dict):
                safe[key]={k:u[key][k] for k in ('cached_tokens','reasoning_tokens') if type(u[key].get(k)) is int}
        if safe:rec['usage']=safe
    except (ValueError,AttributeError,UnicodeError,RecursionError):
        pass

def cli():
    p=argparse.ArgumentParser(description='Proxy local OpenAI-compatível para MiMo Code')
    p.add_argument('--port',type=int,default=8798)
    p.add_argument('--plan',choices=PLANS,default='api')
    p.add_argument('--model',required=True)
    p.add_argument('--mode',choices=('on','off','observe'),default='on')
    p.add_argument('--min-chars',type=int,default=3600)
    p.add_argument('--budget',type=int,default=3000)
    p.add_argument('--keep-recent',type=int,default=1)
    p.add_argument('--metrics',type=Path)
    p.add_argument('--timeout',type=int,default=180)
    p.add_argument('--test-upstream',help='Exclusivamente para testes; endpoint HTTP em 127.0.0.1')
    cfg=p.parse_args()
    cfg.local_key=os.environ.get('MIMO_RAG_LOCAL_KEY','')
    cfg.upstream_key=os.environ.get('MIMO_API_KEY','') if not cfg.test_upstream else 'fake-local-test-key'
    if not cfg.local_key or not cfg.upstream_key:
        p.error('Defina MIMO_RAG_LOCAL_KEY e MIMO_API_KEY (a segunda só é dispensada no teste local).')
    if len(cfg.local_key)<16 or any(not 33<=ord(c)<=126 for c in cfg.local_key+cfg.upstream_key):
        p.error('Chaves inválidas.')
    cfg.destination=urlsplit(cfg.test_upstream or PLANS[cfg.plan])
    if cfg.test_upstream and (cfg.destination.scheme!='http' or cfg.destination.hostname!='127.0.0.1' or
                             cfg.destination.path not in ('/v1','/v1/') or cfg.destination.username or
                             cfg.destination.password or cfg.destination.query or cfg.destination.fragment):
        p.error('Destino de teste precisa ser http://127.0.0.1:<porta>/v1.')
    if not 1<=cfg.port<=65535 or not 0<=cfg.keep_recent<=30 or not 256<=cfg.budget<=18000 or not 1000<=cfg.min_chars<=200000:
        p.error('Porta ou parâmetros de compactação fora do intervalo.')
    with Proxy(('127.0.0.1',cfg.port),cfg) as server:
        print(f'MiMo RAG local em http://127.0.0.1:{cfg.port}/v1, modo={cfg.mode}',flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass

if __name__=='__main__':
    cli()

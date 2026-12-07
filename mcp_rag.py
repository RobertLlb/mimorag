"""Read-only stdio MCP: no shell, no outbound requests, one index, one tool."""
import argparse,json,sqlite3,sys
from pathlib import Path
from repo_rag import find

TOOL={
    'name':'buscar',
    'description':'Busca código no índice local do projeto. Use primeiro para localizar símbolos, configurações ou arquivos; retorna poucos trechos com caminho e linhas. Se faltar contexto ou houver edição, confira com leitura focalizada.',
    'inputSchema':{'type':'object','properties':{'query':{'type':'string','description':'Símbolo exato ou palavras-chave específicas do projeto.','minLength':3,'maxLength':240}},'required':['query'],'additionalProperties':False},
    'annotations':{'readOnlyHint':True,'destructiveHint':False,'openWorldHint':False}
}
SUPPORTED={'2024-11-05','2025-03-26','2025-06-18','2025-11-25'}
def handle(request,db,budget):
    if not isinstance(request,dict) or request.get('jsonrpc')!='2.0':
        return {'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid Request'}}
    if 'id' not in request:return None
    add={'jsonrpc':'2.0','id':request['id']}
    def error(c,m):return {**add,'error':{'code':c,'message':m}}
    def ok(x):return {**add,'result':x}
    method=request.get('method');p=request.get('params') or {}
    if not isinstance(p,dict):return error(-32602,'Invalid params')
    if method=='initialize':
        v=p.get('protocolVersion')
        return ok({'protocolVersion':v if v in SUPPORTED else '2025-11-25','capabilities':{'tools':{}},
                   'serverInfo':{'name':'vhalor-local-rag','version':'2.0.0'}})
    if method=='ping':return ok({})
    if method=='tools/list':return ok({'tools':[TOOL]})
    if method=='tools/call':
        args=p.get('arguments')
        if p.get('name')!='buscar' or not isinstance(args,dict) or set(args)!={'query'}:
            return error(-32602,'Busca inválida')
        q=args['query']
        if not isinstance(q,str) or not 3<=len(q)<=240:return error(-32602,'Consulta deve ter de 3 a 240 caracteres')
        try:
            return ok({'content':[{'type':'text','text':find(db,q,budget)}]})
        except (sqlite3.Error,OSError,ValueError):
            return ok({'isError':True,'content':[{'type':'text','text':'Índice local indisponível. Reindexe o projeto ou use a leitura normal.'}]})
    return error(-32601,'Method not found')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--db',type=Path,required=True);p.add_argument('--budget',type=int,default=1250)
    a=p.parse_args()
    for line in sys.stdin.buffer:
        if len(line)>1000000:continue
        try:answer=handle(json.loads(line),a.db,a.budget)
        except (ValueError,TypeError,RecursionError):
            answer={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
        if answer is not None:
            sys.stdout.buffer.write(json.dumps(answer,ensure_ascii=False,separators=(',',':')).encode('utf-8')+b'\n')
            sys.stdout.buffer.flush()

if __name__=='__main__':main()

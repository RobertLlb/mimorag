"""Three real provider calls, only after your explicit opt-in, using a fake tiny repo."""
import argparse,json,os,tempfile
from pathlib import Path
from bench import fixture, project_text, request
from repo_rag import find,index
from context import compact

def run(port,model):
    base=fixture(model,short=True)
    base['max_completion_tokens']=64
    base['thinking']={'type':'disabled'}
    key=os.environ['MIMO_RAG_LOCAL_KEY']
    # Prove v1 has actual excerpts to remove under default settings.
    assert compact(base)[1]==1
    with tempfile.TemporaryDirectory() as tmp:
        directory=Path(tmp);src=directory/'src';src.mkdir()
        (src/'params.ts').write_text(project_text('THRUST_IMPACT_FRAME','11',True),encoding='utf-8')
        db=directory/'index.db';index(db,src,True)
        snippet=find(db,'THRUST_IMPACT_FRAME',1250)
        assert 'const THRUST_IMPACT_FRAME = 11;' in snippet
    rag={**base,'messages':[({**m,'content':snippet} if i==3 else m) for i,m in enumerate(base['messages'])]}
    out=[]
    for name,data,bypass in [('direto',base,True),('proxy',base,False),('rag_primeiro',rag,False)]:
        status,body,rid=request(port,key,data,bypass)
        if status!=200:
            return {'origem':'Xiaomi', 'modo_com_erro':name,'http':status,'resultados':out}
        response=json.loads(body);choices=response.get('choices') or []
        result=(choices[0].get('message',{}).get('content') or '').strip() if choices else ''
        u=response.get('usage') or {}
        prompt=u.get('prompt_tokens')
        cache=(u.get('prompt_tokens_details') or {}).get('cached_tokens')
        out.append({'modo':name,'resposta_exata':result=='11','usage':u,'prompt_sem_cache':prompt-cache if isinstance(prompt,int) and isinstance(cache,int) else None,'request':rid})
    vals=[x['usage'].get('prompt_tokens') for x in out]
    def savings(i,j):
        return round((1-vals[j]/vals[i])*100,2) if isinstance(vals[i],int) and vals[i]>0 and isinstance(vals[j],int) else None
    return {'origem':'Xiaomi (3 chamadas reais, pergunta e projeto sintéticos)',
            'resultado_preservado':all(x['resposta_exata'] for x in out),
            'reducao_prompt_tokens_pct_rag_vs_direto':savings(0,2),
            'reducao_prompt_tokens_pct_rag_vs_proxy':savings(1,2),
            'resultados':out,
            'nota':'Mede conteúdo recuperado enviado ao provedor; não mede frequência de uso da ferramenta pela CLI nem preço final.'}
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--port',type=int,default=8798);p.add_argument('--model',required=True)
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    r=run(a.port,a.model); data=json.dumps(r,ensure_ascii=False,indent=2)
    print(data)
    if a.output:a.output.write_text(data+'\n',encoding='utf-8')
    if not r.get('resultado_preservado') or (r.get('reducao_prompt_tokens_pct_rag_vs_proxy') or 0)<=0:
        raise SystemExit(1)
if __name__=='__main__':main()

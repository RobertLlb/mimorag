import argparse,json,os,sys
from pathlib import Path

def client_config(model,port,key,repo_db=None,python_exe=None,budget=1250):
    cfg={'$schema':'https://mimo.xiaomi.com/mimocode/config.json',
            'model':'mimorag/'+model,'provider':{'mimorag':{
                'npm':'@ai-sdk/openai-compatible','name':'MiMo via RAG local',
                'only_configured_models':True,
                'options':{'baseURL':f'http://127.0.0.1:{port}/v1','apiKey':key},
                'models':{model:{'name':model}}
            }}}
    if repo_db:
        home=Path(__file__).resolve().parent
        cfg['mcp']={'mimoragrepo':{'type':'local','enabled':True,'command':[
            str(python_exe or sys.executable),str(home/'mcp_rag.py'),'--db',str(Path(repo_db).resolve()),
            '--budget',str(budget)]}}
        cfg['instructions']=[str(home/'INSTRUCOES-RAG.md')]
    return cfg
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('model');p.add_argument('port',type=int);p.add_argument('output',type=Path)
    p.add_argument('--repo-db',type=Path);p.add_argument('--budget',type=int,default=1250)
    a=p.parse_args()
    with a.output.open('x',encoding='utf-8') as out:
        json.dump(client_config(a.model,a.port,os.environ['MIMO_RAG_LOCAL_KEY'],a.repo_db,budget=a.budget),out,indent=2)

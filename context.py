"""Conservative, extractive retrieval. No model calls or persistence."""
import json
import re
import sqlite3
from collections import Counter

SAFE_TOOLS = {'read','read_file','grep','glob','list','list_directory','mimo_rag_search'}
WORD = re.compile(r"[A-Za-zÀ-ÿ_][\w-]{2,}", re.UNICODE)
ATOM = re.compile(r"\w+|[^\w\s]", re.UNICODE)
STOP = set(("the and what when where which from this that with have about into under exact tell find show please "
            "como qual quais para pelo pela quero pode faça fazer veja ver mais menos uma das dos nos nas seu sua "
            "isso este esse essa esta sobre está estávamos código code algum alguma arquivo file projeto project "
            "teste tests test esse meu minha com uma que quero only every not def class get set const return "
            "both enum use using true false indique procure linha lines line workspace fix corrigir").split())
FULL = re.compile(r"\b(completo|completa|inteiro|inteira|integral|todas?|todos?|every|entire|verbatim|exhaustive|audit(?:ar)?|compare all|all lines|full file|sem cortar)\b",re.I)
SPECIAL = re.compile(r"(?im)^\s*(?:diff --git |@@ |[+-]{3} |Traceback\b|Error:|Permission denied\b|File not found\b|fatal:)|(?:BEGIN .*PRIVATE KEY|\[MIMO-RAG)")
OPEN_WRAPPER=re.compile(r"(?s)\A(<path>[^\n]*</path>\s*(?:<type>[^\n]*</type>\s*)?<content>\s*\n)(.*?)(\n</content>\s*)\Z")
UNMATCHED_WRAPPER = re.compile(r"(?m)^\s*<(?:path|content|type|file|error)>")

def encoded(x):
    return json.dumps(x, ensure_ascii=False, separators=(',',':')).encode('utf-8')

def approx(x):
    """Lexical proxy, not the official tokenizer. Unicode-aware."""
    return len(ATOM.findall(x if isinstance(x,str) else encoded(x).decode()))

def terms(q, limit=20):
    out=[]
    for item in WORD.findall(q):
        variants=[item, *re.split(r'[_-]|(?<=[a-z])(?=[A-Z])',item)]
        for token in variants:
            token=token.lower()
            if len(token) >= 3 and token not in STOP and token not in out:
                out.append(token)
    return out[:limit]

def windows(lines, width=12, stride=8):
    for start in range(0,len(lines),stride):
        yield start, "\n".join(lines[start:start+width])
        if start+width >= len(lines):
            break

def lookup(query, chunks, n=7):
    keys=terms(query)
    if not keys:
        return []
    try:
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE VIRTUAL TABLE w USING fts5(text, tokenize="unicode61 remove_diacritics 2")')
            db.executemany('INSERT INTO w(rowid,text) VALUES(?,?)',((i+1,x[1]) for i,x in enumerate(chunks)))
            match=' OR '.join('"'+s+'"' for s in keys)
            rows=db.execute('SELECT rowid,bm25(w) AS rel FROM w WHERE w MATCH ? ORDER BY rel LIMIT ?',
                            (match,n)).fetchall()
            return [r[0]-1 for r in rows]
    except sqlite3.OperationalError:
        # Python builds without FTS5 fall back to local token overlap.
        weighted=Counter(keys)
        counts=[sum(weighted[x] for x in set(terms(t,500))) for _,t in chunks]
        return [i for i in sorted(range(len(chunks)),key=lambda i:-counts[i])[:n] if counts[i]]

def extract(text, query, min_chars, budget):
    if len(text)<min_chars or SPECIAL.search(text):
        return None
    match=OPEN_WRAPPER.match(text)
    if not match and UNMATCHED_WRAPPER.search(text):
        return None
    before, body, after=match.groups() if match else ('',text,'')
    lines=body.splitlines()
    if len(lines)<24 or len(lines)>16000:
        return None
    # Structured JSON / XML that a model might need to parse stays intact.
    if body.lstrip().startswith(('{','[','<?xml')):
        return None
    chunks=list(windows(lines))
    ranked=lookup(query,chunks)
    if not ranked:
        return None
    # Repeated overlapping windows cannot consume the budget twice.
    chosen=set(); used=0
    for i in ranked:
        start=chunks[i][0]
        window=set(range(max(0,start-2),min(len(lines),start+14)))-chosen
        want=sum(len(lines[x])+1 for x in window)
        if window and used+want<=budget:
            chosen.update(window)
            used+=want
    if not chosen:
        return None
    out=['[MIMO-RAG: excertos literais; '+str(len(chosen))+'/'+str(len(lines))+
         ' linhas. Leia a fonte novamente se precisar das partes omitidas.]']
    prev=-1
    for i in sorted(chosen):
        if i>prev+1:
            out.append(f'[linhas do resultado {prev+2}–{i} omitidas]')
        out.append(lines[i])
        prev=i
    if prev+1<len(lines):
        out.append(f'[linhas do resultado {prev+2}–{len(lines)} omitidas]')
    candidate=before+'\n'.join(out)+after
    return candidate if len(candidate) <= len(text)*.76 and approx(candidate) <= approx(text)*.80 else None

def compact(payload, min_chars=3600, budget=3000, keep_recent=1):
    history=payload.get('messages')
    if not isinstance(history,list):
        return payload,0
    last_user=''
    for m in reversed(history):
        if not isinstance(m,dict) or m.get('role')!='user':
            continue
        c=m.get('content')
        if isinstance(c,str):
            last_user=c
        elif isinstance(c,list):
            last_user='\n'.join(x['text'] for x in c if isinstance(x,dict) and x.get('type')=='text' and isinstance(x.get('text'),str))
        if last_user:
            break
    if len(last_user)>12000 or FULL.search(last_user) or not terms(last_user):
        return payload,0
    allowed=set()
    edits={}
    for i,m in enumerate(history):
        if not isinstance(m,dict):
            return payload,0
        if m.get('role')=='assistant':
            for call in (m.get('tool_calls') or []):
                if not isinstance(call,dict):
                    continue
                fn=call.get('function')
                if isinstance(fn,dict) and fn.get('name') in SAFE_TOOLS and isinstance(call.get('id'),str):
                    allowed.add(call['id'])
        if m.get('role')=='tool' and isinstance(m.get('tool_call_id'),str) and m['tool_call_id'] in allowed:
            edits[i]=m
    # Protect the last N tool messages regardless of tool type, plus results from the
    # last parallel assistant batch, so current read/patch cycles see untouched evidence.
    tool_indices=[i for i,m in enumerate(history) if m.get('role')=='tool']
    last_assistant_tools=max((i for i,m in enumerate(history) if m.get('role')=='assistant' and m.get('tool_calls')),default=-1)
    protected=set(tool_indices[-keep_recent:]) if keep_recent else set()
    if keep_recent:
        protected.update(i for i in tool_indices if i>last_assistant_tools)
    replacements={}
    for i,m in edits.items():
        if i in protected or m.get('cache_control') is not None:
            continue
        c=m.get('content')
        if isinstance(c,str):
            new=extract(c,last_user,min_chars,budget)
            if new is not None:
                replacements[i]=new
        elif isinstance(c,list) and len(c)==1 and isinstance(c[0],dict) and c[0].get('type')=='text' and isinstance(c[0].get('text'),str):
            if c[0].get('cache_control') is not None:
                continue
            new=extract(c[0]['text'],last_user,min_chars,budget)
            if new is not None:
                replacements[i]=[{**c[0],'text':new}]
    if not replacements:
        return payload,0
    new={**payload,'messages':[({**m,'content':replacements[i]} if i in replacements else m) for i,m in enumerate(history)]}
    return new,len(replacements)

"""Reproducible direct/proxy/RAG comparison; online runs explicitly opt in."""
import getpass, sys, warnings
import argparse
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import permutations
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading
from types import SimpleNamespace
from urllib.parse import urlsplit

from bench import FIXTURES, fixture, project_text, request
from context import approx, compact, encoded
from proxy import PLANS, Proxy
from repo_rag import find, index

MODES = ('direto', 'proxy', 'rag')
EXTRA = (
    ('lua', 'ArenaRoundCount', '7', 'Qual o valor de ArenaRoundCount? Responda só com o número.'),
    ('config', 'MATCH_QUEUE_DEPTH', '48', 'Qual o valor de MATCH_QUEUE_DEPTH? Responda só com o número.'),
    ('ui', 'PanelPaddingDefault', '13', 'Qual o valor de PanelPaddingDefault? Responda só com o número.'),
)
CASES = tuple(FIXTURES) + EXTRA
SCHEDULE = tuple(permutations(MODES))
FIELDS = ('prompt_tokens', 'total_tokens', 'completion_tokens', 'cached_input_tokens',
          'uncached_input_tokens', 'provider_cache_miss_tokens')
LIMIT = 1024 * 1024
MAX_COMPLETION = 64


@contextmanager
def serving(server):
    with server:
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .05}, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(timeout=2)


def upstream_post(destination, api_key, payload):
    connector = http.client.HTTPSConnection if destination.scheme == 'https' else http.client.HTTPConnection
    client = connector(destination.hostname, destination.port, timeout=120)
    try:
        client.request('POST', destination.path.rstrip('/') + '/chat/completions',
                       body=encoded(payload), headers={
                           'api-key': api_key, 'Content-Type': 'application/json',
                           'Accept-Encoding': 'identity', 'Accept': 'text/event-stream, application/json'
                       })
        response = client.getresponse()
        if response.status != 200:
            return response.status, b''
        return response.status, response.read(LIMIT + 1)
    finally:
        client.close()


def fixtures(model):
    """Build all requests up front; do not discover or read the calling folder."""
    if len(CASES) != len(SCHEDULE):
        raise ValueError('O calendário precisa de um caso por permutação.')
    with tempfile.TemporaryDirectory(prefix='mimorag-proof-') as tmp:
        root = Path(tmp)
        src = root / 'fixtures'
        src.mkdir()
        for case_no, (_, term, expected, _) in enumerate(CASES):
            (src / f'params{case_no}.ts').write_text(project_text(term, expected, True), encoding='utf-8')
        database = root / 'fts.sqlite'
        index(database, src, scan=True)
        for case, order in zip(CASES, SCHEDULE):
            _, term, expected, _ = case
            base = fixture(model, case, short=True)
            base.update(max_completion_tokens=MAX_COMPLETION, temperature=0, thinking={'type': 'disabled'})
            snippet = find(database, term, budget=1250)
            if f'const {term} = {expected};' not in snippet:
                raise ValueError('O índice de prova não recuperou o valor literal.')
            rag = {**base, 'messages': [
                {**m, 'content': snippet} if i == 3 else m for i, m in enumerate(base['messages'])
            ]}
            if compact(base)[1] != 1 or compact(rag)[1] != 0:
                raise ValueError('A prova deixou de disparar a compactação só no cenário esperado.')
            if approx(base) <= approx(compact(base)[0]) or approx(compact(base)[0]) <= approx(rag):
                raise ValueError('A carga sintética não distingue os três cenários.')
            yield expected, order, {'direto': base, 'proxy': base, 'rag': rag}


def as_dict(obj):
    return obj if isinstance(obj, dict) else {}


def _count(u, key):
    x = u.get(key)
    return x if type(x) is int and x >= 0 else None


def usage(response):
    u = as_dict(as_dict(response).get('usage'))
    prompt, total, completion = (_count(u, k) for k in FIELDS[:3])
    hits = [
        _count(as_dict(u.get('prompt_tokens_details')), 'cached_tokens'),
        _count(u, 'prompt_cache_hit_tokens'),
        _count(u, 'cached_tokens'),
    ]
    hits = {x for x in hits if x is not None}
    cached = next(iter(hits)) if len(hits) == 1 else None
    misses = _count(u, 'prompt_cache_miss_tokens')
    if (prompt is not None and cached is not None and
            (cached > prompt or (misses is not None and cached + misses != prompt))):
        cached = None
    uncached = prompt - cached if prompt is not None and cached is not None else None
    return dict(zip(FIELDS, (prompt, total, completion, cached, uncached, misses)))


def exact(response, expected):
    choices = as_dict(response).get('choices')
    if not isinstance(choices, list) or len(choices) != 1:
        return False
    choice = as_dict(choices[0])
    msg = as_dict(choice.get('message'))
    text = msg.get('content')
    return (choice.get('finish_reason') in (None, 'stop') and not msg.get('tool_calls')
            and isinstance(text, str) and text.strip() == expected)


def compare(modes, field, first, last):
    a, b = modes[first]['somas'][field], modes[last]['somas'][field]
    return round((1 - b / a) * 100, 3) if a is not None and b is not None and a > 0 else None


def summarize(observations, real, failure=None):
    modes = {}
    for mode, rows in observations.items():
        counts = {f: sum(r['tokens'][f] is not None for r in rows) for f in FIELDS}
        sums = {f: sum(r['tokens'][f] for r in rows) if len(rows) == len(CASES) == counts[f]
                else None for f in FIELDS}
        modes[mode] = {'respostas_recebidas': len(rows), 'respostas_exatas': sum(r['exact'] for r in rows),
                       'contagens_reportadas': counts, 'somas': sums}
    gated = failure is None and all(m['respostas_exatas'] == len(CASES) for m in modes.values())
    has_prompt = all(m['somas']['prompt_tokens'] is not None and m['somas']['prompt_tokens'] > 0
                     for m in modes.values())
    pairs = (('direto','proxy'), ('direto','rag'), ('proxy','rag'))
    delta = {
        f: {f'{b}_vs_{a}': compare(modes, f, a, b) if gated and has_prompt else None for a, b in pairs}
        for f in ('prompt_tokens', 'total_tokens', 'cached_input_tokens', 'uncached_input_tokens')
    }
    identity = 'provider_xiaomi' if real else 'simulacao_local_nao_xiaomi'
    savings_pass = gated and has_prompt and all(
        modes[b]['somas']['prompt_tokens'] < modes[a]['somas']['prompt_tokens'] for a,b in pairs
    )
    result = {
        'schema': 1,
        'origem': identity,
        'medida': ('Campos de usage do endpoint Xiaomi.' if real else
                   'Contagens inventadas pelo simulador de teste; não são tokens do Xiaomi.'),
        'casos_sinteticos': len(CASES), 'chamadas_planejadas': len(CASES) * len(MODES),
        'ordem': 'Seis permutações; cada modo aparece duas vezes em cada posição.',
        'cenarios': modes, 'respostas_preservadas': gated, 'prompt_tokens_completo': has_prompt,
        'reducao_pct': delta,
        'economia_de_prompt_demonstrada': savings_pass,
        'prova_real_xiaomi': savings_pass and real,
        'limites': [
            'Dados sintéticos e chamadas de chat sem streaming; não mede custo, quota ou ganho em repositórios reais.',
            'RAG envia a saída recuperada; não mede o turno extra nem o comportamento de seleção de ferramentas do MiMo Code.',
            'A ordem é contrabalançada; isso não desativa o cache do provedor.',
            'Campo sem contagem completa permanece nulo, não zero.'
        ],
    }
    if failure is not None:
        result['falha'] = failure
    return result


class OfflineHandler(BaseHTTPRequestHandler):
    """Respond only from literals present in the HTTP body. No provider contacted."""
    def log_message(self, *_):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers['Content-Length']))
        body = json.loads(raw)
        evidence = body['messages'][3]['content']
        answer = next((expected for _, term, expected, q in CASES
                       if body['messages'][1]['content'] == q and f'const {term} = {expected};' in evidence), None)
        n = approx(body) + 24
        content = encoded({
            'choices': [{'finish_reason':'stop','message':{'content': answer or 'SEM DADO'}}],
            'usage': {'prompt_tokens': n, 'total_tokens': n + 3, 'completion_tokens': 3,
                      'prompt_tokens_details': {'cached_tokens': 8}},
        })
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def measure(destination, api_key, model, real):
    observations = {mode: [] for mode in MODES}
    try:
        cases = list(fixtures(model))
    except Exception:
        return summarize(observations, real, {'tipo':'fixture_indisponivel'})
    config = SimpleNamespace(local_key=secrets.token_urlsafe(24), upstream_key=api_key,
                             mode='on', destination=destination, model=model, min_chars=3600,
                             budget=3000, keep_recent=1, timeout=120, metrics=None)
    try:
        proxy = Proxy(('127.0.0.1', 0), config)
    except OSError:
        return summarize(observations, real, {'tipo':'proxy_local_indisponivel'})
    with serving(proxy):
        for expected, order, payloads in cases:
            for mode in order:
                try:
                    if mode == 'direto':
                        status, raw = upstream_post(destination, api_key, payloads[mode])
                    else:
                        status, raw, _ = request(proxy.server_port, config.local_key, payloads[mode])
                except (OSError, http.client.HTTPException, ValueError):
                    return summarize(observations, real, {'tipo':'transporte', 'modo':mode})
                if status != 200:
                    return summarize(observations, real, {'tipo':'http', 'modo':mode, 'status':status})
                try:
                    if len(raw) > LIMIT: raise ValueError()
                    data = json.loads(raw)
                    if not isinstance(data, dict): raise ValueError()
                except (UnicodeError, ValueError, RecursionError):
                    return summarize(observations, real, {'tipo':'resposta_invalida', 'modo':mode})
                tokens = usage(data)
                if real and (tokens['prompt_tokens'] is None or tokens['prompt_tokens'] == 0):
                    return summarize(observations, real, {'tipo':'usage_prompt_ausente', 'modo':mode})
                observations[mode].append({'exact':exact(data, expected), 'tokens':tokens})
    return summarize(observations, real)


def main(argv=None):
    p = argparse.ArgumentParser(description='Prova contrabalançada direto/proxy/RAG, padrão local sem cobrança.')
    p.add_argument('--live', action='store_true', help='Usa endpoint Xiaomi, até 18 chamadas de chat.')
    p.add_argument('--confirm-paid', action='store_true', help='Autoriza explicitamente o consumo de saldo/quota neste teste.')
    p.add_argument('--plan', choices=PLANS, default='api')
    p.add_argument('--model', help='Nome exato do modelo no plano, obrigatório no teste real.')
    p.add_argument('--output', type=Path)
    a = p.parse_args(argv)
    key = ''
    if a.live:
        if not a.confirm_paid: p.error('--live exige --confirm-paid; o teste pode consumir saldo ou quota.')
        if not a.model or not a.model.strip(): p.error('--live exige --model.')
        key = os.environ.get('MIMO_API_KEY','').strip()
        if not key and sys.stdin.isatty():
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter('error',getpass.GetPassWarning)
                    key=getpass.getpass('Chave Xiaomi para o teste (não cole no chat): ').strip()
            except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
                p.error('Entrada segura indisponível ou cancelada; o teste não fez chamadas.')
        if not key or any(not 33<=ord(c)<=126 for c in key):
            p.error('Use o prompt oculto ou configure MIMO_API_KEY de forma segura, fora da linha de comando.')
        if (key.startswith(('tp-','ttp-')) and a.plan=='api') or (key.startswith('sk-') and a.plan!='api'):
            p.error('Tipo de chave incompatível com o plano selecionado.')
    elif a.confirm_paid:
        p.error('--confirm-paid é válido apenas junto de --live.')
    # Refuse destructive report overwrites. Reserve the output before incurring any charge.
    try:
        f = a.output.open('x', encoding='utf-8') if a.output else None
    except OSError:
        p.error('Não foi possível criar a saída sem sobrescrever um arquivo.')
    try:
        if a.live:
            report = measure(urlsplit(PLANS[a.plan]), key, a.model, True)
            report['plano'] = a.plan
        else:
            try:
                fake = ThreadingHTTPServer(('127.0.0.1', 0), OfflineHandler)
            except OSError:
                report = summarize({k:[] for k in MODES}, False, {'tipo':'simulador_local_indisponivel'})
            else:
                with serving(fake):
                    report = measure(urlsplit(f'http://127.0.0.1:{fake.server_port}/v1'),
                                     'offline-not-a-real-key', a.model or 'fixture-mimo', False)
        data = json.dumps(report, ensure_ascii=False, indent=2)
        if f:
            f.write(data + '\n')
        print(data)
        return 0 if report['economia_de_prompt_demonstrada'] else 1
    finally:
        if f: f.close()


if __name__ == '__main__':
    raise SystemExit(main())

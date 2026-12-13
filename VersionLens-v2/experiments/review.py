"""Small public diagnostic set. Never patch the production server."""
import json,time,hashlib,re
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
from core import answer

def run(client,store):
    assert 'VersionLens' in client.get('/').text
    assert len(client.get('/api/documents').json()['documents'])>=4
    assert client.get('/api/health').json()['model_mode']=='extractive'
    assert client.get('/api/catalog').status_code==200
    for dataset in ('public','final','holdout','fresh'):
        evaluate(client,store,dataset)

def evaluate(client,store,dataset):
    path=Path('experiments/'+dataset+'.json')
    cases=json.loads(path.read_text('utf-8-sig'))
    report=dict(model='extractive',calls=0,cost=0,top_k=client.app.state.settings.top_k,
                sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                        [path,Path('data/source_manifest.json'),*Path('backend/core').glob('*.py')]},
                results={})
    original=store.chunks_in_scope
    def pooled(product,version):
        return [c for v in store.versions_for(product) for c in original(product,v)]
    def ask(q,v):
        start=time.perf_counter()
        r=client.post('/api/ask',json=dict(product='Python',version=v,question=q))
        elapsed=(time.perf_counter()-start)*1000
        r.raise_for_status()
        a=r.json()
        ids=set()
        for e in a['evidence']:
            assert client.get('/api/evidence/'+e['id']).json()==e
            assert '/'+e['version']+'/' in e['source_url']
            ids.add(e['id'])
            if arm!='A' and v:
                assert e['version']==v
        for conflict in a['conflicts']:
            assert len(set(conflict['evidence_ids']))>=2 and set(conflict['evidence_ids'])<=ids
        a['ms']=round(elapsed,2)
        return a
    for arm in 'ABC':
        rows=[]
        with ExitStack() as stack:
            if arm=='A':
                stack.enter_context(patch.object(store,'chunks_in_scope',pooled))
            if arm!='C':
                stack.enter_context(patch.object(answer,'detect_conflicts',return_value=[]))
            for q,v,gold,follow in cases:
                turns=[ask(q,v if v or arm=='C' else '3.12')]
                if follow and turns[0]['status']=='clarify':
                    turns.append(ask(q,follow))
                a=turns[-1]
                ev=a['evidence']
                supported=bool(ev and ev[0]['text'] in a['answer'])
                ok=(a['status']=='insufficient' and not ev) if not gold else bool(
                    a['status']=='answered' and supported and re.search(r'\b'+re.escape(gold)+r'\b',ev[0]['text'].lower()) is not None
                    and all(e['version']==(v or follow) for e in ev) and (not follow or len(turns)==2))
                rows.append(dict(ok=ok,quoted=supported,turns=turns))
        facts=[r for r,c in zip(rows,cases) if c[1] and c[2]]
        answered=[r for r in rows if r['turns'][-1]['status']=='answered']
        pred={i for i,r in enumerate(rows) if r['turns'][0]['conflicts']}
        truth={i for i,c in enumerate(cases) if c[3]}
        summary=dict(correct=sum(r['ok'] for r in rows),total=len(rows),
                     version=[sum(r['ok'] for r in facts),len(facts)],
                     conflict_tp_fp_fn=[len(pred&truth),len(pred-truth),len(truth-pred)],
                     precision=len(pred&truth)/len(pred) if pred else None,recall=len(pred&truth)/len(truth),
                     quoted=[sum(r['quoted'] for r in answered),len(answered)],
                     refused=sum(r['ok'] for r,c in zip(rows,cases) if not c[2]),
                     follow=sum(r['ok'] for r,c in zip(rows,cases) if c[3]),
                     mean_task_ms=round(sum(t['ms'] for r in rows for t in r['turns'])/len(rows),2))
        print(dataset,arm,summary)
        report['results'][arm]=dict(summary=summary,rows=rows)
    assert client.post('/api/documents',json=dict(product='Synthetic'+dataset,version='1',title='Fixture',text='Orchid timeout is 42 seconds.',kind='demo')).is_success
    rid=rows[0]['turns'][0]['request_id']
    assert client.post('/api/feedback',json=dict(request_id=rid,rating='helpful')).json()['saved']
    with store.connect() as db:
        assert db.execute('SELECT count(*) FROM feedback WHERE request_id=?',(rid,)).fetchone()[0]==1
    Path('experiments/'+('results' if dataset=='public' else dataset+'_report')+'.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')




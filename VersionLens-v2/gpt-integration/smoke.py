import os,sys,tempfile,subprocess,time,urllib.request,json
from pathlib import Path
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True,dir=Path('.tmp').resolve()) as d:
    env=dict(os.environ,VERSIONLENS_DB=str(Path(d)/'demo.db'),VERSIONLENS_MODEL_BASE_URL='')
    p=subprocess.Popen([sys.executable,'run.py'],env=env)
    try:
        for i in range(50):
            if p.poll() is not None: raise RuntimeError('launch failed')
            try:
                with urllib.request.urlopen('http://127.0.0.1:23652/api/health',timeout=1) as r: print(r.read())
                break
            except OSError: time.sleep(.2)
        else: raise RuntimeError('startup timed out')
        for path in ['/','/styles.css','/app.js','/api/documents']:
            with urllib.request.urlopen('http://127.0.0.1:23652'+path,timeout=3) as r:
                body=r.read()
                print(path,r.status,len(body))
                if path=='/api/documents': assert len(json.loads(body)['documents'])==4
        for version in ['3.11','3.12']:
            data=json.dumps(dict(product='Python',version=version,question='What is the default sqlite3 timeout?')).encode()
            req=urllib.request.Request('http://127.0.0.1:23652/api/ask',data,{'Content-Type':'application/json'})
            a=json.load(urllib.request.urlopen(req,timeout=5))
            assert 'five seconds' in a['answer'].lower() and all(e['version']==version for e in a['evidence'])
            print(version,'OK')
    finally:
        if p.poll() is None: p.terminate()
        p.wait()
        time.sleep(1)



import os,sys,hashlib,json
from pathlib import Path
home=Path(__file__).resolve().parent
appdir=home.parent/'VersionLens-v2'
sys.path.insert(0,str(appdir))
os.chdir(home)
os.environ.update(VL_LOCAL_QWEN='1',VERSIONLENS_MODEL_BASE_URL='',VERSIONLENS_DB=str(home/'local.db'),TEMP=str(home),TMP=str(home))
if hashlib.file_digest(open('qwen.gguf','rb'),'sha256').hexdigest()!='74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db':
    sys.exit('Invalid model hash')
from run import seed
seed()
from backend.app import app
if 'test' in sys.argv:
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        report=[]
        for v,q in [('3.12','What is the default sqlite3 timeout?'),('3.11','What is the default arraysize?'),('3.12','What does fetchone return if no more data is available?'),('3.12','Is distutils supported?'),('3.12','sqlite3 默认超时时间是多少？'),(None,'Is distutils supported?'),('3.11','Kubernetes ingress setup?')]:
            a=c.post('/api/ask',json=dict(question=q,product='Python',version=v)).json()
            print(v,a['mode'],a['status'],a['answer'][:200],flush=True)
            if v: assert all(e['version']==v for e in a['evidence'])
            for e in a['evidence']: assert c.get('/api/evidence/'+e['id']).json()==e
            report.append(dict(q=q,version=v,result=a))
            (home/'actual.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
else:
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=23653)



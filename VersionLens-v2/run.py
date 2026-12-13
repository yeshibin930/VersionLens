"""Offline launch and reproducible integration checks, from any directory."""
import os,sys,json,hashlib,tempfile,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
tmp=ROOT/'.tmp'
tmp.mkdir(exist_ok=True)
os.environ.update(TMP=str(tmp),TEMP=str(tmp))
tempfile.tempdir=str(tmp)
def seed():
    rows=json.loads(Path('data/source_manifest.json').read_text('utf8'))
    for row in rows:
        rel = row['path'].replace('\\', '/')
        if hashlib.sha256(Path(rel).read_bytes()).hexdigest()!=row['sha256']:
            raise RuntimeError('Snapshot mismatch: '+row['path'])
    subprocess.run([sys.executable,'backend/scripts/ingest_sources.py'],check=True)

if __name__=='__main__':
    if sys.argv[1:]==['check']:
        with tempfile.TemporaryDirectory(dir=tmp) as d:
            os.environ.update(VERSIONLENS_DB=str(Path(d)/'review.db'),VERSIONLENS_MODEL_BASE_URL='')
            seed()
            from backend.app import app
            from fastapi.testclient import TestClient
            from experiments.review import run
            with TestClient(app) as client:
                run(client,app.state.store)
            import gc
            gc.collect()
    elif len(sys.argv)==1:
        seed()
        import uvicorn
        uvicorn.run('backend.app:app',host='127.0.0.1',port=23652)
    else:
        sys.exit('Usage: python run.py [check]')



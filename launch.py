import os,sys,runpy
from pathlib import Path
root=Path(__file__).resolve().parent
mode=sys.argv[1]
key=os.environ.pop('VERSIONLENS_MODEL_API_KEY','')
os.environ.update(VL_LOCAL_QWEN='0',VERSIONLENS_MODEL_BASE_URL='',PYTHONUTF8='1')
if mode=='local':
    local=root/'local-ai'
    if not (local/'qwen.gguf').exists() and root==Path('F:/VersionLens/Delivery'):
        local=root.parent/'local-ai'
    runpy.run_path(str(local/'serve.py'),run_name='__main__')
    sys.exit()
assert mode in ('cloud','offline')
sys.path.insert(0,str(root/'VersionLens-v2'))
from run import seed
os.environ['VERSIONLENS_DB']=str(root/(mode+'.db'))
if mode=='cloud':
    print('Cloud: DashScope receives questions and selected passages. API charges may apply.')
    vault=Path('F:/VersionLens/Delivery/vault.location')
    if not key and vault.exists():
        key=Path(vault.read_text('utf-8-sig').strip()).read_text('utf-8-sig').strip()
    if not key: sys.exit('Missing VERSIONLENS_MODEL_API_KEY')
seed()
if mode=='cloud':
    os.environ.update(VERSIONLENS_MODEL_API_KEY=key,VERSIONLENS_MODEL_NAME='qwen-plus',VERSIONLENS_MODEL_BASE_URL='https://dashscope.aliyuncs.com/compatible-mode/v1')
from backend.app import app
import uvicorn
uvicorn.run(app,host='127.0.0.1',port=23654 if mode=='cloud' else 23652)

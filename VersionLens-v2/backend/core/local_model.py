from pathlib import Path
import json,subprocess,threading
from .model import ModelError

HOME=Path(__file__).resolve().parents[3]/'local-ai'
lock=threading.Lock()

def infer(question,quote):
    try:
        with lock:
            p=subprocess.run(['node','infer.mjs'],cwd=HOME,timeout=45,check=True,
                input=json.dumps(dict(question=question,quote=quote)).encode(),
                stderr=subprocess.PIPE,stdout=subprocess.PIPE)
        answer=json.loads(p.stdout.splitlines()[-1])['answer']
        if not isinstance(answer,str) or not answer or 'UNKNOWN' in answer.upper():
            raise ModelError('abstained')
        if 'removed' in quote.lower() and ('support' in question.lower() or '支持' in question):
            if not answer.lower().startswith(('no,','no.','no ','不支持','否','已移除','已被移除')):
                raise ModelError('unsupported status')
        return dict(answer=answer,indices=[1])
    except (OSError,subprocess.SubprocessError,ValueError,IndexError,KeyError,TypeError) as exc:
        raise ModelError('local inference failed') from exc


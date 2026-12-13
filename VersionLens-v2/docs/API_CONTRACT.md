# VersionLens API contract v1
Owner: GPT. Root F:\VersionLens. Python 3.12, FastAPI + SQLite; frontend plain HTML/CSS/JS served same origin. No build tools required.
GET /api/health -> {status:"ok", retrieval_mode:string, model_mode:string}
GET /api/catalog -> {products:[{id:string,name:string,versions:[string]}]}
GET /api/documents -> {documents:[{id:string,product:string,version:string,title:string,source_url:string,kind:string}]}
POST /api/documents JSON {product,version,title,source_url,text,kind:"user"} -> {document_id:string,chunks:number}
POST /api/ask JSON {question:string,product:string,version:string|null} -> {request_id:string,status:"answered"|"clarify"|"insufficient",answer:string,product:string,version:string|null,available_versions:[string],evidence:[{id:string,document_id:string,product:string,version:string,title:string,text:string,source_url:string}],conflicts:[{type:string,description:string,evidence_ids:[string]}],mode:string}
GET /api/evidence/{id} -> evidence object above (404 unknown).
POST /api/feedback JSON {request_id:string,rating:"helpful"|"unhelpful",comment:string} -> {saved:true}
Errors non-2xx JSON {detail:string}. UI must render user/document text with textContent, not HTML.
backend/app.py exports app; GPT owns root requirements.txt and launch scripts. Backend owns backend/** and tests/test_backend*. Frontend owns frontend/** only. Hunyuan owns hunyuan-test-docs/** only. GPT owns root/docs/data/integration tests.
Version filtering must occur before retrieval. Explicit version must never retrieve other versions. Missing version must clarify when facts differ. Unknown question insufficient, never fabricated citation. Extractive no-model mode must be visibly labelled. Facts/conflicts must have evidence IDs.

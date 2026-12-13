# VersionLens Frontend

原生 HTML / CSS / JS 前端（无构建工具、零外部 CDN 依赖），严格按 `docs/API_CONTRACT.md` 对接同源 FastAPI 接口。

## 文件清单

- `frontend/index.html`：主页面结构（问答工作台、文档管理视图、原生 `<dialog>` 原文证据详情弹窗）。
- `frontend/styles.css`：响应式双栏样式、状态/冲突视觉区分、`:user-invalid` 交互后表单校验与弹窗滚动隔离样式。
- `frontend/app.js`：状态管理、统一同源 API 请求封装、安全 DOM 渲染（全量 `textContent`，无 HTML 拼接）、追问重提、冲突定位与反馈提交。

## 静态托管约定（供 FastAPI 集成）

`index.html` 使用相对路径引用 `./styles.css` 与 `./app.js`，所有接口均请求同源 `/api/*`。
FastAPI 侧只需在挂载完 `/api/*` 路由后，将 `frontend/` 作为根静态目录托管（例如 `app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")`），即可直接通过 `http://127.0.0.1:8765/` 访问。

## 已覆盖接口与交互

- `GET /api/health`：顶栏健康指示、检索与模型模式标签；当检测到抽取式/无模型模式时显式展示横幅提示。
- `GET /api/catalog`：产品与版本下拉及快速切换芯片，支持不指定版本（传 `version: null`）。
- `POST /api/ask`：支持 `answered` / `clarify` / `insufficient` 三种状态；追问状态提供一键选版本重提；展示冲突提示并可点击 `evidence_ids` 高亮及查看原文。
- `GET /api/evidence/{id}`：点击证据卡片或冲突引用编号时，在原生 `<dialog>` 中实时拉取并展示保存原文、元数据与安全外链。
- `GET /api/documents` 与 `POST /api/documents`：文档列表多维筛选、用户文档导入（`kind: "user"`），导入成功后自动刷新目录与列表。
- `POST /api/feedback`：支持每条回答的 `helpful` / `unhelpful` 评分与补充说明保存。

# VersionLens 零基础面试通关与代码精讲手册

> 这份手册专为**算法/工程零基础**同学编写：用大白话讲透项目里每一个核心模块，并标明对应的代码文件位置，帮你把 85→90+ 的项目真正变成自己的面试底气。

---

## 一、3 分钟项目介绍（背熟这套逻辑，不用死记硬背）

按 **痛点 → 核心方案 → 关键创新 → 实验验证 → 踩坑与迭代** 五步讲：

1. **业务痛点**：开发者查技术文档时，普通 RAG 或大模型经常把不同版本的知识混在一起（比如把 Python 3.12 新增的 `sqlite3.connect(..., autocommit=...)` 当成 3.11 也能用，或者不知道 `distutils` 在 3.11 是弃用、3.12 是移除）。
2. **核心方案**：我做了 **VersionLens**，一个“版本感知”的技术文档问答系统：
   - **存储与检索阶段先按 `(产品, 版本)` 强制隔离**，从源头杜绝跨版本污染；
   - **多路混合检索**（倒排索引 BM25 + 256 维子词/词元哈希向量 + RRF 融合），并做了按版本作用域缓存的增量索引；
   - **跨版本事实与签名冲突检测**：用户没指定版本时，系统自动对比各版本文档；如果答案因版本不同而冲突，不瞎猜，主动追问用户确认版本并给出双方原文证据。
3. **最大技术亮点（面试加分项）**：
   - 解决了**非对称跨版本冲突**（旧版本文档里根本没提某个新参数时，常规键值对比发现不了冲突）。我从官方 HTML 解析出函数签名块 `sig:<symbol>`，把“版本 B 签名有该参数，而版本 A 同名函数签名不含该参数”建模为 `signature_param` 非对称冲突，并在单版本问答时直接基于签名精确核验“有/无”。
4. **实验结果（实事求是，不吹 100%）**：
   - 在 **3 个产品（Python/Django/NumPy）、8 个版本、33 份官方文档、3,089 个分块** 上构建了 **210 题综合基准** + **额外 40 题泛化与回归测试集**；
   - 三组对照：混合池 A 组 22.9% → 版本隔离 B 组 69.1% → 完整 C 组 **85.2%**（冲突检测 F1 = **0.976**，过度追问率从 35% 降至 **5%**，引用原文一致 100%，平均单题 ~40ms）；
   - 同 15 题对比离线签名核验（93.3%, 21ms）与本地 Qwen（60.0%, 2848ms），据此设计了**自适应大模型路由策略**：确定性签名核验走快路径（`signature-verified-fast-path`），开放解释类问题再调用大模型（`llm-synthesis`）。
5. **真实迭代故事（面试官最爱听）**：
   - 早期测试发现 `Does sqlite3.connect accept the autocommit parameter?` 检索相关但答非所问，排查发现是 `api:Connection.autocommit` 短定义劫持了检索且缺少签名核验；随后补了签名解析与非对称冲突检测；第二轮盲测又发现换种口语问法（如 `sqlite3.connect 能传 autocommit 吗？`、`Can I pass autocommit=True to sqlite3.connect()?`）会退化，于是升级了参数意图识别并加入 40 题零模板盲测和自动化回归测试。

---

## 二、零基础大白话讲透 6 个核心技术点

### 1. 为什么要先过滤版本，再做检索？（Pre-filtering）
- **代码位置**：`backend/core/db.py` 的 `chunks_in_scope(product, version)`
- **大白话原理**：
  如果先把 3.11、3.12、3.13 的文档混在一个大池子里检索，再把 top-K 结果过滤出 3.11，很可能 top-K 全被 3.12 占满了，过滤完剩下 0 条或者漏掉关键段落（召回率暴跌）。
  我们的 SQLite 查询直接写死 `WHERE product = ? AND version = ?`，**检索打分只发生在目标版本的分块集合里**，既保证 0% 跨版本泄漏，又减少候选集大小、提升速度。

### 2. BM25 公式是什么？IDF 有什么作用？
- **代码位置**：`backend/core/retrieval.py` 的 `_bm25_for_subset()`
- **大白话理解**：把文档当成图书馆里的书，用户问 `"What is the default cached_statements value?"`：
  - **TF（词频）**：一个词在这段话里出现次数越多，越相关；但 BM25 用参数 `k1 = 1.5` 做**饱和压缩**（出现 10 次不会比出现 2 次高 5 倍，防止某段话重复刷词作弊）。
  - **文档长度归一化**：用参数 `b = 0.75` 和平均长度 `avg_len`，防止超长段落因为字多占便宜。
  - **IDF（逆文档频率）**：`log(1 + (N - df + 0.5) / (df + 0.5))`。`df` 是包含这个词的文档数。像 `default`、`value` 几乎每篇文档都有（`df` 很大），所以 IDF 很低、权重小；而 `cached_statements` 极少出现（`df` 很小），IDF 极高，**决定性拉开相关性差距**。
  - **倒排索引（Inverted Index）**：我们预先建好了 `词 -> [(文档编号, 词频), ...]` 的字典 `postings`，查询时只遍历包含查询词的文档，不用每次扫全库。

### 3. 你的“向量检索”是什么原理？和深度 Embedding 有什么区别？
- **代码位置**：`backend/core/retrieval.py` 的 `_embed_text()` 和 `_cosine()`
- **一定要诚实说明**：本项目离线版用的是 **256 维词元 + 字符 3/4-gram 特征哈希向量（Feature Hashing）**，**不是**神经网络预训练的深度语义 Embedding（如 BGE/OpenAI Embedding）。
- **大白话原理**：
  - 把每个词和它的 3/4 字符切片（比如 `autocommit` 切成 `<au`, `aut`, `uto`, ...）用 `blake2b` 哈希映射到 256 个槽位里累加，再做 L2 归一化，最后算查询向量和文档向量的**余弦相似度**。
  - **优点**：零外部模型依赖、纯 CPU 毫秒级运行、能捕捉词形变化和复合词局部相似性（如 `deprecated` vs `deprecation`）。
  - **局限**：无法理解完全不同字面的同义改写（如 `crash` vs `segfault`），后续可无缝替换为 BGE-small / text-embedding-3 做对照。

### 4. RRF（Reciprocal Rank Fusion，倒数排名融合）是什么？
- **代码位置**：`backend/core/retrieval.py` 的 `search()`
- **公式**：
  $$\text{RRF}(d) = \frac{0.78}{60 + \text{rank}_{\text{BM25}}(d)} + \frac{0.22}{60 + \text{rank}_{\text{Vec}}(d)}$$
- **为什么用排名融合，而不直接把 BM25 分数和余弦相似度相加？**
  因为 BM25 分数范围可能是 `0 ~ 25`，而余弦相似度永远在 `0 ~ 1`，**量纲不同直接相加会被 BM25 淹没**。RRF 只看各路检索的**排名（第 1 名、第 2 名……）**，常数 `k = 60` 平滑头部排名差异，既稳健又不需要调复杂的分数归一化参数。

### 5. 非对称跨版本冲突怎么检测？（本项目核心特色）
- **代码位置**：`backend/core/ingest.py`（`_extract_signature_chunks`）+ `backend/core/facts.py`（`parse_signature_params`、`detect_conflicts`）
- **面试必考题**：“旧版本 3.11 压根没有 `autocommit` 参数，文档里不提它，你怎么检测出 3.11 和 3.12 冲突？”
- **标准答法**：
  1. **入库时抽取签名**：解析官方文档的 `<dt id="...">`，生成专门的 `sig:sqlite3.connect` 分块，记录每个版本该函数的完整参数列表。
  2. **提取两类签名事实**：
     - `signature_callable`：记录 `sqlite3.connect` 在 3.11 的全量参数集合 `{database, timeout, ...}`，在 3.12 的全量参数集合 `{..., autocommit}`；
     - `signature_param`：记录 `sqlite3.connect.autocommit = present`。
  3. **非对称比对**：在 `detect_conflicts(..., cross_version=True)` 中，只要发现某个参数在版本 B 存在，就反查其他版本里同一个 `signature_callable` 的参数集合——如果版本 A 存在该函数但集合里**没有**这个参数，就判定为 `signature_param` 冲突（`absent in 3.11 vs present in 3.12`），并把两个版本的签名块 ID 都作为证据返回。

### 6. 如果文档涨到 100 万条怎么办？（系统扩展性）
- **当前优化**：已实现线程安全的作用域内存索引缓存 `_ScopeIndex`（按 `scope_signature = (文档数, 最新创建时间)` 自动失效），3,089 分块下查询 ~30–40ms。
- **百万级演进方案**（面试这样答显出工程视野）：
  1. **词法检索层**：从内存 Python 倒排迁移到 **SQLite FTS5** 或 **Elasticsearch / OpenSearch**（按 `product + version` 做过滤/分片）。
  2. **向量检索层**：引入稠密 Embedding（如 BGE-M3）+ **ANN 向量库（Qdrant / Milvus / pgvector HNSW）**，并用 metadata filter 保持版本预过滤。
  3. **事实与签名层**：把 `extract_facts` 从查询时在线抽取改为**入库时离线预抽取写入 SQLite/PostgreSQL 索引表**，查询时直接 `O(log N)` 查表比对。
  4. **缓存层**：用 Redis 缓存高频 `(product, version, normalized_query)` 结果。

---

## 三、面试官现场让你改代码？3 个高频实操速查

1. **“现场加一条新的冲突检测规则（比如检测返回值变化或新增支持状态词）”**
   - 打开 `backend/core/facts.py`：
     - 支持状态同义词表在 `_SUPPORT_NORMAL`（第 70–85 行）；
     - 正则模式在 `_SUPPORT_PATTERNS` / `_NUMERIC_PATTERNS` / `_CONFIG_PATTERNS`；
     - 改完立刻跑 `pytest -v VersionLens-v2/tests/test_versionlens.py` 验证。
2. **“调整 BM25 和向量在 RRF 里的权重”**
   - 打开 `backend/core/retrieval.py` 搜索 `_RRF_K`，修改 `0.78` 和 `0.22` 两个权重系数，然后跑 `python VersionLens-v2/experiments/run_benchmark.py` 看消融指标变化。
3. **“新增一种中文口语问法支持（比如‘xxx 带不带 yyy’）”**
   - 打开 `backend/core/answer.py` 的 `_PARAM_EXIST_PATTERNS` 与 `_YES_NO_ZH_CUE`，在中文动词正则里追加关键词，然后在 `tests/test_versionlens.py` 加一条断言跑 `pytest`。

---

## 四、给零基础同学的 3 天速成复习计划

- **第 1 天**：自己运行一遍 `offline.cmd`、`pytest -v VersionLens-v2/tests/` 和 `python VersionLens-v2/run.py check`，在网页上亲手测 5 个问题（重点测 `sqlite3.connect` 的 `autocommit` 在 3.11 / 3.12 / 未选版本下的不同表现）。
- **第 2 天**：通读 3 个核心文件（每个也就 200–400 行）：`facts.py` → `retrieval.py` → `answer.py`，对照本手册把核心函数名和作用连成一条流程图。
- **第 3 天**：对照 `experiments/README.md` 记住关键数字（3 产品、8 版本、33 文档、3,089 块、210 题 80.5%、冲突 F1 0.923、40 题盲测结果、本地 Qwen 延迟 vs 精度权衡），并自己试着不看提示口述一遍“3 分钟项目介绍”。

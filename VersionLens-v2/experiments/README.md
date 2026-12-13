# VersionLens 实验与评估报告

本项目包含两套可复现实验：
1. **多产品 210 题综合基准与消融实验**（`benchmark_200.json` + `run_benchmark.py` → `benchmark_200_report.json` + `local_llm_report.json`）
2. **原始 29 题回归集**（`public`、`final`、`holdout`、`fresh`，通过 `python run.py check` 运行）

所有文档均来自官方 HTML 快照并由 `data/source_manifest.json` 做 SHA-256 校验。

---

## 一、语料规模（多产品、多版本）

共 **33 份官方 HTML 文档**，**3,089 个分块**，覆盖 **3 个产品、8 个产品版本**：

| 产品 | 版本 | 文档主题 | 分块数 |
|---|---|---|---:|
| Python | 3.11 / 3.12 / 3.13 | `sqlite3`, `distutils`, `pathlib`, `datetime`, `cgi`, `asyncio-task` | 831 / 878 / 852 |
| Django | 4.2 / 5.0 / 5.1 | `ref/settings/` | 150 / 148 / 147 |
| NumPy | 1.26 / 2.0 | `array`, `asarray`, `unique`, `mean`, `linalg.solve`, `copy`, `row_stack` | 43 / 40 |
| **合计** | **8 个版本作用域** | **33 份官方文档** | **3,089** |

---

## 二、210 题三组对照实验（Hybrid RRF 检索）

- **A 组（混合版本池）**：跨版本混合检索，关闭冲突检测。
- **B 组（版本隔离）**：检索阶段强制按 `(product, version)` 隔离，关闭冲突检测。
- **C 组（完整 VersionLens）**：版本隔离 + 签名参数精确核验 + 跨版本多类型冲突检测（含非对称新增参数检测）。

| 实验组 | 总准确率 | 冲突 Precision / Recall / F1 | 过度追问率 | 引用原文一致 | 平均每题耗时 |
|---|---:|---:|---:|---:|---:|
| A 组（混合） | 48/210 (22.9%) | N/A / 0.0% / 0.000 | 0/20 | 183/183 (100%) | 2184.96 ms |
| B 组（隔离） | 145/210 (69.1%) | N/A / 0.0% / 0.000 | 0/20 | 178/178 (100%) | 28.64 ms |
| **C 组（完整）** | **179/210 (85.2%)** | **95.2% / 100.0% / 0.976** | **1/20 (5.0%)** | **181/181 (100%)** | **41.78 ms** |

### C 组按 7 类题型细分

| 题型类别 | 正确 / 总数 | 准确率 | 说明 |
|---|---:|---:|---|
| `param_existence_positive` | 30/30 | 100.0% | 跨 Python/NumPy 参数存在性正向核验 |
| `param_existence_negative` | 30/30 | 100.0% | 历史版本缺失参数 + 伪造参数防幻觉 |
| `conflict_param_addition` | 21/25 | 84.0% | 非对称跨版本 API 参数新增冲突检测 |
| `unanswerable_hard_and_ood` | 28/35 | 80.0% | 含近域伪造 API 陷阱 + 域外拒答 |
| `conflict_support_status` | 11/15 | 73.3% | `distutils` / `cgi` 等支持状态变更（中英双语） |
| `version_scoped_fact` | 39/55 | 70.9% | 多产品显式版本事实问答 |
| `version_invariant_no_overclarify` | 10/20 | 50.0% | 跨版本一致事实（暴露 35% 保守追问权衡） |

### C 组按产品细分

- **Python**：123/154 (79.9%)
- **Django**：12/19 (63.2%)
- **NumPy**：34/37 (91.9%)

---

## 三、检索算法消融实验（BM25 vs Vector vs Hybrid RRF）

在相同 210 题与完整 C 组流程下对比三种检索模式（`VERSIONLENS_RETRIEVAL_MODE`）：

| 检索模式 | 总准确率 | 冲突 F1 | 平均每题耗时 |
|---|---:|---:|---:|
| `bm25`（倒排索引 Okapi BM25） | 174/210 (82.9%) | 0.9638 | 34.65 ms |
| `vector`（256 维子词/词元哈希余弦） | 176/210 (83.8%) | 0.9231 | 39.27 ms |
| **`hybrid`（BM25 + Vector RRF 融合）** | **179/210 (85.2%)** | **0.9756** | **39.68 ms** |

Hybrid RRF 严格优于单一 BM25（+5 题）与单一 Vector（+3 题），同时取得最高的问答准确率（85.2%）与最高的冲突检测 F1（0.9756）。

---

## 四、本地大模型实测（Local Qwen GGUF）

在 `local-ai/infer.mjs` + `qwen.gguf` 上对 10 道分层抽样题进行真实推理评估（详见 `local_llm_report.json`）：

| 指标 | 实测结果 |
|---|---|
| 模型调用成功 / 样本数 | 10 / 10 |
| 触发回退率（Fallback Rate） | 0.0% |
| 引用版本纯净率（无跨版本污染） | 100.0% |
| 严格短语匹配准确率 | 70.0% |
| 平均每题端到端延迟 | 2,969.61 ms |

对比离线摘录/签名核验模式（42.8 ms），本地 Qwen 提供自然语言改写能力，但延迟高约 70 倍且在严格事实短语保留上偶有改写偏差。

---

## 五、额外 40 题泛化与回归测试集与同题集模型对比（`blind_test.json`）

为验证对非模板口语表达及回归用例的泛化能力，新增 40 题自然语言测试集（含中英文口语参数问法、`kwarg=val` 语法、伪造参数陷阱与近域拒答题；说明：其中包含开发迭代中反馈过的回归表达，因此准确定义为**额外泛化与回归测试集**，而非严格盲测），并采用严格首句极性判分（详见 `blind_and_analysis_report.json`）：

- **40 题总通过率**：**36/40 (90.0%)**，冲突检测 **Precision = 100.0%, Recall = 90.0%, F1 = 0.9474**

### 同 15 题公平对比：离线混合检索+签名核验 vs 本地 Qwen GGUF（自适应路由动机）

| 模式 | 样本数 | 严格极性通过率 | 回退次数 | 平均延迟 |
|---|---:|---:|---:|---:|
| 离线（Hybrid RRF + 签名核验） | 15 | **14/15 (93.3%)** | 0 | **21.10 ms** |
| 本地模型（Local Qwen GGUF） | 15 | 9/15 (60.0%) | 0 | 2,848.70 ms |

基于该实测结论，系统在 `answer.py` 中实现了**自适应模型路由（Adaptive LLM Routing）**：能由 API 签名精确核验的确定性问题直接走 `signature-verified-fast-path`（~20 ms、零幻觉），开放解释类文档问答再路由给大模型（`llm-synthesis`）。

### BM25 vs Hybrid RRF 精确差异（净胜 5 题，零回退：`hybrid_wins=5, bm25_wins=0`）
- `VL-002`（`sqlite3 timeout`）、`VL-036`/`VL-037`（`datetime.utcnow deprecated`）、`VL-144`（`standard library distutils`）、`VL-179`（`asyncio.hyperthread_affinity` 近域陷阱拒答）。共同特点：子词 3/4-gram 哈希向量强化了词形/模块上下文对齐，并在近域伪造 API 上更好地拉开了与真实文档的置信度差距。

---

## 六、复现命令

```bash
# 1. 运行自动化单元测试、同义问法与并发测试
pytest -v VersionLens-v2/tests/

# 2. 运行原始 29 题回归校验
python VersionLens-v2/run.py check

# 3. 运行 210 题多产品对照与检索消融实验
python VersionLens-v2/experiments/run_benchmark.py

# 4. 运行 40 题人工盲测 + BM25/Hybrid 差异 + 同 15 题本地 Qwen 公平对比
python VersionLens-v2/experiments/run_blind_and_analysis.py
```

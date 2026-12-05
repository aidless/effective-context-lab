# 五问 · effective-context-lab（2026-12-05）

题面来源：`python3 scripts/five_questions.py prompt --project effective-context-lab`（唯一载体
`.agent-memory/prompts/five-questions.md`）。本轮所有数字都是当场命令输出；没测的写「未测量」。
基线：`pytest tests -q` = 44 passed（审计开始时）→ 收尾 55 passed。

---

## ① 把性能提升 100 倍

**基线（改动前旧实现）**：把 `git show cea65b6^:effective_context_lab/probes.py` 复制成
`/tmp/fq/probes_old.py`，与新实现**在同进程里交替各跑 5 次取 min**（避免两次进程的冷热差异）：

| seq_len（标称） | 旧实现 | 新实现 | 倍数 |
|---|---|---|---|
| 4,096 | 0.3 ms | 0.1 ms | 4.3× |
| 65,536 | 9.6 ms | 1.6 ms | 6.0× |
| 262,144 | 53.2 ms | 8.7 ms | 6.1× |
| 1,000,000 | **213.6 ms** | **33.8 ms** | **6.3×** |

**瓶颈依据**：cProfile 生成 1M 探针 → `_tokenize` 被调 **67,551 次**、占 34%（旧
`probes.py:253-258` 每追加一段变体就 `split()` 一次；另有 1 次 79 万词的 `split` + `join`）。
改法是「变体按种子轮转成一个周期 → 先算要追加几个变体 → `list * n` 一次成型 → 单次 join」
（`effective_context_lab/probes.py:243-270`）。

**峰值内存**（tracemalloc，单次生成）：1M 配置 **99.5 MB → 19.1 MB**（5.2× 更省）；
262,144 配置 26.3 MB → 5.0 MB。注意 tracemalloc 会把耗时放大到 15.4 s / 26.3 ms，那一列只用于内存。

**为什么 100× 不成立（端到端）**：`data/1m-full-matrix-20261101-185523.json` 25 个 cell 的
`avg_latency_ms` 均值 = **14,014 ms**；解析旧实现在其中占 213.6 ms = **1.5%**。即使生成耗时归零，
这条流水线也拿不到 2×——真瓶颈是等模型吐 1M token 的 HTTP 时间，不是本地拼接。

**剩余瓶颈（本地那 1.5% 里）**：最后一次 793,661 词的 `" ".join` = 11.1 ms（占新的 33.8 ms 的 33%），
其余是 79 万指针的两次切片 + 一次拼接。再往上要改成「块字符串重复」而不是「词表拼接」，
预估还能省 ~20 ms，相对端到端 1.5% 再降 0.15% → 不值得，未做。

**裁决：采纳 6.3×（字节级等价，见下）；不采纳「100×」这个目标。**
等价性证据：120 个配置（6 任务 × 5 位置 × 2 种子 × 2 长度）+ 4 个 262,144 配置，新旧
`text`/`actual_len`/`needle.position` 全等，mismatches=0；变异注入（`[:insert_at]`→`[:insert_at-1]`）
golden 立即变红。提交 `cea65b6`。

---

## ② 删掉一半代码，同时保留所有功能

**行数（`wc -l` 真实输出）**：包 943 行（clients 240 + `__init__` 62 + probes 311 + runner 250 +
scoring 80）；tests 500；scripts 376（plot 194 + run_benchmark 182）；eval 160；合计 **1979**。
「删一半」= 要在包内砍掉 **471 行**。

**覆盖率（先证明哪些行是活的）**：仓库根名含字面反斜杠，直接跑
`pytest --cov` 会报 `No source for code: '/home/liuzewen/F:/deepseek/...'`（coverage 把 `\` 当分隔符）；
把包与测试复制到 `/tmp/fq/cov` 后测得：

```
effective_context_lab/__init__.py       6      0   100%
effective_context_lab/clients.py      103     49    52%   39, 80-117, 127-169, 216, 220, 225
effective_context_lab/probes.py       185     11    94%   112, 189-194, 282, 285, 295, 302, 304
effective_context_lab/runner.py        99      5    95%   80-83, 235
effective_context_lab/scoring.py       42      4    90%   37, 39, 68, 79
TOTAL                                 435     69    84%
```

**已做的去重（有判据的「删」）**：`scripts/plot_results.py` 里 6 个热力图分支是同一段调用
各抄一遍（只差文件名/标题/seq 轴），改成 `HEATMAPS` 表 + 一个循环：文件 194 → 180 行、
`main()` 75 → 45 行。功能零变化的证据比测试更硬——改动前后各跑一次脚本，**7 张 PNG 的
sha256 逐张相同**（`sha256sum -c` 全 OK：heatmap-1m `5f62933a7876`、aggregation `03b8b7de3b58`、
multichoice `e0107b6660b6`、multi_doc_qa `28a4fa387e04`、multineedle `215f2c8db597`、
variable-tracking `66bc491b9d21`、latency `6c85b11bec65`）。提交 `6725d2b`。

**为什么「一半」不采纳**：成段的复制就上面那 60 行，已删 14 行；剩下 943 行是 5 个模块的公共
API + docstring + 错误分支——`runner.py:79-84 cell()` 被 `scripts/run_benchmark.py:135` 使用，
`ModelClient.complete_full` 被 MockClient 继承使用（覆盖率显示的未覆盖是子类覆盖的 HTTP 实现，
不是死代码）。真正零使用的只有接口残渣，共约 25 行：
`probes.py:109 needle_index`（声明后从未读）、`probes.py:35 density`（从未被生成器读，见 ③）、
`clients.py:39` 抽象默认体。按 AGENTS.md 第 34 条「死代码只提不删」，不动公共 API。

**裁决：不采纳「删一半」；采纳去重 14 行（7 图 SHA 全等），3 处接口残渣进待办。**

---

## ③ 找出所有潜在的边界条件和逻辑漏洞

按类扫（每类写「查了什么 / 结论 / 复现」）：

**3.1 输入域**
- `needle_position`（`probes.py:96-104`）在 seq_len ≤ 2 时返回 1，越界 1 位：实测
  `needle_position(n, 0.5)` = 1/1/1/2 for n=1/2/3/4。生成侧用
  `insert_at = min(needle_position(...), len(hay_words))` 兜住：`seq_len=1` 实测生成 7 词、
  `needle.position=0`、无异常。**结论：无实际影响，但语义边界不一致** → 待办。
- position_frac 取 [0,1] 外的值被 clamp（`needle_position` 内 `max/min`），实测不崩。
- 任务分支 `generate_question` / `expected_answer`（`probes.py:282-304`）在非 single_needle 任务
  上有未覆盖分支（94% 覆盖），未见错误输出。

**3.2 数值口径（真漏洞）**
- `runner.py:181`：`prompt_tokens = resp.get("prompt_tokens", 0) or case.actual_len`，而
  `case.actual_len` 是**词数**：1M 配置实测 793,661 词 vs 真实 token 996,419 → 回退路径**低报 20.3%**。
  触发条件：provider 不返回 usage。本轮只修了「cell 层不落盘 token」（见 ⑤ / `a31679d`），
  这个回退本身**不修**：改口径会改变已发布数据的含义，且现有 8 个 per-case 文件的
  `prompt_tokens` 全非 0（996,364~996,506），未触发。→ 待办。
- `runner.py:182` 评分固定 `method="exact_match"`；`scoring.multi_choice_accuracy`（`scoring.py:76-80`）
  只在测试里被调用 → 多项选择任务的判分口径与 README「RULER 惯例 exact_match 或
  multi_choice_accuracy」不一致。**不修**：换口径会让已发布的 multi-choice 分数不可比，
  需要重跑 25 格（真实 API 成本）。→ 待办，并在 README 写明「现有分数按 exact_match」。
- **数据契约**：13 个 `data/*.json` **全部**缺 `expected` 列（实测 13/13），有 `prediction`
  → 落盘数据只能复算准确率，不能复算单条对错。更重的一条：`data/` 里 per-case 结构（`results`）
  **不是仓库任何脚本写出来的**——`grep -rn '"results"' --include=*.py` 只命中 `plot_results.py`
  的读取端和 `eval/run_cases.py`；`scripts/run_benchmark.py:100-102` 写的是聚合 `cells` 结构。
  **结论：`data/` 不可由仓库脚本复现**（见 ④）。

**3.3 数据一致性**
- `load_latest` 取字典序最大文件 → 易变量追踪读到只有 22 格的旧文件，缺 (1000000, 0.5/0.75/1.0)
  三格，图上是一片空白，配套的 3 格文件永不读取。已修（`481d144`）；RED 反证：把
  `load_merged` 退化回旧语义后复算断言 → `missing=[(1000000,0.5),(1000000,0.75),(1000000,1.0)]`，
  `test_variable_tracking_grid_is_complete` 必红。
- 易变量追踪 25 格跨两条路由：22 格 `nvidia/deepseek-ai/deepseek-v4.1-flash` + 3 格
  `opencode-go/deepseek-v4.1-flash`，README 原把它们当一张图。图题已标 provider；
  **两路由的可比性未测量**（同一模型名，服务端可能不同版本）。
- `data/1m-full-matrix-*.json` 的 cell 只有 `['seq_len','position_frac','density','accuracy',
  'n_cases','avg_latency_ms']`，没有实测 token → headline 矩阵这一层无法回答「真的发了 1M token 吗」。
  已修（`a31679d`，向后生效，旧数据不回填）。

**3.4 失败注入 / 真实传输（覆盖缺口）**
- `clients.py:80-117`（`OpenAICompatClient.complete`）与 `127-169`（`complete_full`）**零覆盖**：
  测试只用 MockClient（继承基类的 `ModelClient.complete_full`），URL 拼接、usage 解析、重试
  一次都没被执行过。
- 重试策略（`clients.py:103-115`）：退避 `retry_backoff * (attempt+1)`、无 jitter、
  不读 `Retry-After`、**任何**异常都重试（400/401 鉴权失败也重试 max_retries 次）。
- **不本轮修**：要起本地 http stub 注入失败，超出「亚分钟 CPU 活」的范围 → 待办。

**3.5 资源上限**：1M 探针单次 context 字符串 ≈ 4.7 MB（793,661 词），25 格 × 2 repeats 串行、
不驻留内存；本机磁盘只剩 ~21 GB，本轮没在仓库写大文件（PNG 副本都在 `/tmp`）。

**3.6 时序 / 权限**：延迟含 HTTP 往返、无流式；`--timeout 180` 对实测均值 14 s（聚合任务 64 s）
够用。鉴权只走构造参数 `api_key`，CLI 参数表（`scripts/run_benchmark.py:27-42`）没有 `--api-key`
——这是安全默认（不把 key 放进命令行历史），不修。

---

## ④ 假设有无限时间，重审整个方案

**当前方案里最贵的一个决定**：用「空白切分 + 固定 1.26 膨胀」造 token，且只在**单一模型、
单一 provider、单一密度（density 恒 1.0）**上把 6 类任务跑到 1M。

证据：`probes.py:249-270` 只用 `_tokenize`（split）计数；`NIAHConfig.density`（`probes.py:35`）
从未被生成器读取（`grep -rn density` 只有定义、CLI 常量与落盘三处）；13 个数据文件里
准确率**方差为 0**（全 1.0）。

**为什么它贵**：整篇结论「1M 内无衰减」建立在一个**没有区分度的仪器**上——6 类任务 × 25 格
全 1.0，无法区分「窗口完美」与「任务太简单」。仪器缺**负控制**：没有任何一个必须失败的格子
（同模型 2M、已知会衰减的模型、或把事实数 ×4 的高密度任务）。没有负控制，"全对" 就不是证据。

**如果今天重做**：
1. 每个任务先跑一档**必须失败**的负控制（2M 针 / 事实数 ×4 / 换 32K 模型）；拿不到失败就说明
   该任务在此规模没有区分度，结论要降级成「本探针在此规模测不出衰减」。
2. `data/` 由仓库内脚本生成，per-case 落 `expected`/`prediction`/`usage`（现在 13/13 没有 expected）。
3. 用 provider 返回的 usage 反推真实 token，而不是常量 1.26（1M 标称 vs 实测 996,419/1,000,000，
   差 0.36%——这一条其实没问题，但现在是「碰巧对」而不是「被验证」）。

**迁移成本 / 回滚点**：① 需要 API 预算（1 个任务 25 格实测 ≈ 12 min）；② 纯新增字段 + 一个
`--save-cases`，回滚 = 不读新字段；③ 零成本，只改标注。回滚点：`data/` 只增不改。

**与 ①② 的交叉**：真 tokenizer 化不影响 ①（生成 0.03 s/格，仍不是瓶颈），也不影响 ②（行数不变）；
负控制会新增数据文件但不改代码，不会让 ① 的 6.3× 失效。

---

## ⑤ 以顶级工程师标准打磨一遍

| 项 | 现状证据 | 改法 | 验证 | 状态 |
|---|---|---|---|---|
| 文档与实现不同步 | README 写 44 项测试 / 5 张图 / 「两张图脚本里暂无分支」；实际 55 / 7 / 有分支 | 改数字与说明 | `grep -n "44 项" README.md` 只剩 `--seq-lens` 里的 44 | 已做 `439fcbd` |
| 图不可由脚本复现、读数错文件 | 2 张图无生成分支；易变量追踪读 22 格旧文件 | `load_merged` + 表驱动 | 7 张图 sha256 全等；RED 反证 | 已做 `481d144` `6725d2b` |
| 矩阵无 token 审计 | 旧 `to_dict` cell 只有 6 个键 | cell 落盘实测 `prompt_tokens` | 新测试 + 55 passed | 已做 `a31679d` |
| 真实 HTTP 零覆盖 | clients.py 52% | 本地 `http.server` stub 注入 429/500/坏 JSON | 覆盖率 ≥80% 且失败分支变红 | 待办（成本：半天） |
| 数据不可复现 | 13/13 无 `expected`；`data/` 非仓库脚本产物 | `--save-cases` + schema 冻结测试 | 新跑一份 data 能被脚本复算出同一准确率 | 待办（成本：1 次真实跑） |
| CI 不含 eval | `.github/workflows/ci.yml` 只跑 `python3 -m pytest tests/ -q` | 加一步 `python3 eval/run_cases.py` | 本机先跑 20/20，再进 CI | 待办（需 push 才验） |
| 接口残渣 | `needle_index` / `density` / `needle_position` 小长度 | 只提不删（AGENTS 34） | — | 待办 |

---

## 待办 / 未做

1. **负控制实验**（最高优先）：2M 针 / 事实数 ×4 / 32K 模型，任选其一先跑；没有必失败的对照，
   「全对」不构成证据。
2. 真实 HTTP 路径测试（本地 stub）：覆盖 `clients.py:80-117/127-169`，顺带锁「400 不该重试」。
3. `--save-cases` 让 `data/` 可复现（per-case `expected`/`prediction`/`usage`）+ schema 冻结测试。
4. multi_choice 判分口径切换（需重跑 25 格，旧分数不可比，要人决定）。
5. density 维度：实现它，或从 `NIAHConfig`/docstring/CLI 里删掉（二选一）。
6. `needle_position` 在 seq_len ≤ 2 的路由语义（`max(1, min(seq_len-2, ...))` 小长度无意义）。
7. CI 增加 `eval/run_cases.py` 与 `plot_results.py` 冒烟（含图 hash 断言）。
8. `clients.py` 重试：加 jitter、读 `Retry-After`、只对 5xx/超时重试。

## 收尾

- **五条裁决**：① 采纳 6.3×、否 100×（字节级等价 + 端到端只占 1.5%）；② 不采纳「删一半」，
  采纳去重 14 行（7 图 SHA 全等）；③ 采纳 3 个真问题的修复（读数错文件 / 矩阵无 token 审计 /
  文档漂移），2 个口径问题与 1 个传输层缺口登记不修并写明成本；④ 最贵决定 = 无负控制的
  单模型单密度仪器，重做方案带迁移成本与回滚点；⑤ 采纳 4 项能当场验证的打磨，其余进待办。
- **未做 / 做不到**：真实 HTTP 测试（需 stub，超本轮亚分钟约束）、`data/` 复现（需 1 次真实 API 跑）、
  负控制（需 API 预算与决策）、density 实现（会改变生成内容 → 污染已发布数据）、
  两条路由的可比性（需重跑对照）。
- **最值得先做的一件事**：给仪器加**负控制**。现在「25 格全 1.0」既可能是窗口好，也可能是
  任务太简单；没有一条能失败的对照，后面所有优化都在优化一个无法证伪的结论。

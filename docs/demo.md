# 运行示例：从一个问题到笔记入口

DifyNotes是一个用于尝试Dify工作流的笔记检索小项目：用Dify编排检索，把返回结果校验到原文，再通过固定评测检查定位质量。它返回可继续阅读的笔记与片段，不生成知识问答长文。

建议先运行下面的离线合成样例，再看职责图和[结果摘要](results.md)。完整合成资料准备及Dify环境配置见[README](../README.md#完整dify配置)。当前没有可供公开使用且已核验的界面截图或录屏，本页用源码对应的结构图说明流程；图不是运行截图，不证明已部署网站或完成界面验收。

## 一分钟离线样例

Python 3.10+，在项目根目录运行：

```sh
python3 -m portable_bm25 cache
```

命令读取包内两篇新合成笔记，现场构建索引并查询，不读取私人资料、不联网、不启动服务。2026-11-27实际执行返回一条结果，以下仅摘录字段；完整命令还会输出评分分量、章节与片段ID：

```json
{
  "note_id": "sample-cache",
  "title": "缓存基础",
  "path": "demo/cache.md",
  "snippet": "# 缓存基础\n缓存 cache 保存可复用结果，减少重复计算。\n",
  "score": 0.373213667856197,
  "score_kind": "note_bm25_not_probability"
}
```

这是实际合成样例输出，不是历史真实笔记的截图，也不是Dify在线调用的替身。分数不是相关概率；这里的path是样例资料标识，不是已经发布的网页URL。

## 路线一：Dify编排，Python负责检索

```mermaid
flowchart TD
    Q[查询客户端] --> A[Python API /api/gate/search · gate off]
    A --> W[Dify Workflow Service API]
    W --> S[Start：query与mode]
    S --> H[HTTP节点：调用受鉴权的 /retrieval]
    H --> R[Python：来源校验与hybrid检索]
    C[本地笔记片段与成功向量缓存] --> R
    R --> L[BM25词汇评分与向量相似度]
    R --> E{查询向量已缓存？}
    E -->|是| L
    E -->|否| O[官方embedding API]
    O --> L
    L --> N[融合与笔记聚合 · 最多5篇 · 额外gate关闭]
    N --> F[Dify End：返回结果JSON]
    F --> V[Python API再次校验来源与配置身份]
    V --> Q
```

箭头表示调用与数据流，不是Dify画布截图。图中Python API和 `/retrieval` 属于同一个独立服务的不同入口；Dify通过HTTP回调检索端点。笔记向量在显式建库阶段准备，新查询缓存未命中才需要在线embedding。

| 部分 | 实际责任 |
| --- | --- |
| Dify | 接收工作流输入，执行HTTP节点，将返回体交给End输出，并提供工作流运行记录 |
| Python检索 | 准备分块、维护向量缓存、计算BM25与向量相似度、融合排序、聚合为不同笔记 |
| Python API与评测 | 校验来源、配置身份与运行结果；区分故障和空结果；保存评测并阻止未冻结配置进入验证 |
| 阅读客户端 | 根据返回ID打开笔记；新Top5路线尚未接入现有默认网页 |

对应代码：[公开工作流模板](../scripts/public_semantic_workflow.yml)、[API适配](../backend/semantic_service.py)、[缓存与检索](../backend/semantic.py)、[笔记排序](../backend/note_ranking.py)。这条路线没有把BM25、向量计算或回答生成交给Dify的LLM节点。直接在Dify画布测试时，Start的必填 `mode` 为 `gate_off`；通过API调用则传 `gate=off`，由适配层转换。gate off只关闭额外拒识层，hybrid原有候选cosine门槛仍保留。

运行在线检索需要有效凭据、可用embedding API与正确的服务网络。当前未验证在线可用性；历史跑通记录、health配置存在和缓存命中均不能代替新的在线验证。

## 路线二：独立BM25，供网站接入

```mermaid
flowchart LR
    D[获准笔记集合] --> B[portable_bm25：校验并构建索引]
    Q[查询文字] --> S[本地BM25评分与笔记聚合]
    B --> S
    S --> R[最多5篇：ID、原文片段与路径]
    R -. 待网站适配 .-> U[网站自己的笔记阅读路由]
```

[独立包](../portable_bm25/README.md)只使用Python标准库，不需要Dify、模型API或向量。实线部分可用上述合成命令执行，虚线表示尚待网站集成，不能解读为网站已经上线。网站负责稳定ID、授权资料和更新事务；资料增删改后应验证并重建索引。

## 如何解释结果

历史note-v2在同一资料库上完成三模式共90次真实Dify链路请求，0系统或来源错误。hybrid验证组关键词、描述均为5/5，但库外正确拒识0/5，因此未达到整体质量目标。独立BM25在同artifact旧30题离线对照中与历史BM25结果零差异：库内Hit@5为19/20、库外误报10/10；这是迁移一致性验证，不是新盲测。

后续balanced拒识的旧缓存诊断把库内命中从20/20降为9/20，丢失11个有效命中。减少库外误报不能抵消这个损失，所以当前保持gate off。新拒识题集的真实dev因上游API故障中断，没有完成新验证，错误不计作正确拒识。

完整指标及样本量、有限Gold、缓存顺序、Top5与旧Top3不可直接比较等限制见[结果摘要](results.md)。本页离线命令只验证合成输入到检索结果；它不验证模型API、Dify网络配置、公开部署、权限隔离或浏览器交互。现有本地默认仍是历史Top3经济检索，没有被本次文档整理切换。

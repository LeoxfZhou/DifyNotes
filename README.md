# DifyNotes · 笔记检索

## 项目介绍

一个用于尝试Dify工作流的笔记检索小项目。输入一个问题，返回相关笔记和原文片段，方便继续阅读；不生成知识问答长文。

项目尝试了BM25词汇检索、embedding向量检索和hybrid混合检索。向量使用 `text-embedding-3-small`，1536维；笔记级结果最多返回5篇不同笔记。另有仅使用Python标准库的 `portable_bm25`，可以独立运行，不依赖Dify、模型API或向量。

## 实现

```mermaid
flowchart LR
    Q[查询] --> A[Python API]
    A --> D[Dify工作流：Start → HTTP节点]
    D --> P[Python：检索、融合与笔记聚合]
    C[本地笔记与向量缓存] --> P
    E[embedding API：缓存未命中时] --> P
    P --> F[Dify End：返回JSON]
    F --> V[Python来源校验]
    V --> R[笔记入口与原文片段]
```

Dify负责输入、HTTP调用编排和结果输出；Python负责分块、缓存、BM25与向量评分、笔记聚合和来源校验。当前不使用LLM生成回答。独立BM25路线直接调用Python包，跳过Dify和embedding服务。

源码入口为 `backend/semantic_service.py`、`backend/semantic.py` 和 `backend/note_ranking.py`。更详细的职责图和实际合成输出见[运行示例](docs/demo.md)。图是结构示意，不是界面运行截图。现有本地默认网页仍使用历史Top3经济检索，尚未接入新Top5路线。

## 快速开始

需要Python 3.10+。在项目根目录运行：

```sh
python3 -m portable_bm25 cache
```

该命令只读取包内新编写的合成笔记，在本地构建并查询，不读取私人笔记，不访问网络。也可把整个 `portable_bm25/` 目录复制到另一项目使用。

```python
from portable_bm25 import Index

notes = [{
    "note_id": "demo-001",
    "title": "示例缓存笔记",
    "path": "demo/cache.md",
    "content": "# 示例缓存笔记\ncache 保存可复用结果，减少重复计算。",
}]
index = Index.build(notes)
results = index.search("cache", top_k=5, current_notes=notes)
```

网站负责提供获准笔记、稳定ID与阅读路由；包不会修改网站、部署页面或生成公开链接。增删改笔记后需校验并重建索引。中文匹配使用字符bigram，不等于语义理解，也不保证拒绝所有库外问题。输入、保存/加载、更新合同详见 [独立包说明](portable_bm25/README.md)。

## 完整Dify配置

下面使用合成笔记，在干净的独立代码副本中准备索引。示例不包含真实学习笔记、原始评测响应、向量或凭据；接入自己的资料前需确认使用与分享范围。

先建立Python环境并安装依赖。安装依赖及首次准备Tokenizer词表可能需要网络，但不等于调用embedding API：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.lock.txt
.venv/bin/python -m pip install tiktoken==0.9.0
.venv/bin/python scripts/prepare_demo_notes.py
.venv/bin/python scripts/build_index.py
```

`prepare_demo_notes.py` 从包内合成JSON创建Markdown，仅允许根目录 `notes/` 不存在或为空；发现已有任何文件会拒绝，不覆盖现有笔记。可用 `--output-dir <新的空目录>` 单独检查生成结果，但 `build_index.py` 与当前检索服务只读取项目根目录的 `notes/`，不会自动改读该自定义目录。合成包ID与Dify导入artifact的路径派生ID不同，阅读端须使用实际返回ID。

`build_index.py` 输出新artifact目录。以实际输出替换下面占位值，在进程环境中指定同一个版本，再预检：

```sh
export APP_LIBRARY_ARTIFACT='data/artifacts/REPLACE_WITH_GENERATED_ID'
export SEMANTIC_ARTIFACT_DIR="$APP_LIBRARY_ARTIFACT"
export SEMANTIC_STORAGE_DIR='data/semantic-index'
export TIKTOKEN_CACHE_DIR="$PWD/runtime/tiktoken-cache"
mkdir -p "$TIKTOKEN_CACHE_DIR"
.venv/bin/python scripts/embedding_prepare.py --artifact "$APP_LIBRARY_ARTIFACT" --storage "$SEMANTIC_STORAGE_DIR"
```

预检显示输入规模、未缓存用量与本地预算，不发送笔记到embedding API。首次预检可能下载Tokenizer词表到上述缓存目录；独立API服务也必须继承同一 `TIKTOKEN_CACHE_DIR`，以校验已验证的cl100k词表。使用已有可信词表的离线检查不等于验证过全新网络下载流程。配置服务端 `OPENAI_API_KEY`、确认输入资料并具有可用API额度后，才显式建库：

```sh
.venv/bin/python scripts/embedding_prepare.py --artifact "$APP_LIBRARY_ARTIFACT" --storage "$SEMANTIC_STORAGE_DIR" --build
```

`--build` 会把合成标题、章节与正文发送到官方embedding接口；成功向量可复用，新查询仍可能调用API。共享预算账本需保留，模型、维度、文本或来源变化后应重新检查索引与来源映射。

### 连接自己的Dify环境

此项目不是一键部署包。从全新Dify环境完整复现尚未验证，需要自行配置工作流和服务网络。

1. 自行准备Dify，导入 [通用工作流模板](scripts/public_semantic_workflow.yml)。核对模板的HTTP节点地址：Dify运行环境必须能访问独立服务的 `/retrieval`，模板中的服务名只是网络示例。
2. 在Dify中设置秘密环境变量 `SEMANTIC_SERVICE_TOKEN`；独立服务使用同值校验请求。配置独立服务的 `SEMANTIC_DIFY_API_URL` 与对应已发布工作流的 `SEMANTIC_DIFY_API_KEY`。
3. 按 [.env.example](.env.example) 列出的变量，通过进程或容器环境安全注入凭据和artifact位置。**独立服务不会自动读取 `.env`**，仅填写文件不代表配置生效。不要把真实Key写入命令、前端或版本库。
4. 本机入口为 `.venv/bin/python scripts/serve_semantic.py`（127.0.0.1:18886）。容器中的Dify通常不能把自己的localhost当作宿主服务；需自行配置可达且受限的网络，不能把本地运行等同公网部署。

若直接在Dify画布测试，Start必填的 `mode` 应填 `gate_off`；API入口会把 `gate=off` 转换为这一内部模式，不能把两种输入混用。

hybrid调用 `POST /api/gate/search`，正文为 `{"query":"查找示例缓存笔记","gate":"off"}`；其检索固定hybrid。BM25模式可通过 `POST /api/notes/search`，正文 `{"query":"cache","mode":"bm25"}` 查询。health配置存在不证明在线查询成功；须分别验证来源、正常命中、空结果与上游故障。

`gate=off`只关闭额外拒识规则，不移除hybrid已有的候选cosine门槛。两份配置 [demo-hybrid.json](configs/demo-hybrid.json) 与 [web-bm25.json](configs/web-bm25.json) 是**说明性配置**，当前代码不会自动加载，放入目录不会切换服务或网站。

## 实验结果

历史实验使用69篇NLP笔记、2749个片段。note-v2三模式共90次真实Dify链路请求，无系统或来源校验错误；hybrid验证组关键词、自然描述均为5/5，库外正确拒识为0/5。

独立BM25在同artifact旧30题离线对照中与历史BM25结果零差异，库内Hit@5为19/20、库外误报10/10。它验证移植一致性，不是新盲测，历史Dify API耗时也不能作为独立包性能。

Hit@5要求前五篇至少有一篇已标注的专题或强相关笔记。Gold不穷尽，未标注结果不等于无关；小样本成绩不能外推到所有查询。完整指标及限制见[结果摘要](docs/results.md)。这些是历史运行记录，不是实时服务状态；目前未验证在线可用性，运行向量检索需要有效凭据、可用API和正确的Dify网络配置。

## 待改进

- 库外误报仍较多，尚未达到可靠拒识的目标。
- BM25对词汇重叠敏感，同义表达支持较弱。
- balanced拒识在旧缓存诊断中将库内命中从20/20降到9/20，误删了11个有效命中，因此未采用，当前使用gate off。
- 扩大评测规模与主题覆盖，保留独立验证，分别测量缓存冷暖条件下的耗时。
- 从全新Dify环境完整复现、Top5网页接入与界面验证尚未完成。

## 许可

本仓库用于学习与项目展示，目前未添加开源许可证，也未额外授予代码的开源使用许可。第三方依赖仍适用各自的许可证；本仓库只保留依赖声明，不分发依赖安装目录或构建产物。若以后分发包含依赖的构建包，需要另行核对并保留相应许可声明。

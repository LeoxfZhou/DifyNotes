# DifyNotes · 笔记定位助手

用一个问题找到值得打开的学习笔记。项目用于熟悉Dify的工作流、检索、来源校验和评测流程，返回笔记入口与原文片段，不生成知识问答长文。

当前保留两条路线：Dify + hybrid作为代码展示候选，独立BM25作为网站集成候选。两条路线都还没有完成公开部署或界面验收；现有本地默认网页仍运行历史Top3经济检索，**没有自动切换到hybrid**。

## 面试官阅读入口

先看 [演示与职责图](docs/demo.md)：一分钟运行合成笔记查询，了解Dify编排与Python检索分别做什么。再看 [历史结果与限制](docs/results.md)，区分代码可复现、历史实验与当前在线状态。下方保留完整合成准备和环境说明；没有伪造界面截图，结构图也不代表网站已部署。

## 两条路线

| | Dify展示候选 | 独立网站候选 |
| --- | --- | --- |
| 实现 | Dify编排本地检索；BM25 + `text-embedding-3-small`，1536维 | `portable_bm25`，Python标准库 |
| 返回 | 最多5篇不同笔记，附来源片段 | 最多5篇不同笔记，附来源片段 |
| 拒识 | `gate=off`；不采用当前balanced/strict规则 | 无额外拒识层 |
| 外部依赖 | Dify；未缓存向量需要OpenAI API | 无Dify、模型API或向量依赖 |
| 当前证据 | 历史真实hybrid对照已完成，库外拒识未达标 | 同artifact旧30题离线对照零差异，待网站适配 |

独立BM25包已在同一69篇、2749块artifact上完成旧30题离线对照，与历史BM25结果零差异：库内Hit@5为19/20，库外误报10/10；无网络调用，不是新盲测，历史API耗时不能移植为包性能。

历史hybrid验证组关键词、自然描述均为5/5，但库外正确拒识为0/5；不能称为全面达标或已找到最佳算法。额外拒识的旧缓存诊断丢失11个有效命中，因此展示候选保留gate off。详细指标、有限Gold与缓存耗时限制见 [结果摘要](docs/results.md)。

官方API上次诊断为账户额度耗尽，**尚未验证在线恢复**。缓存查询成功不代表新查询可用。当前本地批准累计预算为5美元，它不是官方账户余额；不自动充值，也不删除共享账本绕过预算。

## 先运行不需要服务的合成样例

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

## 准备Dify合成演示

以下流程用于**干净的独立代码副本**。公开演示只能放新合成笔记；真实笔记、向量、评测原始响应、账本、runtime与凭据不自动进入公开包。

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

预检显示输入规模、未缓存用量与本地预算，不发送笔记到embedding API。首次预检可能下载Tokenizer词表到上述缓存目录；独立API服务也必须继承同一 `TIKTOKEN_CACHE_DIR`，以校验已验证的cl100k词表。使用已有可信词表的离线检查不等于验证过全新网络下载流程。只有确认演示资料与费用、配置服务端 `OPENAI_API_KEY` 且官方账户额度可用后，才显式建库：

```sh
.venv/bin/python scripts/embedding_prepare.py --artifact "$APP_LIBRARY_ARTIFACT" --storage "$SEMANTIC_STORAGE_DIR" --build
```

`--build` 会把合成标题、章节与正文发送到官方embedding接口；成功向量可复用，新查询仍可能调用API。共享预算账本需保留，模型、维度、文本或来源变化后应重新检查索引与来源映射。

### 连接自己的Dify环境

此代码候选不是一键部署包，不包含可直接复用的本机数据卷与迁移配置，也不承诺干净clone直接启动Compose成功。

1. 自行准备Dify，导入 [通用工作流模板](scripts/public_semantic_workflow.yml)。核对模板的HTTP节点地址：Dify运行环境必须能访问独立服务的 `/retrieval`，模板中的服务名只是网络示例。
2. 在Dify中设置秘密环境变量 `SEMANTIC_SERVICE_TOKEN`；独立服务使用同值校验请求。配置独立服务的 `SEMANTIC_DIFY_API_URL` 与对应已发布工作流的 `SEMANTIC_DIFY_API_KEY`。
3. 按 [.env.example](.env.example) 列出的变量，通过进程或容器环境安全注入凭据和artifact位置。**独立服务不会自动读取 `.env`**，仅填写文件不代表配置生效。不要把真实Key写入命令、前端或版本库。
4. 本机入口为 `.venv/bin/python scripts/serve_semantic.py`（127.0.0.1:18886）。容器中的Dify通常不能把自己的localhost当作宿主服务；需自行配置可达且受限的网络，不能把本地运行等同公网部署。

若直接在Dify画布测试，Start必填的 `mode` 应填 `gate_off`；API入口会把 `gate=off` 转换为这一内部模式，不能把两种输入混用。

展示候选调用 `POST /api/gate/search`，正文为 `{"query":"查找示例缓存笔记","gate":"off"}`；其检索固定hybrid。BM25模式可通过 `POST /api/notes/search`，正文 `{"query":"cache","mode":"bm25"}` 查询。health配置存在不证明在线查询成功；须分别验证来源、正常命中、空结果与上游故障。

`gate=off`只关闭额外拒识规则，不移除hybrid已有的候选cosine门槛。两份配置 [demo-hybrid.json](configs/demo-hybrid.json) 与 [web-bm25.json](configs/web-bm25.json) 是**可审核的说明性配置**，当前代码不会自动加载，放入目录不会切换服务或网站。

## 代码与验证入口

| 路径 | 作用 |
| --- | --- |
| `portable_bm25/` | 可复制的独立检索包、合成样例与使用合同 |
| `backend/semantic.py`、`backend/note_ranking.py` | 向量缓存、BM25及笔记聚合 |
| `backend/semantic_service.py` | Dify适配与来源校验API |
| `backend/relevance_gate.py` | 留作失败实验记录的可解释拒识规则 |
| `scripts/prepare_demo_notes.py`、`scripts/build_index.py` | 合成输入准备与独立artifact构建 |
| `scripts/public_semantic_workflow.yml` | 需要按目标环境配置的Dify模板 |
| `docs/results.md` | 不含真实原文与个人路径的结果汇总 |

代码能运行、历史实验完成、公开审查通过、网站部署完成和界面验收通过是不同状态。本项目目前交付的是两条候选路线与已有验证证据；真实笔记不自动公开，当前候选代码和结果摘要已完成文件级公开审查；这不代表网站部署或界面体验已通过验收。完整历史记录保留在本地项目交接和运行资料中，不把私人证据打包到README。

## 公开展示与许可

本仓库用于学习与项目展示，目前未添加开源许可证，也未额外授予代码的开源使用许可。第三方依赖仍适用各自的许可证；本仓库只保留依赖声明，不分发依赖安装目录或构建产物。若以后分发包含依赖的构建包，需要另行核对并保留相应许可声明。

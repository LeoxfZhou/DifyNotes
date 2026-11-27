# 独立笔记 BM25 包

Python 3.10+，仅标准库。复制整个 `portable_bm25/` 目录即可使用，无 Dify、OpenAI、密钥、模型、向量库或网络依赖；样例均为虚构内容。网站集成与路由变更未执行。

在其父目录运行：

```sh
python3 -m portable_bm25 cache
```

```python
from portable_bm25 import Index
notes = [{"note_id": "stable-001", "title": "缓存", "path": "notes/cache.md",
          "content": "# 缓存\ncache 保存重复计算结果。"}]
index = Index.build(notes)
index.save("local-index.json")
index = Index.load("local-index.json", current_notes=notes)
results = index.search("cache", top_k=5, current_notes=notes)
```

输入的 `content` 是完整原文字符串；SHA256 为其 UTF-8 字节摘要。由网站提供稳定、唯一的 `note_id` 和 `path`；不根据路径生成网站链接。输出是最多 5 篇不同笔记的数组，包含 `path`、note/section/chunk ID、标题、原文子串 snippet、非概率 score、透明 note_components 以及 supporting_chunks ID。

`Index.build` 按 Markdown 标题分节（跳过代码围栏标题）、默认每 900 字符分块。section ID 来自笔记 ID、标题及同名标题序号；chunk ID 还含节内位置和文本。因此笔记 ID 可跨路径改名保留，标题改名/同名标题插入会影响章节 ID，正文改动影响块 ID。网页应以自身笔记 ID 路由为权威，章节映射另行适配。

`Index.from_artifact(directory, notes)` 支持本项目原 artifact 的全部同源分块，保留其原 ID，用于历史对照。必须提供完整同源原文集合，校验 manifest 路径/hash 和每块原文。导入还检查 manifest 声明的分块总数、重复来源 ID/JSON key、每块 key 与 ID 一致性。它不重新推导原 artifact 的章节 ID、块 ID 或 offset；原文子串/hash 一致不等于阅读位置与章节映射完整性验证，网站须自行维护权威章节映射。manifest 与内容一起被恶意重写不在这些一致性检查的保证范围内。新 build 的分块不保证与项目 artifact 相同。不要把私有原文、生成索引或向量数据库当作公开样例。

`load` 必须提供当前权威集合；新增、删除、改名、标题或正文变化会抛 `StaleIndexError`，应显式重新 build 并替换应用持有的索引。已加载索引不监控磁盘：集合可能变化时，每次 search 传 `current_notes`，或在网站更新事务中重新校验/构建；不传时明确搜索当时加载的快照。保存文件内摘要用于损坏检测，不是防恶意改写的签名。来源权威集合由网站管理。

算法复用 note-ranking-v1 的 BM25（k1=1.2，b=.75）及笔记聚合：最佳片段 .8、标题 .15、有上限的不同章节支持 .05。标题单独匹配可召回真实代表片段，不冒充正文命中。来源代码 SHA 见 provenance.json；查询词按固定顺序累加以消除跨进程浮点误差，历史分数比较允许 1e-12 误差。

中文使用连续汉字 bigram，并去除通用搜索语；不是完整中文分词，不理解语义同义表达。没有拒识判断层，库外问题可能因词汇重叠误报；无匹配或空查询返回空数组。分数不能当作相关概率。包不读取仓库 configs，也不自动上线或选择检索路线。

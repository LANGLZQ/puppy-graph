# 调研（2026-12-22，网络 + GitHub，只学优点、自写实现、守许可证）

## 1. Graphify（Graphify-Labs/graphify，重点）
- 搜谁：GitHub 仓库与介绍页。代码库+文档转可查询知识图谱，本地确定性 AST（tree-sitter，约40语言），边分 EXTRACTED/INFERRED，每边可解释；产物 graph.html / GRAPH_REPORT.md / graph.json；query/path/explain，path 为最短关系路径；calls/imports/inherits 跨文件解析；非向量索引。
- 抽什么：确定性本地解析、图而非向量、path 查询、JSON 落盘后免重读查询、边带类型。
- 落地：Python ast 确定性解析；contains/imports/calls/inherits 四类边；导出 JSON 后 query/path/hotspots 可直接读 JSON；BFS 最短路径；本地运行不上传。
- 没做：tree-sitter 40 语言、文档/PDF/SQL/图片语义抽取、社区发现（Leiden）、graph.html 交互页、AI 助手 skill 集成、EXTRACTED/INFERRED 置信标签（本版边均为源码显式/名字解析，未做置信分级）。

## 2. CodeGraph（colbymchenry/codegraph）
- 搜谁：GitHub 及多篇评测。预建索引入本地 SQLite（符号/调用边/导入），callers/callees/impact/affected 影响分析，MCP 服务，tree-sitter 19+ 语言，框架路由节点，动态分发跟踪。
- 抽什么：先建图再查询、callers/callees 双向邻居、影响面（谁依赖我）思路、本地索引。
- 落地：neighbors 入/出双向（即 callers/callees 的一跳版）、热点入度=被依赖面、JSON 索引落盘复用。
- 没做：SQLite/FTS5 全文索引、MCP 服务、文件监听增量更新、框架路由识别、动态分发/回调解析、impact 多跳影响分析。

## 3. pydeps（thebjorn/pydeps）
- 搜谁：PyPI/GitHub。Python 模块依赖可视化，字节码找 import，输出 DOT 交 Graphviz 渲染 svg/png，--show-cycles 查循环、排除模式、cluster 聚类。
- 抽什么：模块级 imports 边、DOT 导出交给 Graphviz、排除噪音模块的思路。
- 落地：imports 边（含外部模块节点）、自写 DOT 序列化、忽略目录/大文件/二进制降噪。
- 没做：字节码分析（本版用 ast 源码解析）、Graphviz 渲染调用、循环依赖专门报告、cluster 聚类、max-bacon 深度控制。

## 4. SciTools Understand（商业）
- 搜谁：官网功能/依赖浏览器文档。120+ 图类型（调用图/被调用图/蝴蝶图/依赖图/UML），Depends On / Depended On By 双向浏览，依赖矩阵 DSM，导出 PNG/SVG/Graphviz，跨语言交叉引用、指标与架构规则。
- 抽什么：双向依赖浏览、中心节点双侧展开（蝴蝶图）、导出可编辑格式、统计指标。
- 落地：GUI 选中节点入/出邻居双列 + 画布中心环形布局（蝴蝶图的简化版）、统计（节点/边/语言/文件）、GraphML/DOT 可编辑导出。
- 没做：120 种图、依赖矩阵、UML、指标/架构规则/CI 校验、宏与函数指针级交叉引用（商业闭源，仅学公开功能概念，未用其代码）。

## 5. NetworkX（图算法与导出格式）
- 搜谁：官方文档最短路径与 GraphML/DOT 读写。无权最短路径用 BFS，GraphML 保属性供 Gephi/Cytoscape，node-link JSON，DOT 经 pydot/pygraphviz。
- 抽什么：BFS 无权最短路径选型、GraphML key/data 属性结构、JSON 节点-边结构。
- 落地：自写 BFS（有向/无向可选）、自写 GraphML（key 声明+XML 转义）与 DOT（引号转义）、JSON nodes/edges 结构；不引入 networkx 依赖（纯标准库要求）。
- 没做：加权 Dijkstra、中心性/PageRank、社区发现、布局算法库（GUI 仅环形布局）。

## 6. dify 等 Rust 代码图谱（搜索顺带）
- 搜谁：GitHub 介绍。NetworkX 兼容 graph.json、explain/path(BFS)、export dot/graphml/cypher/obsidian/html 多格式。
- 抽什么：多格式导出矩阵、explain 单节点说明。
- 落地：json/graphml/dot 三格式 + query --neighbors 单节点说明。
- 没做：Cypher/Obsidian/HTML 导出、Rust 高性能解析。

## 许可证与取舍
- 以上仅学习公开功能概念与格式规范，全部代码自写，未复制任何项目源码；Understand 为商业软件未使用其任何资产。
- 无广告、无 360 式捆绑/弹窗、无会员；纯标准库 + tkinter。

## v1.1 轮换调研（2026-12-23 助手四D组，网络+GitHub，只学优点自写）
- graphify：社区发现、god nodes 关键节点、--update 只重抽变更文件、query/path/explain、GraphML/JSON 导出、诚实审计标注 → 落地社区/关键节点/ask子图/增量update；没做 LLM 语义抽取/HTML/wiki/Neo4j。
- Roam（roam-code）：Louvain 社区+模块度Q、PageRank 关键符号、本地离线图查询 → 落地 Louvain 第一阶段贪心+Q+PageRank；没做 tree-sitter 多语言真AST/git churn。
- Memtrace：Louvain 社区、PageRank 中心符号、桥节点、依赖路径 → 学社区+中心排序；没做 betweenness 桥节点（列短板）。
- Aider repo-map：PageRank 排序选上下文、token 预算内渲染 → 学关键节点排序思路；没做 prompt 渲染。
- CodeGraph/Sourcegraph SCIP/CodeSee：持久符号图/精确导航/依赖地图 → 学持久 graph.json+增量；没做 LSP/SCIP 精确解析与托管协作。
- NetworkX/Gephi：GraphML 互通、模块度 → 复用已有自写 GraphML 导出子图。
许可证：仅学公开功能概念，全部自写，未复制源码；无广告无捆绑。

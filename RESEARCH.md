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

## 2026-12-23 晚轮调研（助手四，网络+GitHub，只学优点自写）
- Graphify（Graphify-Labs/graphify）：import cycles 检测、god nodes、explain/path、graph.html/GRAPH_REPORT.md、边 EXTRACTED/INFERRED/AMBIGUOUS 置信标签 → 抽循环依赖报告思路；没做 HTML 交互页/置信标签（列短板）。
- CodeGraph（colbymchenry/codegraph）：callers/callees/impact/affected 影响面、文件监听增量、SQLite 索引 → 抽 impact 传递展开；没做监听/SQLite/MCP。
- GitNexus：impact 按深度分组标注、聚类/置信评分预计算 → 抽 impact by_depth 分组；其 PolyForm 非商用许可，未用其代码。
- code-graph-mcp（sdsrss）：dead-code（Orphan/Exported-Unused 分类）、centrality=betweenness 架构咽喉、cycles 文件级循环、impact blast radius → 抽桥节点+死代码分类；没做语义/向量检索、HTTP 路由追踪。
- codebase-intelligence（bntvllnt）：hotspots/impact/dead-exports、PageRank+betweenness+coupling 指标、--json 机器可读 → 抽四命令统一 --json；没做 churn/复杂度/边界规则。
- pydeps（thebjorn/pydeps）：--show-cycles、Kosaraju SCC 找 import 环、--max-bacon 深度 → 抽 SCC 判环（自写 Tarjan 迭代版）；没做字节码分析。
- madge / dependency-cruiser / skott / Knip：--circular 列表、--orphans 无人导入文件、--leaves、CI 规则门禁、unused files/exports → 抽孤儿模块报告；没做规则引擎/CI 门禁。
- NetworkX：betweenness_centrality（Brandes）、strongly_connected_components、simple_cycles → 抽算法选型与有向归一化公式，自写实现不引入依赖；没做加权/采样近似。
- Sourcegraph：impact 分析工作流（传递追 callers/dependents、查 tests/config）、精确导航 → 抽受影响文件清单；没做跨仓/SCIP 精确解析。
- Vulture（jendrikseipp/vulture）：未用函数/类/导入、60%/90%/100% 置信分级、whitelist 处理误报 → 抽置信度粗分级（私有70/公开60/孤儿模块50）+入口/test 豁免；没做 unreachable code 检测。
- SciTools Understand（商业）：DSM 依赖矩阵、fan-in/fan-out、VFI/VFO 传递可见性、循环/层级违规 → 抽传递影响面概念；闭源仅学公开概念。
- Gephi/Cytoscape.js/Graphviz/Mermaid：GraphML/GEXF 互通、交互 HTML、DOT 渲染、Mermaid 文本图进 README → 已有 GraphML/DOT，本轮没做 Mermaid/HTML 导出（列短板）。
- Aider repo-map / Roam / Memtrace（上轮已查）：PageRank 关键符号、Louvain 社区、桥节点 → 本轮补齐上轮列的 betweenness 短板。
许可证：仅学公开功能概念与算法常识，全部自写，未复制任何项目源码；无广告无捆绑。

## 2026-12-23 夜轮调研（助手四，网络+GitHub，只学优点自写，升 v1.2.0）
- codeatlas-viz（PyPI/GitHub kutyfuty/codeatlas）：0-100 架构健康分（循环/死代码占比）、单文件 HTML 报告、Markdown 摘要进 PR/CI、Mermaid/SVG 一键导出 → 抽健康分透明分项+HTML/Markdown/Mermaid 三导出；没做 Svelte 交互 UI/SVG。
- ReadMenator（PyPI）：离线知识图谱、KNOWLEDGE_BASE.md（统计/god nodes/社区/Mermaid/UML）、HTML/SVG/GraphML/Obsidian/Cypher 导出矩阵 → 抽 Markdown 报告结构；没做 UML/Obsidian/Cypher、19 语言。
- CGraph（GitHub Nxtsoft/CGraph）：graph.html 自包含零外链、modules.mmd 模块依赖 Mermaid、blast radius、社区着色/中心度大小 → 抽零外链 HTML+Mermaid；没做 daemon/MCP/10ms 查询。
- Graphify（Graphify-Labs）：边 EXTRACTED/INFERRED/AMBIGUOUS 置信标签、graph.html 搜索/过滤、GRAPH_REPORT.md、import cycles → 抽 HTML 搜索+详情；置信标签本轮仍没做（列短板，需改边模型）。
- codegraph-tool / CodeGraph：graph.html+GRAPH_REPORT.md、导出矩阵含 mermaid/csv/cypher、增量 update → 抽 mermaid 进 export/ask；没做 SQLite/MCP/tree-sitter。
- repo2diagram：Mermaid 进 README、PR blast radius（--diff 高亮触及模块+依赖方）、HTML 搜索/缩放 → 抽 diff+test-impact 思路；没做 LLM 标签/GitHub Action。
- codeknow（PyPI）：debt 健康分 0-100+等级+分项权重（god node 集中/跨社区耦合/循环/内聚/死代码）+建议、drift snapshot/compare、test-impact、CI --threshold 门禁 → 抽分项扣分公式+快照 diff；没做 owners/security/churn。
- arcade-agent（PyPI）：架构恢复、smells、compare 版本、changelog_architecture、diff_impact、PR 漂移报告+基线 artifact → 抽 diff_graphs 增删/循环变化；没做恢复算法/LLM smells。
- dependency-cruiser：forbidden 规则（from/to 正则）、分层、循环/孤儿、违规退出码进 CI、Mermaid/DOT 生成 → 抽 check 门禁；没做其配置格式/TS 解析。
- import-linter（seddonym）：layers（上层可依赖下层）/forbidden/independence 三契约、include_external、CI 必过检查 → 抽三规则类型；没做 protected/acyclic_siblings、其配置格式。
- ArchUnit/NetArchTest（搜索顺带）：架构规则写成测试进 CI → 抽违规即退出码 1；没做 Java/.NET。
- Robert Martin 包指标（Wikipedia/多篇）：Ca/Ce、I=Ce/(Ca+Ce)、A=抽象占比、D=|A+I-1|、Zone of Pain、SDP → 抽 coupling（A 用被继承类占比代理并明示 proxy）；没做真抽象类判定。
- IntelliJ DSM / Lattix / DSM 文献：行=依赖方列=被依赖方、数字=依赖数、双向=红（环）、三角化/反馈边、propagation cost → 抽 dsm+mutual_pairs+feedback；没做三角化排序/传播成本。
- Mermaid 官方语法：flowchart LR/TD、id 与标签分离、引号标签、#quot;/#35;/#lt; 实体转义、保留字 end → 抽安全 id n0…+转义（先转 # 防二次转义）；没做 subgraph 分组。
- pytest-impacted/pytest-depper/pytest-tia/snob：git diff→AST 依赖图→传递受影响测试、conftest/依赖清单变更触发全量、宁多跑勿漏跑 → 抽 test-impact（手动给变更文件）；没做 git diff 自动取、覆盖率映射、fixture 图。
许可证：仅学公开功能概念与公式常识，全部自写，未复制任何项目源码/前端资产；无广告无捆绑无会员。

## 2026-12-27 调研（muse 真实联网搜索，只学优点自写；边置信标签）
- Graphify 置信标签博客（graphify.com）：每条边带置信标签——EXTRACTED（AST/源码直接读到，1.0）、INFERRED（静态推断如按名解析，0.55-0.95 离散档）、AMBIGUOUS（证据不能定，如动态分发/多候选，0.1-0.3 标记待人工审）；不确定的边留在图里并标记，而不是假装确定 → 落地三档标签+离散分数+reason，解析保守、名字只能唯一解析才算推断确定，多候选一律 AMBIGUOUS。
- Graphify 依赖发现文档（docs.graphify.com）：依赖边的发现/解析口径要可解释 → 落地每条边 confidence_reason 写明证据（同文件唯一/跨文件唯一/候选数/正则降档/外部占位未验证）。
- Graphify 课程（cyyeh.github.io）：置信标签的教学口径与审查用法 → 落地 confidence 命令按 AMBIGUOUS→INFERRED→EXTRACTED 排序（本实现 UNKNOWN 更靠前），让不确定的边先被审。
- instagit.com 置信评分：置信评分分档展示、汇总分布 → 落地 stats 三档分布 + confidence 汇总计数与占比、--level 只看一档、--json 机器可读。
- zhichai.net、goldmanmalka.com：同轮搜到的 Graphify/知识图谱置信相关介绍页，佐证「不确定就标记待审、不假装确定」的口径 → 与上同落地；没做 LLM 语义抽取的置信、人工改选回写、概率校准。
- 与本项目真实生成方式的对齐（自写规则）：contains/imports 源码直读 EXTRACTED 1.0（外部模块占位明示未验证；import 仅前缀匹配降 INFERRED）；Python 同文件唯一 INFERRED 0.90（无作用域/遮蔽分析不冒充 EXTRACTED）；非 Python 正则抽取整体降一档；旧 graph.json 无字段标 UNKNOWN 不臆测补标。
许可证：仅学公开功能概念，全部自写，未复制任何项目源码/文案；无广告无捆绑。

## 2026-12-28 调研（muse 真实联网搜索，只学优点自写；git 历史行为分析）
- CodeScene（Adam Tornhill《Your Code as a Crime Scene》）：hotspot=复杂度×变更频率、temporal coupling（时序耦合）→ 落地 hotspot 乘积相对分（churn 归一×当前行数归一，最高 100，公式透明）+共变文件对报告；核心认识：复杂度或 churn 单独都不预测维护痛、乘积才行。没做其复杂度真指标（本实现行数只是代理并明示）、组织/知识维度。
- code-maat（github adamtornhill/code-maat）：耦合 degree=sharedCommits/avg(revisionsA,revisionsB)×100 → 落地同一公式 + support（shared 次数）与 degree 双门槛（--min-shared/--min-degree），按 degree 降序；没做其全部分析类型（age/knowledge/message 等）。
- go-hotspot（pkg.go.dev github.com/larsartmann/go-hotspot）：复杂度×churn、近因衰减、mega-commit guard（≤30 文件）→ 落地 --max-files 默认 30 的 mega-commit 排除并计数；没做近因衰减（老 churn 与新 churn 同权，列短板）。
- codegraph.biz：hidden coupling=共变但静态图无路径、changeset 大小上限 → 落地 hidden 判定（复用现有静态图，文件路径匹配、imports/calls 文件级路径无连通标 hidden；图里没有的文件明示未判定，--git-log 模式整体未判定不假装）；时序耦合能发现静态分析看不见的隐藏依赖。
- gitfault（dev.to kenjirasmussen）：hotspots/coupling/knowledge 三信号 → 落地前两个信号；没做 knowledge（作者所有权/知识孤岛）信号，仅报作者数（按邮箱字符串，未做别名合并）。
- hostedmcp code-hotspot-analysis：同轮搜到的代码 hotspot 分析工具介绍，佐证 hotspot 乘积口径 → 与上同落地。
- artk0de TeaRAGs：>50 文件提交排除 → 佐证大提交（重组/格式化）须排除否则假耦合；本实现阈值取 go-hotspot 的 30 且可调（--max-files），排除数明示。
- 输入口径（自写）：实时只读 `git log --no-merges --numstat --find-renames --format=...`（另行数 merge），或 `--git-log` 读保存文本（格式 README 明示）；重命名 `old => new`/`dir/{old => new}` 归新名并计数，旧名历史不合并（未做 --follow）；二进制条目 churn 按 0 并计数；无法识别行计数明示不静默。
许可证：仅学公开功能概念与公式常识，全部自写，未复制任何项目源码/文案；无广告无捆绑。

## 2026-12-29 调研（muse 真实联网搜索转交，只学优点自写；知识/所有权分析）
- CodeScene Knowledge Distribution（codescene.io/docs 及 enterprise docs）：知识度量基于每人贡献代码量、看文件深历史算贡献、用 committer 身份（有偏倚须明示）→ 落地每文件作者分布（churn 增+删行占比与提交数占比双口径，明示非 blame 现存行级所有权、churn 是代理）、身份按 committer 邮箱字符串（别名未合并，cherry-pick/rebase 搬运者偏倚明示）。
- CodeScene 指标口径：Code familiarity=当前团队熟悉的代码占比，Knowledge islands=只有一人懂的代码占比 → 落地全仓 island 文件数/占比与按当前行数双口径（行数读不到明示未知）、主作者 active 文件/行数占比作 familiarity 代理。
- CodeScene 风险模式：Knowledge Island in Complex Hotspot（单人写且是热点+健康问题）最危险、Knowledge Island（单人但健康可接受）、Complex Code by Former Contributors（已离开者写的复杂代码）、Multiple Active Developers（至少两人共享知识）→ 落地对应 pattern/risks：island 且 hotspot score≥50（未知退 churn fallback）标 island-in-hotspot 优先清单；基准日=日志最新提交日、--active-days 内有提交为 active，主作者不活跃标 former-contributor；≥2 名 active 作者标 multiple-active-developers。没做其真复杂度/代码健康分（hotspot 行数只是复杂度代理并明示）。
- CodeScene 知识地图：每文件主作者着色、点文件看其他作者按提交比例 treemap → 落地文本/JSON 每文件主作者+全部作者双口径分布与作者汇总表；没做 treemap 可视化着色。
- CodeScene 支持 CODEOWNERS 纳入分析（最后匹配优先）→ 本轮没做，未解析 CODEOWNERS，所有权信号只有 git 历史一源（列短板）。
许可证：仅学公开功能概念，全部自写，未复制任何项目源码/文案；无广告无捆绑。

## 2026-12-30 调研（muse 真实联网搜索转交，只学语义自写；CODEOWNERS 解析）
- GitHub CODEOWNERS 官方语义（knowwhyy.com、shippedbyagents.com、moderngitacademy.com、agentarchitectureweekly.com、polyatic.com 转述 GitHub 官方 About code owners）：文件位置 .github/CODEOWNERS > CODEOWNERS > docs/CODEOWNERS，只用第一个；每行 pattern + owners（@user、@org/team、邮箱），无 owners 行表示显式无人负责；最后匹配行胜出、不合并 owners；pattern 类 gitignore 但不支持 ! 否定、[ ] 字符范围、\# 转义；* 匹配一切、*.js 任意层级、/docs/ 根目录下全部、docs/* 只直接子项、apps/ 任意层级同名目录、**/logs；含中间斜杠锚定根目录；行首 # 注释、owners 后 # 内联注释；大小写敏感；文件须 <3MB。
- 落地：graphcore/codeowners.py 自写解析+匹配（不支持写法警告计数且不参与匹配、坏行计数、≥3MB 警告），CLI codeowners 覆盖率（有主/显式无人/未匹配）+每 owner 文件数+dead/shadowed 规则，--git-log 与 knowledge 主作者交叉查 owner-mismatch（邮箱字符串比对、only-@user 不可靠单独计数、团队 owner 不判定）。没做：owner 真实存在/写权限校验（需 GitHub API）、团队成员展开、git ls-files 已跟踪清单口径（现为目录实际文件排除 .git）、含空格路径 pattern 转义。
许可证：仅学公开语义，全部自写，未复制任何项目源码/文案；无广告无捆绑。

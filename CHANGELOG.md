# Changelog

## 2026-12-30 05:07轮小优化（不升版，仍 v1.2.0）：CODEOWNERS 解析与覆盖
- 新增独立模块 graphcore/codeowners.py（纯标准库自写）：补此前短板「knowledge 未解析 CODEOWNERS」。按 GitHub 语义解析：位置优先级 .github/CODEOWNERS > CODEOWNERS > docs/CODEOWNERS 只用第一个（或 --codeowners 指定），文件 ≥3MB 明示警告（GitHub 不加载）；每行 pattern+owners（@user/@org/team/邮箱，认不出的 owner 记坏行跳过并计数），无 owners=显式无人负责，最后匹配行胜出不合并；pattern 类 gitignore（*、*.js 任意层级、/docs/ 根目录全部、docs/* 只直接子项、apps/ 任意层级、**/logs、?、含中间斜杠锚定根目录、大小写敏感），不支持 ! 否定/[ ] 字符范围/\# 转义——出现即警告计数且该规则不参与匹配，不静默误匹配；行首 # 注释、owners 后 # 内联注释。
- CLI 新增 `codeowners <目录> [--codeowners 文件] [--git-log 文件] [--limit 20] [--json]`：每文件 owners 与命中规则行号、覆盖率（有主/显式无人/未匹配计数与占比）、每 owner 负责文件数、dead rules（未命中任何文件）、被后续规则完全遮蔽的规则（命中但从未胜出，如末尾 * 遮蔽前面，基于本次文件清单明示）；--git-log 时文件清单取已分析提交触及文件并与 knowledge 交叉，主作者不在 owners 中列 owner-mismatch（邮箱只按字符串比对、only-@user 不可靠单独计数、团队 owner 不判定并计数）。无 CODEOWNERS/非法参数退出码非 0，只报告不改仓库。GUI 新增「CODEOWNERS」按钮（Xvfb 冒烟通过）。knowledge 注释同步指向 codeowners 命令。
- 竞品（muse 真实联网搜索转交，详见 RESEARCH.md）：GitHub CODEOWNERS 官方语义（knowwhyy.com、shippedbyagents.com、moderngitacademy.com、agentarchitectureweekly.com、polyatic.com 转述 About code owners）。
- 测试 104→126 全过（新增 tests/test_codeowners_20261230.py 22 个：位置优先级、最后匹配胜出、显式无人、*.js 任意层级、/docs/ 与 docs/* 区别、apps/ 任意层级、**、锚定、?、大小写、注释/内联注释、!/[ ]/\# 不支持警告、坏行、dead/shadowed、覆盖率三拆分、owner-mismatch 三口径、CLI json/文本/无文件报错/非法 limit、临时目录真跑）。

## 2026-12-29 06:07轮小优化（不升版，仍 v1.2.0）：知识/所有权分析
- 新增独立模块 graphcore/knowledge.py（纯标准库，复用 history 的 git log 解析/merge+mega 排除口径/hotspot 公式，不重复造解析器）：补此前短板「knowledge/所有权信号」。CLI 新增 `knowledge <目录> [--git-log 文件] [--island-threshold 0.8] [--active-days 180] [--max-files 30] [--limit 20] [--json]`：①每文件作者分布（churn 增+删行占比与提交数占比双口径，明示非 blame 现存行级所有权、churn 是代理）；②主作者+占比，占比≥阈值（默认 80%，总 churn 为 0 退提交占比并明示 basis）标 knowledge island；③全仓汇总 island 文件数/占比、按文件数与按当前行数（读不到明示未知、只统计行数已知文件）双口径，另主作者 active 文件/行数占比（familiarity 代理）；④活跃判定：基准日=已分析提交中最新 committer 时间，`--active-days` 内（含边界）有已分析提交为 active，主作者不活跃标 former-contributor 风险；⑤与 hotspots 交叉：island 且 hotspot score≥50（score 未知退 churn≥全仓最大 churn 一半，basis 明示）标 island-in-hotspot 优先清单；⑥作者汇总表（触及文件/主作者文件/island 数/提交/churn/最近提交/active）。风险模式对齐 CodeScene：island-in-hotspot/former-contributor/knowledge-island/multiple-active-developers。非法参数退出码非 0，只报告不改仓库，mega/merge 排除与 history 一致并计数明示。
- git log 格式扩展（向后兼容）：表头加 committer 时间、身份统一按 committer 邮箱字符串（实时模式 `%ce`+`%ct`，history 同步）；旧格式日志仍可解析，无时间时 active/former 明示未判定（null）不编造。诚实口径：committer 邮箱识别有偏倚（cherry-pick/rebase 搬运者）、别名未合并、churn 代理非现存行所有权、无近因衰减、重命名旧名历史不合并、未解析 CODEOWNERS（记短板）。
- 竞品（muse 真实联网搜索转交，详见 RESEARCH.md）：CodeScene Knowledge Distribution（codescene.io/docs 及 enterprise docs）——知识度量基于贡献代码量与文件深历史、committer 身份有偏倚、familiarity/islands 占比、四种风险模式、主作者知识地图、CODEOWNERS 纳入分析（最后匹配优先）。
- 测试 87→104 全过（新增 tests/test_knowledge_20261229.py 17 个：双口径分布/主作者、island 阈值边界与自定义、零 churn 退提交占比、全仓文件/行数双口径与行数未知、multiple-active、former 风险、active 边界含等号、无时间未判定、island×hotspot 优先清单与 churn fallback、merge/mega 排除计数、作者汇总、非法参数退出码、CLI git-log json/文本、临时 git 仓库真跑 island+former）。

## 2026-12-28 小优化（不升版，仍 v1.2.0）：git 历史行为分析
- 新增独立模块 graphcore/history.py（纯标准库）：补此前短板「只有静态图，无 churn/时序耦合」。两种输入：①代码目录是 git 仓库时只读跑 `git log --no-merges --numstat --find-renames --format=...`（另行 rev-list 数 merge；子目录只分析该子目录并剥路径前缀；git 不存在/非仓库/无提交诚实报错退出码非 0）；②`--git-log <文件>` 读保存的日志文本（格式：表头 commit/hash/作者邮箱/父提交 + numstat 行，README 明示生成命令）。
- CLI 新增 `history <目录> [--git-log 文件] [--max-files 30] [--min-shared 3] [--min-degree 0-100 默认30] [--limit 20] [--json]`：①hotspots 每文件 commits/增删 churn/作者数（按邮箱字符串）/当前行数（读不到明示未知不编造），score=churn 归一×行数归一再除以最大乘积（公式透明，相对分最高 100，行数未知 score 为 null）；②temporal coupling 文件对 shared+degree（code-maat 公式 shared/avg(revisions)×100）按 degree 降序，support+degree 双门槛；③hidden coupling：共变对在静态图（复用现有建图，文件路径匹配、imports/calls 文件级路径）无路径相连标 hidden，图里没有的文件逐对明示未判定，`--git-log` 模式或建图失败整体明示未判定不假装；④总提交/merge 排除/mega-commit 排除（触及文件 > --max-files）/重命名条目（`old => new` 与 `dir/{old => new}` 均归新名）/二进制条目/无法识别行全部计数明示，不静默。非法参数退出码非 0。只报告不改图不改仓库。
- 竞品（muse 真实联网搜索，详见 RESEARCH.md）：CodeScene、code-maat、go-hotspot、codegraph.biz、gitfault、hostedmcp code-hotspot-analysis、artk0de TeaRAGs；学到复杂度或 churn 单独不预测维护痛、乘积才行，时序耦合发现静态分析看不见的隐藏依赖，大提交须排除否则假耦合，support+degree 双门槛。没做：近因衰减、真复杂度指标、作者别名合并、重命名历史 --follow 合并、knowledge/所有权信号。
- 测试 63→87 全过（新增 tests/test_history_20261228.py 24 个：构造 git log 夹具的 hotspot 公式/乘积排序/行数未知不编造/路径逃逸不读/二进制/无法识别行、mega 边界与 merge 排除计数、两种重命名形式、degree 公式与双门槛、hidden 真/假（传递 imports 路径）/未判定、非法参数退出码、git 缺失诚实报错、临时 git 仓库真跑 hotspot/coupling/hidden 与重命名+merge 计数）。

## 2026-12-27 小优化（不升版，仍 v1.2.0）：边置信标签
- 每条边新增 `confidence`（EXTRACTED/INFERRED/AMBIGUOUS，旧图回读为 UNKNOWN）、`confidence_score`（离散档位非概率）、`confidence_reason`（证据口径），规则与真实生成方式对齐：contains/imports 源码直读=EXTRACTED 1.0（外部模块节点为按名占位、未验证存在/版本，reason 明示；import 仅最长前缀匹配=INFERRED 0.75）；Python calls/inherits 同文件唯一=INFERRED 0.90（无作用域/遮蔽/接收者类型分析，不冒充 EXTRACTED）、跨文件唯一=0.75/0.80、from-import 绑定且符号唯一定义在所指模块=0.95（calls/inherits 也按本文件导入绑定消歧）、属性调用/限定基类仅末段名解析降一档、多候选被迫选一=AMBIGUOUS 0.20-0.25 且 reason 含候选数待人工审；非 Python 正则抽取整体降一档（contains 0.80、同文件唯一 0.65、跨文件唯一 0.55、多候选 0.15-0.20、正则 import stem 多匹配 AMBIGUOUS）。
- 兼容：旧 graph.json 无置信字段回读不崩，标 UNKNOWN（score 为 null、reason 明示未臆测补标，重新 build 生成）；非法置信值同样降 UNKNOWN。JSON/GraphML（econfidence/econfidence_score/econfidence_reason，UNKNOWN 省略分数）/DOT（标签+AMBIGUOUS 红色虚线）/Mermaid（标签+虚线箭头）/HTML（数据+红色虚线+详情）/Markdown 报告（分布+AMBIGUOUS 待审清单）均带置信；子图/增量更新传播置信；stats 显示三档分布（有 UNKNOWN 时一并显示）。
- CLI 新增 `confidence <源> [--level 档] [--limit N] [--json]`：按 UNKNOWN→AMBIGUOUS→INFERRED→EXTRACTED 审查排序（同档分数低先），汇总三档计数与占比，只报告不改图；非法 level/limit 退出码非 0。query --neighbors/path/GUI 邻居与统计同步显示置信。
- 测试 47→63 全过（新增 tests/test_confidence_20261227.py 16 个：同文件/跨文件唯一、多候选 ambiguous、导入绑定消歧、正则降档、旧 JSON 兼容、stats 分布、导出带置信、CLI 排序/json/非法参数）。

## v1.2.0 (2026-12-23 夜轮助手四，大更新升版；含此前未发布的 health)
- 新增 graphcore/report.py：Mermaid 导出（安全 id+实体转义+截断明示，export/ask 均可）、自包含 HTML 报告（内联 CSS/JS/SVG 环形布局、搜索/点击邻居、零外链、注入转义）、Markdown 架构报告、透明公式健康分（循环/死代码/孤立/god 集中/双向模块对分项扣分）。
- 新增 graphcore/arch.py：模块耦合 coupling（Martin Ca/Ce/I，抽象度为被继承类占比代理并明示）、DSM 依赖矩阵（反馈边/双向对）、架构规则门禁 check（forbidden/layers/independence，--rules JSON/--forbid/--layers，违规退出码 1 进 CI）、图快照 diff（节点/边增删改+循环变化，--fail-on-new-cycles）、test-impact（变更文件→传递受影响测试，conftest/依赖清单触发全量，unmatched 明示）。
- CLI: report/coupling/dsm/check/diff/test-impact；export 新增 mermaid/html/markdown；GUI「架构报告」按钮。测试 35→47 全过。
- 新增独立模块 graphcore/health.py：循环依赖 cycles（Tarjan SCC+示例环路）、影响面 impact（传递 dependents/dependencies 按深度分组+受影响文件+风险启发式）、桥节点 bridges（Brandes betweenness）、疑似死代码 dead（未引用符号+孤儿模块，置信度分级，入口/test 豁免）；四命令均支持 --json。只看 calls/imports/inherits 静态边，误报/下限明示。测试 27→35 全过。

## v1.1.0 (2026-12-23 助手四D组)
- 新增独立模块 graphcore/analysis.py：社区发现（Louvain 第一阶段模块度贪心+模块度Q，诚实标注非多层聚合）、关键节点排序（PageRank+入/出度）、自然语言式查询 ask（关键词打分→BFS子图，非语义检索明说）、子图导出 JSON/GraphML/DOT、增量更新 update（文件指纹清单，只重解析新增/变更文件，未变节点保留）。
- CLI: communities/key-nodes/ask/update；GUI「社区/关键节点」「问图谱」按钮。测试 21→27 全过。

## v1.0.0 (2026-12-22)
- 新建小狗知识图谱：Python ast 建图（文件/模块/类/函数/方法；contains/imports/calls/inherits 边，跨文件按名解析）。
- JS/TS/Java/C/C++/Go/Rust 正则基础抽取（函数/类/import/继承）；忽略 .git/node_modules/__pycache__ 等、大文件与二进制。
- 查询：搜索、邻居入/出、BFS 最短路径、热点入/出度 Top、孤立节点、统计。
- 自写导出 JSON（可回读）/GraphML/DOT，转义正确。
- CLI build/query/path/hotspots/export/stats/isolated/demo + tkinter GUI（节点列表/邻居展开/统计/环形画布/深浅色）。
- 无广告/无捆绑/无会员；纯标准库 + tkinter。

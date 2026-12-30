# 小狗知识图谱 puppy-graph v1.2.0

把代码库转成可查询的知识图谱：谁调用谁、谁继承谁、谁导入谁、两个符号怎么连通、哪些节点最热。
无广告、无捆绑、无会员；纯 Python 标准库 + tkinter，本地解析，代码不上传。

## 功能
- **建图**：Python 用 `ast` 解析文件/模块/类/函数/方法节点，边含包含（contains）、导入（imports，含外部模块）、调用（calls，跨文件按名解析）、继承（inherits）。
- **多语言基础抽取**：JavaScript/TypeScript/Java/C/C++/Go/Rust 用正则抽函数/类/结构体/import/include/use 与 extends/implements/基类/impl 继承。
- **降噪**：忽略 `.git`、`node_modules`、`__pycache__`、虚拟环境、dist/build/target 等目录；跳过 >1MB 大文件与二进制文件；语法错误文件不崩溃。
- **查询**：节点搜索（名/限定名/路径子串）、邻居入/出双向、两节点最短路径（BFS，可选只沿边方向）、热点（入度/出度 Top）、孤立节点。
- **导出**：JSON（可回读继续查询）、GraphML（Gephi/yEd/NetworkX 可读，XML 转义）、DOT（Graphviz），均为自写序列化。
- **边置信标签**：每条边带 `confidence`/`confidence_score`/`confidence_reason`——EXTRACTED（源码直读，1.0）/INFERRED（唯一名解析推断，0.55-0.95 离散档）/AMBIGUOUS（多候选证据不能定，0.15-0.30，留在图里标记待人工审而不是假装确定）；旧 graph.json 无此字段回读标 UNKNOWN 不臆测。`confidence` 命令按 UNKNOWN→AMBIGUOUS→INFERRED→EXTRACTED 排序审查。
- **git 历史行为分析**：`history` 命令看静态图看不到的 churn 与共变——hotspot（churn×当前行数乘积相对分，最高 100，公式透明）、temporal coupling（共变文件对，degree=shared/avg(revisions)×100，support+degree 双门槛）、hidden coupling（共变但静态图 imports/calls 无路径相连的隐藏依赖）。merge 与 mega-commit（触及文件数超过 `--max-files`，默认 30）排除并计数明示；重命名归到新名并计数；只报告，不改图、不改仓库。
- **知识/所有权分析**：`knowledge` 命令看「这文件只有谁懂」——每文件作者分布（churn 占比+提交占比双口径，非 blame 行级所有权）、主作者占比≥`--island-threshold`（默认 0.8）标 knowledge island、全仓 island 按文件数/按当前行数双口径汇总、主作者在 `--active-days`（默认 180，基准日=日志最新提交日）内无提交标 former-contributor 风险、island 且 hotspot 分高标 island-in-hotspot 优先清单、作者汇总表。身份按 committer 邮箱字符串（别名未合并，有偏倚明示）；只报告，不改仓库。
- **CODEOWNERS 覆盖**：`codeowners` 命令按 GitHub 语义解析 CODEOWNERS（位置 .github/ > 根 > docs/ 只用第一个，最后匹配胜出、无 owners=显式无人、!/[ ] 不支持并警告计数），报每文件 owners 与规则行号、覆盖率（有主/显式无人/未匹配）、每 owner 文件数、dead 与被完全遮蔽规则；`--git-log` 时与 knowledge 主作者交叉查 owner-mismatch（邮箱字符串比对，团队 owner 不判定）。只报告，不改仓库。
- **统计**：节点/边/文件数、节点与边类型分布、边置信三档分布、语言分布、孤立数。
- **GUI**：项目/搜索/节点列表/详情邻居/画布/统计分组，深浅色一致；选中节点为中心、邻居环形布局，双击展开邻居。

## 用法
```bash
python puppy_graph.py                      # GUI
python puppy_graph.py demo                 # 临时样例真跑建图/查询/路径/热点/三格式导出
python puppy_graph.py build <代码目录> -o graph.json
python puppy_graph.py stats <代码目录|graph.json>
python puppy_graph.py confidence <源> [--level AMBIGUOUS] [--limit 20] [--json]  # 边置信审查，不确定先审
python puppy_graph.py query <代码目录|graph.json> helper --neighbors
python puppy_graph.py path <代码目录|graph.json> main helper [--directed]
python puppy_graph.py hotspots <代码目录|graph.json> -n 10
python puppy_graph.py isolated <代码目录|graph.json>
python puppy_graph.py export <代码目录|graph.json> --format graphml -o graph.graphml
python puppy_graph.py export <代码目录> --format dot -o graph.dot
python puppy_graph.py cycles <代码目录|graph.json> [--json]      # 循环依赖（SCC+示例环）
python puppy_graph.py impact <源> helper [--depth 3] [--dependencies] [--json]  # 影响面
python puppy_graph.py bridges <源> -n 10 [--json]                # 桥节点 betweenness
python puppy_graph.py dead <源> [--json]                         # 疑似死代码/孤儿模块
python puppy_graph.py report <源> [--format markdown|html] -o REPORT.md  # 架构报告+健康分
python puppy_graph.py export <源> --format mermaid -o graph.mmd  # 也可 html/markdown
python puppy_graph.py coupling <源> [--json]                     # 模块耦合 Ca/Ce/不稳定度
python puppy_graph.py dsm <源> [--json]                          # 依赖结构矩阵
python puppy_graph.py check <源> --forbid 'core/->ui/' --layers 'ui/,core/'  # 规则门禁(违规退出码1)
python puppy_graph.py check <源> --rules rules.json              # forbidden/layers/independence
python puppy_graph.py diff <旧graph.json|目录> <新源> [--fail-on-new-cycles]  # 架构漂移
python puppy_graph.py test-impact <源> core/util.py [--json]     # 变更文件→受影响测试
python puppy_graph.py history <代码目录> [--max-files 30] [--min-shared 3] [--min-degree 30] [--limit 20] [--json]  # git 历史 hotspot/耦合/隐藏耦合
python puppy_graph.py history <代码目录> --git-log history.log [--json]  # 离线读保存的 git log 文本
python puppy_graph.py knowledge <代码目录> [--island-threshold 0.8] [--active-days 180] [--limit 20] [--json]  # 作者分布/island/former 风险
python puppy_graph.py knowledge <代码目录> --git-log history.log [--json]  # 离线读保存的 git log 文本
python puppy_graph.py codeowners <仓库目录> [--limit 20] [--json]  # CODEOWNERS 覆盖率/dead/遮蔽规则
python puppy_graph.py codeowners <仓库目录> --git-log history.log [--json]  # +knowledge 主作者交叉 owner-mismatch
python puppy_graph.py codeowners <仓库目录> --codeowners path/to/CODEOWNERS  # 指定文件不自动发现
```

### history 输入与口径
- 实时模式：目录须是 git 仓库工作树（子目录则只分析该子目录），内部只读跑 `git log --no-merges --numstat --find-renames --format=...` 并另行数 merge；git 不存在/非仓库/无提交会诚实报错（退出码非 0）。hidden 用现有静态图（文件节点路径匹配、imports/calls 文件级路径）判定。
- `--git-log <文件>`：读保存的日志文本（便于测试与离线），格式为每提交一行表头 `commit<TAB>hash<TAB>committer邮箱<TAB>父提交hash（空格分隔）<TAB>committer时间unix秒`，其后 numstat 行 `增行<TAB>删行<TAB>路径`（二进制为 `-<TAB>-`）。生成命令（不要加 `--no-merges`，否则 merge 不在文本里、merge 数只能报 0）：
  ```bash
  git -c core.quotepath=false log --numstat --find-renames --format='commit%x09%H%x09%ce%x09%P%x09%ct' > history.log
  ```
  旧格式（`%ae`、无时间字段）仍可解析；`knowledge` 在无时间时 active/former 明示未判定（null）不编造。
  此模式不建静态图，hidden 明示「未判定」不假装；目录可读时仍读当前行数，文件读不到（已删/离线无对应文件）行数明示未知、score 为 null 不编造。
- hotspot score = `100 × (churn/max_churn) × (lines/max_lines) / max_j[(churn_j/max_churn) × (lines_j/max_lines)]`，churn=增行+删行，lines=当前行数（复杂度代理），最大值只在行数已知文件里取，最高分 100。耦合 degree 用 code-maat 公式 `shared/avg(revisionsA,revisionsB)×100`，须同时满足 `--min-shared`（support）与 `--min-degree`。总提交/merge 排除/mega 排除/重命名/二进制/无法识别行数均明示。
### knowledge 输入与口径
- 输入同 history：git 仓库实时只读跑 git log（子目录只分析该子目录），或 `--git-log` 读保存文本；merge/mega-commit 排除口径与计数同 history。
- 每文件作者分布双口径：churn 占比=该作者（增+删行）/文件总 churn，提交占比=该作者提交数/文件总提交；**这是贡献代理、非 blame 现存行级所有权**（删掉的代码也计 churn）。主作者=churn 最高者（并列看提交数、再按邮箱字典序）；主作者 churn 占比 ≥ `--island-threshold`（0-1 小数，默认 0.8）标 knowledge island，总 churn 为 0（二进制/纯重命名）退用提交占比并明示 `island_basis`。
- 全仓汇总：island 文件数/占比 + 按当前行数 island 行/行数已知总行（行数读不到的文件明示未知、不计入行数口径）；主作者 active 文件/行数占比作 familiarity 代理。
- active：基准日=已分析提交中最新 committer 时间，作者最近一次已分析提交在 `--active-days`（默认 180，含边界）内为 active；主作者不活跃标 former-contributor 风险。merge/mega 不计入活跃证据；日志无时间则未判定。
- island-in-hotspot 优先清单：island 且 hotspot score ≥50（history 乘积相对分）；score 未知（行数读不到）退用 churn ≥ 全仓最大 churn 的一半，`hotspot_basis` 明示。风险模式：knowledge-island-in-hotspot / former-contributor / knowledge-island / multiple-active-developers（≥2 名 active 作者共享）/ shared-knowledge。
- 作者汇总：触及文件数、主作者文件数、island 数、提交数、churn、最近提交、active。
### codeowners 输入与口径
- 自动发现顺序 .github/CODEOWNERS > CODEOWNERS > docs/CODEOWNERS，只用第一个；`--codeowners` 可指定文件；三处皆无诚实报错退出码非 0；文件 ≥3MB 明示警告（GitHub 不加载）。
- 语义同 GitHub：最后匹配行胜出不合并 owners，无 owners 行=显式无人负责；`*` 匹配一切、`*.js` 任意层级、`/docs/` 根目录下全部、`docs/*` 只直接子项、`apps/` 任意层级同名目录、`**/logs` 任意层级 logs 目录、含中间斜杠锚定根目录、大小写敏感、行首 # 注释与 owners 后 # 内联注释。不支持 `!` 否定、`[ ]` 字符范围、`\#` 转义：出现即警告计数且该规则不参与匹配；owner 认不出（须 @user/@org/team/邮箱）记坏行跳过并计数。
- 文件清单：默认目录下实际文件（排除 .git，含未跟踪/被 gitignore 文件，不是 git ls-files 已跟踪清单）；`--git-log` 时取已分析提交触及文件（merge/mega 排除同 history）并与 knowledge 交叉：主作者邮箱与 owners 只按字符串比对（邮箱 casefold），只有 @user 时无法可靠对应、mismatch 单独计数明示不可靠，含团队 owner @org/team 的文件不判定 mismatch 并计数。dead（未命中任何文件）/被完全遮蔽（命中但从未胜出）只基于本次文件清单，删规则前人工确认。
打包：`python build.py`（PyInstaller，三平台 CI 见 `.github/workflows/build.yml`）。

## 诚实短板
- 动态调用解析不全：`getattr`、回调、装饰器包装、依赖注入、反射、猴子补丁等运行时关系静态分析看不到；同名符号跨文件按“导入绑定→同文件优先→否则字典序第一个”消歧仍可能连错，多候选边已标 AMBIGUOUS 待人工审，但目标仍是被迫选的一个（未做多目标边/人工改选回写）。
- 非 Python 语言是正则抽取而非真 AST：宏、模板、嵌套函数、重载、匿名类等会漏抽或误抽；调用边只连已定义的名字。
- 增量更新只重解析变更文件，但未变→变更的跨文件边可能需全量 build 重连；无文件监听。社区为 Louvain 第一阶段（非多层聚合）；无加权路径；ask 是关键词打分非语义检索。
- cycles/impact/bridges/dead 只看静态 calls/imports/inherits 边：impact 是影响下限、dead 是候选清单（GUI 回调/框架注册/对外 API 会误报，删前人工确认）；bridges 大图 O(V·E) 较慢。
- GUI 画布与 HTML 报告均为环形布局（HTML 按总度截断 120 节点），不是力导向大图渲染；大图谱请导出 GraphML/DOT 用 Gephi/Graphviz 看。
- 健康分/耦合 zone 为启发式（抽象度是被继承类占比代理）；check 正则匹配 path/qualname/id 写错会误判；test-impact 需手动给变更文件（不读 git diff/覆盖率），是静态最小集；diff 按节点 id 比对，重命名表现为删+增。
- 不解析文档/PDF/SQL/配置语义，不做向量检索与 AI 问答；置信分数是与证据类型对齐的离散档位、不是校准过的概率，EXTRACTED 的外部模块边只证明 import 语句这样写（占位节点未验证存在/版本），INFERRED 未做作用域/类型/遮蔽分析仍可能连错。
- history 的 churn 不分重构/功能/格式化（mega-commit 靠 `--max-files` 排除，阈值内的大改仍抬高分数）；当前行数只是复杂度代理、非圈复杂度真值，无近因衰减（老 churn 与新 churn 同权）；作者数按 committer 邮箱字符串计，同一人多个邮箱重复计、未做别名合并；重命名只把当次条目归到新名，旧名下历史不合并（未做 `--follow`）；hidden 只看静态图 imports/calls 文件级路径，图里没有的文件（非支持语言/已删/被忽略）明示未判定，动态依赖仍看不到、可能把真依赖误标 hidden。
- knowledge 的所有权是 churn/提交占比代理、非 blame 现存行级所有权：删掉的代码计入 churn、早年大改长期抬高占比，且无近因衰减；身份按 committer 邮箱字符串，cherry-pick/rebase 后 committer 可能是搬运者而非原作者（有偏倚），同一人多邮箱重复计、未做别名合并；active 只看已分析提交（merge/mega 不算活跃证据），日志无时间时未判定；island-in-hotspot 的 hotspot 分行数只是复杂度代理、score 未知时 churn fallback 更粗；knowledge 本身不解析 CODEOWNERS（交叉见 codeowners --git-log），无团队成员展开。
- codeowners 不校验 owner 是否真实存在/有写权限（需 GitHub API），不展开团队成员；文件清单含未跟踪/被忽略文件（非 git ls-files 口径），dead/遮蔽判定只基于本次清单；含空格的路径 pattern 无转义支持；owner-mismatch 中 only-@user 仅字符串比对不可靠（已单独计数明示）。

## v1.1 新增
- 社区发现/关键节点：`python puppy_graph.py communities <目录|graph.json>`、`key-nodes <源> -n 10`（PageRank）。
- 自然语言式查询：`python puppy_graph.py ask <源> "谁调用 helper" --hops 1 --format graphml -o sub.graphml`（关键词→子图）。
- 增量更新：先 `update <目录> --graph graph.json --manifest mf.json -o graph.json` 生成清单，之后只重解析变更文件。
- GUI 新增「社区/关键节点」「问图谱」按钮。

## v1.2 新增
- 报告三导出：Mermaid（贴 README）/自包含 HTML（零外链、搜索+点击邻居）/Markdown 架构报告，含透明公式健康分。
- 架构分析：coupling（Martin Ca/Ce/I）/dsm 矩阵/check 规则门禁（CI 退出码）/diff 快照漂移/test-impact 受影响测试。
- GUI 新增「架构报告」按钮。

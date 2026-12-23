# 小狗知识图谱 puppy-graph v1.1.0

把代码库转成可查询的知识图谱：谁调用谁、谁继承谁、谁导入谁、两个符号怎么连通、哪些节点最热。
无广告、无捆绑、无会员；纯 Python 标准库 + tkinter，本地解析，代码不上传。

## 功能
- **建图**：Python 用 `ast` 解析文件/模块/类/函数/方法节点，边含包含（contains）、导入（imports，含外部模块）、调用（calls，跨文件按名解析）、继承（inherits）。
- **多语言基础抽取**：JavaScript/TypeScript/Java/C/C++/Go/Rust 用正则抽函数/类/结构体/import/include/use 与 extends/implements/基类/impl 继承。
- **降噪**：忽略 `.git`、`node_modules`、`__pycache__`、虚拟环境、dist/build/target 等目录；跳过 >1MB 大文件与二进制文件；语法错误文件不崩溃。
- **查询**：节点搜索（名/限定名/路径子串）、邻居入/出双向、两节点最短路径（BFS，可选只沿边方向）、热点（入度/出度 Top）、孤立节点。
- **导出**：JSON（可回读继续查询）、GraphML（Gephi/yEd/NetworkX 可读，XML 转义）、DOT（Graphviz），均为自写序列化。
- **统计**：节点/边/文件数、节点与边类型分布、语言分布、孤立数。
- **GUI**：项目/搜索/节点列表/详情邻居/画布/统计分组，深浅色一致；选中节点为中心、邻居环形布局，双击展开邻居。

## 用法
```bash
python puppy_graph.py                      # GUI
python puppy_graph.py demo                 # 临时样例真跑建图/查询/路径/热点/三格式导出
python puppy_graph.py build <代码目录> -o graph.json
python puppy_graph.py stats <代码目录|graph.json>
python puppy_graph.py query <代码目录|graph.json> helper --neighbors
python puppy_graph.py path <代码目录|graph.json> main helper [--directed]
python puppy_graph.py hotspots <代码目录|graph.json> -n 10
python puppy_graph.py isolated <代码目录|graph.json>
python puppy_graph.py export <代码目录|graph.json> --format graphml -o graph.graphml
python puppy_graph.py export <代码目录> --format dot -o graph.dot
```
打包：`python build.py`（PyInstaller，三平台 CI 见 `.github/workflows/build.yml`）。

## 诚实短板
- 动态调用解析不全：`getattr`、回调、装饰器包装、依赖注入、反射、猴子补丁等运行时关系静态分析看不到；同名符号跨文件按“同文件优先、否则字典序第一个”消歧，可能连错。
- 非 Python 语言是正则抽取而非真 AST：宏、模板、嵌套函数、重载、匿名类等会漏抽或误抽；调用边只连已定义的名字。
- 增量更新只重解析变更文件，但未变→变更的跨文件边可能需全量 build 重连；无文件监听。社区为 Louvain 第一阶段（非多层聚合），无 betweenness 桥节点/循环依赖报告/加权路径；ask 是关键词打分非语义检索。
- GUI 画布是简易环形布局（中心+一跳邻居，最多 24 个），不是力导向大图渲染；大图谱请导出 GraphML/DOT 用 Gephi/Graphviz 看。
- 不解析文档/PDF/SQL/配置语义，不做向量检索与 AI 问答；边无置信度分级。

## v1.1 新增
- 社区发现/关键节点：`python puppy_graph.py communities <目录|graph.json>`、`key-nodes <源> -n 10`（PageRank）。
- 自然语言式查询：`python puppy_graph.py ask <源> "谁调用 helper" --hops 1 --format graphml -o sub.graphml`（关键词→子图）。
- 增量更新：先 `update <目录> --graph graph.json --manifest mf.json -o graph.json` 生成清单，之后只重解析变更文件。
- GUI 新增「社区/关键节点」「问图谱」按钮。

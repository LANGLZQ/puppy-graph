# Changelog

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

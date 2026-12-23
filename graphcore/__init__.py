"""小狗知识图谱 puppy-graph."""
from .core import VERSION, Graph, Node, Edge, build_graph, load_graph
__version__ = VERSION
__all__ = ["VERSION", "__version__", "Graph", "Node", "Edge", "build_graph", "load_graph"]

from sand_mcp.graph import mst, shortest_path
from sand_mcp.models import Problem, Node, Demand, LinearTariff

p = Problem(
    nodes=[Node(id="A", x=0, y=0), Node(id="B", x=10, y=0), Node(id="C", x=10, y=8)],
    demands=[Demand(src="A", dst="C", volume=1)],
    tariff=LinearTariff(cost_per_unit=0.01),
)
t = mst(p)                 # [('A', 'B'), ('B', 'C')]
s = shortest_path(p, t)        # {'A->C': ['A', 'B', 'C']}

print(t)

print(s)

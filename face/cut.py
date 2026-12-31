# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# with an additional permission under section 7 for NVIDIA's libraries: see NOTICE
"""YuNet (MIT) made ready for the DLA: without its last reshapes, all outputs of one size joined to 16 channels, the DLA's own format."""
import sys
import onnx
from onnx import TensorProto as T, helper
H, W, PARTS, SIZES = 288, 480, ("cls", "obj", "bbox", "kps"), (8, 16, 32)

g = onnx.load(sys.argv[1]).graph
made = {o: n for n in g.node for o in n.output}
def conv(name):
    while made[name].op_type != "Conv": name = made[name].input[0]
    return name
ends = {(p, k): conv(f"{p}_{k}") for p in PARTS for k in SIZES}
keep, todo = set(), list(ends.values())
while todo:
    o = todo.pop()
    if o in made and o not in keep: keep.add(o); todo += made[o].input
nodes = [n for n in g.node if n.output[0] in keep] + [helper.make_node("Concat", [ends[p, k] for p in PARTS], [f"out_{k}"], axis=1) for k in SIZES]
used = {i for n in nodes for i in n.input}
m = helper.make_model(helper.make_graph(nodes, "yunet", [helper.make_tensor_value_info("input", T.FLOAT, [1, 3, H, W])],
    [helper.make_tensor_value_info(f"out_{k}", T.FLOAT, [1, 16, H // k, W // k]) for k in SIZES], [i for i in g.initializer if i.name in used]), opset_imports=[helper.make_opsetid("", 11)])
m.ir_version = 6
onnx.checker.check_model(m); onnx.save(m, sys.argv[2])

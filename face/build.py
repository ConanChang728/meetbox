# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# with an additional permission under section 7 for NVIDIA's libraries: see NOTICE
"""Translate the model for the DLA of this box. "Standalone": nothing may run on the graphics chip, else this fails."""
import sys
import tensorrt as trt

class Log(trt.ILogger):
    def __init__(self): trt.ILogger.__init__(self)
    def log(self, level, text):
        if level <= trt.ILogger.ERROR: print(text, flush=True)

log = Log(); b = trt.Builder(log); n = b.create_network(); c = b.create_builder_config()
if not trt.OnnxParser(n, log).parse(open(sys.argv[1], "rb").read()): sys.exit("the model cannot be read")
c.default_device_type = trt.DeviceType.DLA; c.DLA_core = 0; c.engine_capability = trt.EngineCapability.DLA_STANDALONE; c.set_flag(trt.BuilderFlag.FP16)
form = lambda x: 1 << int(getattr(trt.tensorrt.TensorFormat, x))
x = n.get_input(0); x.dtype = trt.float16; x.allowed_formats = form("CHW4")
for i in range(n.num_outputs): x = n.get_output(i); x.dtype = trt.float16; x.allowed_formats = form("CHW16")
e = b.build_serialized_network(n, c)
if e is None: sys.exit("the model does not fit on the DLA")
with open(sys.argv[2], "wb") as f: f.write(bytes(e))
print("Face model is ready for the DLA", flush=True)

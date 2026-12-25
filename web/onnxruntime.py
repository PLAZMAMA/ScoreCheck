"""The part of onnxruntime that homr uses, on top of onnxruntime-web (see worker.js)."""

from pathlib import Path

import js
import numpy as np
from pyodide.ffi import run_sync, to_js


class OrtValue:
    def __init__(self, tensor):
        self.tensor = tensor

    @classmethod
    def ortvalue_from_numpy(cls, array, *_device):
        data = to_js(array.tobytes())
        return cls(js.tensor(array.dtype.name, data, to_js(array.shape)))

    def numpy(self):
        data = js.tensorBytes(self.tensor).to_bytes()
        return np.frombuffer(data, self.tensor.type).reshape(self.tensor.dims.to_py())


class IoBinding:
    def __init__(self):
        self.inputs = {}
        self.outputs = {}

    def bind_cpu_input(self, name, array):
        self.inputs[name] = OrtValue.ortvalue_from_numpy(array)

    def bind_ortvalue_input(self, name, value):
        self.inputs[name] = value

    def bind_output(self, name, *_device):
        self.outputs[name] = None

    def get_outputs(self):
        return list(self.outputs.values())


class InferenceSession:
    def __init__(self, path, providers=None):
        self.session = run_sync(js.loadModel(Path(path).name))

    def io_binding(self):
        return IoBinding()

    def run_with_iobinding(self, iobinding):
        feeds = {name: value.tensor for name, value in iobinding.inputs.items()}
        feeds = to_js(feeds, dict_converter=js.Object.fromEntries)
        results = run_sync(self.session.run(feeds))
        for name in iobinding.outputs:
            iobinding.outputs[name] = OrtValue(getattr(results, name))

    def run(self, _names, inputs):
        binding = self.io_binding()
        for name, array in inputs.items():
            binding.bind_cpu_input(name, array)
        for name in self.session.outputNames:
            binding.bind_output(name)
        self.run_with_iobinding(binding)
        return [value.numpy() for value in binding.get_outputs()]


def get_available_providers():
    return []  # homr's own GPU paths need CUDA or CoreML; worker.js picks WebGPU itself

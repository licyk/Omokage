"""Read WD graph initializers from private pages of the ONNX file.
Wire field iterator adapted from Mizuoto's runtime/convert/onnx.py.
"""

import mmap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
from onnx import NodeProto, TensorProto, helper
from onnx.numpy_helper import to_array


def _varint(buf: memoryview, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def _fields(buf: memoryview, start: int = 0, end: int | None = None) -> Iterator[tuple[int, int, Any]]:
    """(field number, start offset, value): an int for varints and fixed widths, a (start, end) span for bytes."""
    pos, end = start, len(buf) if end is None else end
    while pos < end:
        start = pos
        key, pos = _varint(buf, pos)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, pos = _varint(buf, pos)
        elif wire == 1:
            value, pos = int.from_bytes(buf[pos : pos + 8], "little"), pos + 8
        elif wire == 2:
            length, pos = _varint(buf, pos)
            value, pos = (pos, pos + length), pos + length
        elif wire == 5:
            value, pos = int.from_bytes(buf[pos : pos + 4], "little"), pos + 4
        else:
            raise ValueError(f"Unsupported protobuf wire type {wire}")
        yield number, start, value


def weights_and_nodes(path: Path) -> tuple[dict[str, np.ndarray], list[NodeProto]]:
    with path.open("rb") as file:
        buf = memoryview(mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_COPY))
    graph = next(value for field, _, value in _fields(buf) if field == 7)
    weights, nodes = {}, []
    for field, _, span in _fields(buf, *graph):
        if field not in (1, 5):
            continue
        start, end = span
        if field == 1:
            nodes.append(NodeProto.FromString(bytes(buf[start:end])))
            continue
        raw = None
        tensor = TensorProto()
        for number, cursor, value in _fields(buf, start, end):
            if number == 9:
                a, b = value
                tensor = TensorProto.FromString(bytes(buf[start:cursor]) + bytes(buf[b:end]))
                raw = buf[a:b]
                break
        if raw is None:
            tensor = TensorProto.FromString(bytes(buf[start:end]))
            weights[tensor.name] = to_array(tensor, base_dir=str(path.parent)).copy()
        else:
            dtype = helper.tensor_dtype_to_np_dtype(tensor.data_type)
            weights[tensor.name] = np.frombuffer(raw, dtype=dtype).reshape(tuple(tensor.dims))
    return weights, nodes

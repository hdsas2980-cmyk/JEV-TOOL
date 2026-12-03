"""Flat typed arrays; wire decoding is explicit and never applied to scalar fields."""
from __future__ import annotations

import json
import re

from .sql_support import GatewayError, parameter_values

ARRAY_TYPES = {"array_string": "string", "array_integer": "integer", "array_number": "number", "array_date": "date"}


def validate_array(name, kind, value):
    def invalid(reason):
        return GatewayError(f"数组参数 {name}：{reason}", 422, "invalid_parameters")
    if kind not in ARRAY_TYPES or type(value) is not list or not 1 <= len(value) <= 100:
        raise invalid("须为1～100项的JSON数组；不接受缺省、null或空数组。")
    base = ARRAY_TYPES[kind]
    converted = []
    for index, item in enumerate(value, 1):
        try:
            if type(item) not in (str, int, float):
                raise ValueError()
            if base == "integer":
                if type(item) is int and abs(item) > 2**53 - 1:
                    raise ValueError()
                if not re.fullmatch(r"-?[0-9]{1,19}", str(item)):
                    raise ValueError()
            if base == "number" and not re.fullmatch(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", str(item)):
                raise ValueError()
            scalar = parameter_values([{"name": name, "type": base}], {name: item}, (name,))[name]
            if base == "number" and len(scalar.as_tuple().digits) > 38:
                raise ValueError()
            if base == "string":
                scalar.encode("utf-8")
            converted.append(scalar)
        except (GatewayError, ValueError, TypeError, ArithmeticError):
            hint = "；超安全整数请用十进制字符串" if base == "integer" else ""
            raise invalid(f"第{index}项类型或范围不正确{hint}。") from None
    if len(json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")) > 64_000:
        raise invalid("单组JSON编码不能超过64,000字节。")
    return converted


def array_lengths(definitions, values=None):
    return {p["name"]: len(values[p["name"]]) if values is not None else 1
            for p in definitions if p.get("type") in ARRAY_TYPES}


def decode_array_values(definitions, values, request_format):
    if request_format not in {"query", "form"} or not isinstance(values, dict):
        return values
    result = dict(values)
    for spec in definitions:
        name = spec["name"]
        if spec.get("type") not in ARRAY_TYPES or name not in result:
            continue
        raw = result[name]
        try:
            if not isinstance(raw, str) or len(raw.encode("utf-8")) > 64_000:
                raise ValueError()
            result[name] = json.loads(raw)
        except (ValueError, TypeError, RecursionError, UnicodeError):
            raise GatewayError(f"数组参数 {name} 须使用单键JSON数组编码，且不超过64,000字节。", 422, "invalid_parameters") from None
    return result

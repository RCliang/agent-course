"""工具参数校验。对照源: pi/packages/ai/src/utils/validation.ts

TS 用 pi-schema 的 compile(..., { coerce: true })：先 coerce 再校验。
Python 用 jsonschema 校验 + 一个轻量 coerce 步骤，覆盖模型最常见的三类错误：
"42" → 42、单值 → 数组、可选属性传 null → 删除。
差异: 不做 pi-schema 的全量 JSON Schema 强制转换（如 format 校验、$ref 解析策略）。
"""

from __future__ import annotations

import copy
import json
from typing import Any

import jsonschema

from .types import Tool, ToolCall


def _coerce(value: Any, schema: Any) -> Any:
	if not isinstance(schema, dict):
		return value
	types = schema.get("type")
	type_list = types if isinstance(types, list) else [types] if types else []

	if value is None:
		return value

	if "array" in type_list and not isinstance(value, list):
		value = [value]
	if isinstance(value, list) and "items" in schema:
		return [_coerce(item, schema["items"]) for item in value]

	if isinstance(value, dict) and "properties" in schema:
		result = {}
		for key, item in value.items():
			prop_schema = schema["properties"].get(key)
			if item is None and isinstance(prop_schema, dict):
				prop_types = prop_schema.get("type")
				prop_types = prop_types if isinstance(prop_types, list) else [prop_types]
				if "null" not in prop_types:
					continue  # 可选属性传 null 视为省略
			result[key] = _coerce(item, prop_schema) if prop_schema is not None else item
		return result

	if isinstance(value, str):
		if "integer" in type_list:
			try:
				return int(value)
			except ValueError:
				return value
		if "number" in type_list:
			try:
				return float(value)
			except ValueError:
				return value
		if "boolean" in type_list and value in ("true", "false"):
			return value == "true"
	return value


def _format_path(path: tuple) -> str:
	return ".".join(str(part) for part in path) if path else "root"


def validate_tool_arguments(tool: Tool, tool_call: ToolCall) -> Any:
	"""校验（并 coerce）工具参数。失败抛 ValueError，消息格式对齐 TS 版。"""
	if tool_call.argumentsError:
		raise ValueError(f'Invalid arguments for tool "{tool_call.name}": {tool_call.argumentsError}')
	# 拷贝一份，工具修改参数不会污染 transcript 里的 toolCall（对应 structuredClone）。
	args = _coerce(copy.deepcopy(tool_call.arguments), tool.parameters)
	validator = jsonschema.Draft202012Validator(tool.parameters)
	errors = sorted(validator.iter_errors(args), key=lambda e: tuple(e.absolute_path))
	if not errors:
		return args
	lines = "\n".join(f"  - {_format_path(tuple(e.absolute_path))}: {e.message}" for e in errors)
	raise ValueError(
		f'Validation failed for tool "{tool_call.name}":\n{lines}\n\n'
		f"Received arguments:\n{json.dumps(tool_call.arguments, indent=2, ensure_ascii=False)}"
	)
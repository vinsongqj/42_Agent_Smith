from typing import Any, Dict, List
from mcp import types


JSON_TO_PYTHON = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "array": "list",
    "object": "dict",
    "null": "None"
}


def type_name(schema: Dict[str, Any]) -> str:
    if "anyOf" in schema:
        return " | ".join(type_name(s) for s in schema["anyOf"])
    json_type = schema.get("type")
    if json_type == "array" and "items" in schema:
        return f"list[{type_name(schema['items'])}]"
    return JSON_TO_PYTHON.get(str(json_type), "Any")


def signature(tool: types.Tool) -> str:
    schema = tool.input_schema or {}
    required = set(schema.get("required", []))
    params = []
    for name, property in schema.get("properties", {}).items():
        text = f"{name}: {type_name(property)}"
        if name not in required:
            text += f" = {property.get('default')!r}"
        params.append(text)
    return f"{tool.name}({', '.join(params)}) -> str"


def indent(text: str) -> List[str]:
    return [f"    {line.strip()}" if line.strip() else "" for line in
            text.strip().splitlines()]


def build_manual(
        tools: List[types.Tool],
        resources: List[types.Resource],
        prompts: List[types.Prompt]) -> str:
    lines = ["# Available functions", ""]
    for tool in tools:
        lines.append(signature(tool))
        lines += indent(tool.description or "No description.")
        lines.append("")
    lines.append("final_answer(answer: str) -> None")
    lines.append("    Submit the final answer and end the task.")
    lines.append("")
    if resources:
        lines.append("# Resources: read them with read_resource(uri)")
        for r in resources:
            lines.append(f"- {r.uri}: {r.description or r.name}")
        lines.append("")
    if prompts:
        lines.append("# Prompts: get them with get_prompt(name, arguments)")
        for p in prompts:
            args = ", ".join(a.name for a in p.arguments or [])
            lines.append(f"- {p.name}({args}): {p.description or ''}")
    return "\n".join(lines)

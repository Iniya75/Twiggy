"""Turn MCP tool schemas into the JSON Schema subset sent to Gemini.

Pydantic emits keywords (gt, max_digits, pattern, default, title) that a function
declaration may not accept. Those limits are kept as words in the description; the MCP
server still validates every argument, so nothing is loosened.
"""

from typing import Any

KEPT = ("type", "description", "enum", "minimum", "maximum")
NOTED = {
    "pattern": "must match",
    "gt": "greater than",
    "exclusiveMinimum": "greater than",
    "lt": "less than",
    "exclusiveMaximum": "less than",
    "minLength": "minimum length",
    "maxLength": "maximum length",
    "decimal_places": "maximum decimal places",
    "default": "default",
}


class UnsupportedSchema(ValueError):
    pass


def to_gemini(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> dict[str, Any]:
    defs = schema.get("$defs", defs or {})
    if "$ref" in schema:
        target = defs[schema["$ref"].rsplit("/", 1)[-1]]
        return to_gemini(target | {k: v for k, v in schema.items() if k != "$ref"}, defs)

    if options := schema.get("anyOf"):
        # "X or null" is just an optional X. "number or numeric string" is a number.
        usable = [o for o in options if o.get("type") != "null"]
        numbers = [o for o in usable if o.get("type") in ("number", "integer")]
        chosen = numbers[0] if numbers else usable[0] if len(usable) == 1 else None
        if chosen is None:
            raise UnsupportedSchema(f"unsupported union: {options}")
        outer = {k: v for k, v in schema.items() if k != "anyOf" and v is not None}
        return to_gemini(chosen | outer, defs)

    if "type" not in schema:
        raise UnsupportedSchema(f"schema without a type: {schema}")
    out: dict[str, Any] = {k: schema[k] for k in KEPT if k in schema}
    notes = [f"{text} {schema[k]}" for k, text in NOTED.items() if schema.get(k) is not None]
    if notes:
        out["description"] = "; ".join(filter(None, [out.get("description"), *notes]))
    if schema["type"] == "object":
        out["properties"] = {
            name: to_gemini(value, defs) for name, value in schema.get("properties", {}).items()
        }
        if schema.get("required"):
            out["required"] = schema["required"]
    if schema["type"] == "array":
        out["items"] = to_gemini(schema["items"], defs)
    return out

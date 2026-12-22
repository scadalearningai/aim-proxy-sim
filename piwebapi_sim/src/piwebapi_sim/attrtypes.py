"""AF attribute value types: coerce a value to an attribute's declared Type."""
from __future__ import annotations

import math

FLOAT_TYPES = {"double", "single", "float", "float32", "float64"}
INT_TYPES = {"int16", "int32", "int64", "byte"}


def coerce_static(attr_type: str, value):
    t = attr_type.lower() if isinstance(attr_type, str) else ""
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Value must be finite.")
    try:
        if t in FLOAT_TYPES:
            if isinstance(value, bool):
                raise ValueError
            f = float(value)
            if not math.isfinite(f):
                raise ValueError
            return f
        if t in INT_TYPES:
            f = float(value)
            if isinstance(value, bool) or not f.is_integer():
                raise ValueError
            return int(f)
        if t == "boolean":
            if isinstance(value, bool):
                return value
            if str(value).lower() in ("true", "false"):
                return str(value).lower() == "true"
            raise ValueError
        if t == "string":
            return "" if value is None else str(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"Value '{value}' is not valid for attribute type '{attr_type}'.") from None
    return value

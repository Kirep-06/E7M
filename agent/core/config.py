import re


def merge_config_attach(context, param: dict, config_nodes: tuple[str, ...]) -> dict:
    """将各独立配置节点的 attach 字段作为默认值合并进 param（显式 param 优先）。"""
    merged = {}
    if context is not None and hasattr(context, "get_node_data"):
        for node in config_nodes:
            data = context.get_node_data(node)
            attach = data.get("attach") if isinstance(data, dict) else None
            if isinstance(attach, dict):
                merged.update(attach)
    merged.update(param)
    return merged


def int_param(value, name: str, minimum: int, *, allow_string=True, maximum=None) -> int:
    if type(value) is int:
        number = value
    elif allow_string and isinstance(value, str) and re.fullmatch(r"[0-9]{1,9}", value.strip()):
        number = int(value)
    else:
        raise ValueError(f"{name} 必须为整数")
    if number < minimum:
        raise ValueError(f"{name} 不能小于 {minimum}")
    if maximum is not None and number > maximum:
        raise ValueError(f"{name} 不能大于 {maximum}")
    return number


def bool_param(value, name: str, *, strict=True, default=True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    if not strict:
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            token = value.strip().lower()
            if token in ("1", "yes", "y", "on"):
                return True
            if token in ("0", "no", "n", "off"):
                return False
        return default
    raise ValueError(f"{name} 必须为 true 或 false")


def validate_keys(param, allowed, label):
    unknown = param.keys() - allowed
    if unknown:
        names = ", ".join(sorted(map(str, unknown)))
        raise ValueError(f"不支持的{label}参数：{names}")

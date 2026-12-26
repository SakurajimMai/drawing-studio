"""LiteGraph UI workflow JSON to ComfyUI API prompt converter and COMBO schema reader."""
from __future__ import annotations

import copy

from .node_adapters import WorkflowError


def combo_choices(spec):
    """Read legacy list enums and current COMBO/options schemas alike."""
    if not isinstance(spec, (list, tuple)) or not spec:
        return None
    if isinstance(spec[0], list):
        return spec[0]
    if spec[0] == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
        options = spec[1].get("options")
        return options if isinstance(options, list) else None
    return None


def ui_to_api(workflow: dict, object_info: dict | None = None, widget_names: dict | None = None) -> dict:
    """Convert regular LiteGraph JSON, without guessing unknown widget order."""
    info, names = object_info or {}, widget_names or {}
    nodes = {str(n["id"]): n for n in workflow.get("nodes", [])}
    links = {}
    for link in workflow.get("links", []):
        if isinstance(link, dict):
            links[str(link["id"])] = (str(link["origin_id"]), link["origin_slot"])
        else:
            links[str(link[0])] = (str(link[1]), link[2])

    def source(link_id, visited=None):
        visited = set() if visited is None else visited
        if str(link_id) in visited:
            raise WorkflowError("工作流链接存在循环")
        visited.add(str(link_id))
        if str(link_id) not in links:
            raise WorkflowError(f"找不到工作流链接 {link_id}")
        node_id, slot = links[str(link_id)]
        node = nodes[node_id]
        if node["type"] == "Reroute":
            return source(node["inputs"][0]["link"], visited)
        if node.get("mode", 0) == 2:
            raise WorkflowError(f"节点 {node_id} 已禁用，请启用后导出 API JSON")
        if node.get("mode", 0) == 4:
            output_type = node.get("outputs", [])[slot].get("type")
            candidates = [
                x for x in node.get("inputs", []) if x.get("type") == output_type and x.get("link") is not None
            ]
            if len(candidates) == 1:
                return source(candidates[0]["link"], visited)
            if not candidates:
                return None  # bypassed optional configuration (e.g. torch.compile)
            raise WorkflowError(f"旁路节点 {node_id} 有多个候选输入，请导出 API JSON")
        if node["type"] == "PrimitiveNode":
            return copy.deepcopy(node["widgets_values"][0])
        return [node_id, slot]

    result = {}
    for node_id, node in nodes.items():
        cls = node["type"]
        if cls in ("Reroute", "PrimitiveNode", "Note", "MarkdownNote") or node.get("mode", 0) == 2:
            continue
        if node.get("mode", 0) == 4:
            continue
        node_info = info.get(cls, {})
        inputs, linked = {}, {}
        for item in node.get("inputs", []):
            if item.get("link") is not None:
                value = source(item["link"])
                if value is not None:
                    linked[item["name"]] = value
        values = node.get("widgets_values", [])
        if isinstance(values, dict):
            inputs.update(values)
        elif values:
            explicit = names.get(node_id, names.get(cls))
            if explicit is not None:
                if len(explicit) != len(values):
                    raise WorkflowError(f"节点 {node_id} widget_names 与 widgets_values 长度不同")
                inputs.update({k: v for k, v in zip(explicit, values) if k is not None})
            else:
                if not node_info:
                    raise WorkflowError(f"UI 导入需要节点 {cls} 的 /object_info 或 widget_names 映射")
                index = 0
                specs = {
                    **node_info.get("input", {}).get("required", {}),
                    **node_info.get("input", {}).get("optional", {}),
                }
                ui_widgets = [i["name"] for i in node.get("inputs", []) if i.get("widget") and i.get("link") is None]
                order = ui_widgets or [
                    name
                    for group in ("required", "optional")
                    for name in node_info.get("input_order", {}).get(
                        group, list(node_info.get("input", {}).get(group, {}))
                    )
                ]
                for name in order:
                    if name == "upload" and cls in ("LoadImage", "LoadImageMask"):
                        index += 1  # UI-only image upload chooser
                        continue
                    if name not in specs:
                        raise WorkflowError(f"节点 {node_id} 控件 {name} 无服务器定义，请提供 widget_names")
                    spec = specs[name]
                    kind, opts = spec[0], spec[1] if len(spec) > 1 else {}
                    if opts.get("forceInput") or not (
                        isinstance(kind, list) or kind in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO")
                    ):
                        continue
                    if name in linked:
                        continue
                    if index >= len(values):
                        raise WorkflowError(f"节点 {node_id} 缺少控件 {name}；请导出 API JSON 或提供 widget_names")
                    inputs[name] = values[index]
                    index += 1
                    if opts.get("control_after_generate") or (
                        name in ("seed", "noise_seed")
                        and index < len(values)
                        and values[index] in ("fixed", "increment", "decrement", "randomize")
                    ):
                        index += 1
                    if (
                        opts.get("image_upload")
                        and not ui_widgets
                        and index < len(values)
                        and values[index] in ("image", "video")
                    ):
                        index += 1
                if index != len(values):
                    raise WorkflowError(
                        f"节点 {node_id} 有无法识别的控件，请提供 widget_names（忽略项填 null）或导出 API JSON"
                    )
        inputs.update(linked)
        result[node_id] = {"class_type": cls, "inputs": inputs, "_meta": {"title": node.get("title", cls)}}
    if not result:
        raise WorkflowError("工作流没有可执行节点")
    return result

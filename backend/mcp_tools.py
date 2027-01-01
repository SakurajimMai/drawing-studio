"""Typed Streamable HTTP MCP surface over Drawing Studio's authenticated REST API.

Loaded strictly behind `mcp_gateway.has_mcp_sdk()` so Android/Termux environments
without the Python 3.11+ `mcp` v2 package continue to boot cleanly.
"""
from __future__ import annotations

from mcp.server import MCPServer

from .mcp_domains.common import (  # noqa: F401
    EDIT,
    LOOKUP,
    PUBLISH,
    READ,
    WRITE,
    HfRepoId,
    Identifier,
    Limit,
    ModelId,
    Page,
    Revision,
    Script,
    _SAFE_CODED_HINTS,
    _api,
    _page,
    _pick,
    reject_host_paths,
    sanitize_text,
    strip_unsafe_fields,
)
from .mcp_domains.gallery_manga import register_gallery_and_manga_tools
from .mcp_domains.models_hub import register_model_and_hub_tools
from .mcp_domains.runtime_llm import register_runtime_and_llm_tools
from .mcp_domains.studio_extensions import register_studio_and_extension_tools
from .mcp_domains.workflows_tasks import register_workflow_and_task_tools


def create_server(version: str) -> MCPServer:
    server = MCPServer(
        'drawing-studio',
        title='Drawing Studio',
        version=version,
        subscriptions=False,
        log_level=None,
        instructions=(
            'Use read tools first. Ask before starting Colab GPUs, downloading models, '
            'submitting GPU tasks, deleting items, uploading assets to HuggingFace, or publishing Civitai posts.'
        ),
    )
    register_runtime_and_llm_tools(server)
    register_workflow_and_task_tools(server)
    register_model_and_hub_tools(server)
    register_gallery_and_manga_tools(server)
    register_studio_and_extension_tools(server)
    return server

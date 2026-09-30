"""Raíz perezosa del SDK de OpenHands — parche 1 de MultiAgentG.

GENERADO por `scripts/make_lazy_root.py` desde el original
(`donantes/openhands-sdk/openhands-sdk/openhands/sdk/__init__.py` @ `632894b7`).
No se edita a mano: si el upstream cambia, se re-genera y el test de
equivalencia (`tests/multiagentg/test_lazy_root.py`) dice qué se movió.

Por qué existe este parche:

1. **Perezoso.** El original importa el agente entero al cargar el paquete,
   así que pedir `openhands.sdk.git` arrastraba `litellm`, `fastmcp` y
   compañía: 26 dependencias para leer un diff. Aquí solo se importa el
   módulo que define el nombre pedido (PEP 562, `__getattr__`).
2. **Sin efectos al importar.** El original llama a `_print_banner()`, así
   que importar el SDK escribe en stdout. Un agente que ejecuta comandos
   no debe escribir por su cuenta.

Superficie pública: 86 nombres, los mismos que el original.
"""

from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from typing import Any

#: nombre público -> módulo que lo define (derivado con `ast`).
_EXPORTS: dict[str, str] = {
    "ACPAgentSettings": "openhands.sdk.settings",
    "ACPFileSecretSpec": "openhands.sdk.settings",
    "ACPModelOption": "openhands.sdk.settings",
    "ACPProviderInfo": "openhands.sdk.settings",
    "ACP_PROVIDERS": "openhands.sdk.settings",
    "Action": "openhands.sdk.tool",
    "Agent": "openhands.sdk.agent",
    "AgentBase": "openhands.sdk.agent",
    "AgentContext": "openhands.sdk.context",
    "AgentSettingsBase": "openhands.sdk.settings",
    "AgentSettingsConfig": "openhands.sdk.settings",
    "AsyncRemoteWorkspace": "openhands.sdk.workspace",
    "BaseConversation": "openhands.sdk.conversation",
    "CondenserSettings": "openhands.sdk.settings",
    "Conversation": "openhands.sdk.conversation",
    "ConversationCallbackType": "openhands.sdk.conversation",
    "ConversationExecutionStatus": "openhands.sdk.conversation",
    "ConversationSettings": "openhands.sdk.settings",
    "ConversationStats": "openhands.sdk.conversation.conversation_stats",
    "Event": "openhands.sdk.event",
    "FallbackStrategy": "openhands.sdk.llm",
    "FileStore": "openhands.sdk.io",
    "HookExecutionEvent": "openhands.sdk.event",
    "ImageContent": "openhands.sdk.llm",
    "LLM": "openhands.sdk.llm",
    "LLMConvertibleEvent": "openhands.sdk.event",
    "LLMProfileStore": "openhands.sdk.llm",
    "LLMRegistry": "openhands.sdk.llm",
    "LLMStreamChunk": "openhands.sdk.llm",
    "LLMSummarizingCondenser": "openhands.sdk.context.condenser",
    "LLM_PROFILE_SCHEMA_VERSION": "openhands.sdk.llm",
    "LocalConversation": "openhands.sdk.conversation",
    "LocalFileStore": "openhands.sdk.io",
    "LocalWorkspace": "openhands.sdk.workspace",
    "MCPClient": "openhands.sdk.mcp",
    "MCPToolDefinition": "openhands.sdk.mcp",
    "MCPToolObservation": "openhands.sdk.mcp",
    "Message": "openhands.sdk.llm",
    "MessageEvent": "openhands.sdk.event.llm_convertible",
    "Observation": "openhands.sdk.tool",
    "OpenHandsAgentSettings": "openhands.sdk.settings",
    "Plugin": "openhands.sdk.plugin",
    "RedactedThinkingBlock": "openhands.sdk.llm",
    "RegistryEvent": "openhands.sdk.llm",
    "RemoteConversation": "openhands.sdk.conversation",
    "RemoteWorkspace": "openhands.sdk.workspace",
    "SettingProminence": "openhands.sdk.settings.metadata",
    "SettingsChoice": "openhands.sdk.settings",
    "SettingsFieldMetadata": "openhands.sdk.settings.metadata",
    "SettingsFieldSchema": "openhands.sdk.settings",
    "SettingsSchema": "openhands.sdk.settings",
    "SettingsSectionMetadata": "openhands.sdk.settings.metadata",
    "SettingsSectionSchema": "openhands.sdk.settings",
    "TextContent": "openhands.sdk.llm",
    "ThinkingBlock": "openhands.sdk.llm",
    "TokenCallbackType": "openhands.sdk.llm",
    "TokenUsage": "openhands.sdk.llm",
    "Tool": "openhands.sdk.tool",
    "ToolDefinition": "openhands.sdk.tool",
    "VerificationSettings": "openhands.sdk.settings",
    "Workspace": "openhands.sdk.workspace",
    "agent_definition_to_factory": "openhands.sdk.subagent",
    "apply_agent_settings_diff": "openhands.sdk.settings",
    "build_session_model_meta": "openhands.sdk.settings",
    "create_mcp_tools": "openhands.sdk.mcp",
    "default_agent_settings": "openhands.sdk.settings",
    "detect_acp_provider_by_agent_name": "openhands.sdk.settings",
    "discover_agents": "openhands.sdk.subagent",
    "export_agent_settings_schema": "openhands.sdk.settings",
    "export_settings_schema": "openhands.sdk.settings",
    "field_meta": "openhands.sdk.settings.metadata",
    "get_acp_provider": "openhands.sdk.settings",
    "get_logger": "openhands.sdk.logger",
    "list_registered_tools": "openhands.sdk.tool",
    "load_agents_from_dir": "openhands.sdk.subagent",
    "load_memory": "openhands.sdk.context",
    "load_project_agents": "openhands.sdk.subagent",
    "load_project_skills": "openhands.sdk.skills",
    "load_skills_from_dir": "openhands.sdk.skills",
    "load_user_agents": "openhands.sdk.subagent",
    "load_user_skills": "openhands.sdk.skills",
    "page_iterator": "openhands.sdk.utils",
    "register_agent": "openhands.sdk.subagent",
    "register_tool": "openhands.sdk.tool",
    "resolve_tool": "openhands.sdk.tool",
    "validate_agent_settings": "openhands.sdk.settings",
}

#: Subpaquetes resueltos como módulo, sin tocar la API. Se leen del árbol
#: real, no del mapa de nombres: `git` y `security` no exportan API pública.
_SUBPACKAGES = frozenset(
    {
        "agent",
        "context",
        "conversation",
        "critic",
        "event",
        "extensions",
        "git",
        "hooks",
        "io",
        "llm",
        "logger",
        "marketplace",
        "mcp",
        "observability",
        "plugin",
        "profiles",
        "secret",
        "security",
        "settings",
        "skills",
        "subagent",
        "testing",
        "tool",
        "utils",
        "workspace",
    }
)

__all__ = [
    "ACP_PROVIDERS",
    "LLM",
    "LLM_PROFILE_SCHEMA_VERSION",
    "ACPAgentSettings",
    "ACPFileSecretSpec",
    "ACPModelOption",
    "ACPProviderInfo",
    "Action",
    "Agent",
    "AgentBase",
    "AgentContext",
    "AgentSettingsBase",
    "AgentSettingsConfig",
    "AsyncRemoteWorkspace",
    "BaseConversation",
    "CondenserSettings",
    "Conversation",
    "ConversationCallbackType",
    "ConversationExecutionStatus",
    "ConversationSettings",
    "ConversationStats",
    "Event",
    "FallbackStrategy",
    "FileStore",
    "HookExecutionEvent",
    "ImageContent",
    "LLMConvertibleEvent",
    "LLMProfileStore",
    "LLMRegistry",
    "LLMStreamChunk",
    "LLMSummarizingCondenser",
    "LocalConversation",
    "LocalFileStore",
    "LocalWorkspace",
    "MCPClient",
    "MCPToolDefinition",
    "MCPToolObservation",
    "Message",
    "MessageEvent",
    "Observation",
    "OpenHandsAgentSettings",
    "Plugin",
    "RedactedThinkingBlock",
    "RegistryEvent",
    "RemoteConversation",
    "RemoteWorkspace",
    "SettingProminence",
    "SettingsChoice",
    "SettingsFieldMetadata",
    "SettingsFieldSchema",
    "SettingsSchema",
    "SettingsSectionMetadata",
    "SettingsSectionSchema",
    "TextContent",
    "ThinkingBlock",
    "TokenCallbackType",
    "TokenUsage",
    "Tool",
    "ToolDefinition",
    "VerificationSettings",
    "Workspace",
    "__version__",
    "agent_definition_to_factory",
    "apply_agent_settings_diff",
    "build_session_model_meta",
    "create_mcp_tools",
    "default_agent_settings",
    "detect_acp_provider_by_agent_name",
    "discover_agents",
    "export_agent_settings_schema",
    "export_settings_schema",
    "field_meta",
    "get_acp_provider",
    "get_logger",
    "list_registered_tools",
    "load_agents_from_dir",
    "load_memory",
    "load_project_agents",
    "load_project_skills",
    "load_skills_from_dir",
    "load_user_agents",
    "load_user_skills",
    "page_iterator",
    "register_agent",
    "register_tool",
    "resolve_tool",
    "validate_agent_settings",
]


def __getattr__(name: str) -> Any:
    """Importa solo lo necesario para resolver `name`."""
    if name == "__version__":
        try:
            value = version("openhands-sdk")
        except PackageNotFoundError:
            value = "0.0.0"  # entornos editables o sin empaquetar
        globals()["__version__"] = value
        return value

    if name in _SUBPACKAGES:
        # Un subpaquete se importa tal cual: barato y sin tocar el resto.
        module = import_module(f"openhands.sdk.{name}")
        globals()[name] = module
        return module

    module_path = _EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module 'openhands.sdk' has no attribute {name!r}")

    module = import_module(module_path)
    value = getattr(module, name)
    # Se cachea: el siguiente acceso no vuelve a importar ni a resolver.
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """`dir(openhands.sdk)` sin importar nada (el original importaba todo)."""
    return sorted(set(globals()) | set(__all__) | _SUBPACKAGES)

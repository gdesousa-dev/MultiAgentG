"""Core package for MultiAgentG — failures, models, harness contracts."""

from multiagentg.domain.failures import ExecutionFailure, FailureKind
from multiagentg.domain.harness import (
    CodeApplicationPort,
    CodeStore,
    EventSink,
    HarnessConnection,
    HarnessFactory,
    HarnessSelection,
)
from multiagentg.domain.json_types import JsonObject
from multiagentg.domain.models import (
    CodeCatalog,
    CodeDetail,
    CodeItem,
    CodeItemPage,
    CodeModel,
    CodePage,
    CodePrompt,
    CodeRun,
    CodeSession,
    HarnessEvent,
    ItemUpdate,
    NativeThread,
    NativeTurn,
    PromptRequest,
)

__all__ = [
    "CodeApplicationPort",
    "CodeCatalog",
    "CodeDetail",
    "CodeItem",
    "CodeItemPage",
    "CodeModel",
    "CodePage",
    "CodePrompt",
    "CodeRun",
    "CodeSession",
    "CodeStore",
    "EventSink",
    "ExecutionFailure",
    "FailureKind",
    "HarnessConnection",
    "HarnessEvent",
    "HarnessFactory",
    "HarnessSelection",
    "ItemUpdate",
    "JsonObject",
    "NativeThread",
    "NativeTurn",
    "PromptRequest",
]

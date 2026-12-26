"""The agent's patch tool: `apply_patch`, registered like every other tool (B-28).

Layer: infrastructure (it lives with the mount of the vendored server). Like
`webfetch_tool` and `pregunta_tool`, this module imports the SDK at its top,
so it is only entered from the vendor branch of `create_app`, which is the one
place that installs it; nothing else imports it.

**How it is registered.** With `openhands.sdk.tool.registry.register_tool`
(`install()` at the bottom), the one mechanism the vendored tools use
(`register_tool(FileEditorTool.name, FileEditorTool)`,
`vendor/openhands/tools/file_editor/definition.py:272`): there is no second
registry and no second resolver, and an agent that names `apply_patch`
resolves it because that single registry carries it.

**Why the name and the argument are the vendor's own.** The permission of this
tool is not decided by a generic identity: the gate reads every path of the
`patch` argument and decides each one as an `edit` —
`gate_ejecucion._recursos_de` turns each `*** Update File`, `*** Add File`,
`*** Delete File` and `*** Move to` header into an `("edit", ruta)` pair, read
by the engine's own `patch_paths` so that both see the same path, and `command_gate.decidir_recursos`
(`command_gate.py:699`) takes the strictest decision over all of them, so ONE
denied path denies the whole patch (ADR 0051) and a protected file cannot be
touched by a patch any more than by the editor. A tool with another name, or
with its paths inside a different argument, would reach that gate as a single
generic identity and a rule denying a path would never see it. So the wire
shape is fixed by what the gate already reads: the name `apply_patch` and the
field `patch`.

The vendor already ships a patch tool —`ApplyPatchTool`,
`vendor/openhands/tools/apply_patch/definition.py:129`, self-registered on
import (`…:181`) and only imported by its GPT-5 preset
(`vendor/openhands/tools/preset/gpt5.py:21`)— and this module deliberately
does NOT import it. Three reasons, all readable in that file: its executor
writes with the vendor's own core, without the product's secrets rule
(`definition.py:84-120`); importing it would leave ITS resolver installed
under this same name in the single registry (`registry.py:141-143` keeps the
last one registered, with a duplicate warning each boot); and its
`to_responses_tool` override hides the schema on the assumption of a model
whose provider knows the tool server-side (`definition.py:157-178`), which is
not the product's any-OpenAI-compatible-model case. What is reused instead is
the vendor's contract —the name, the `*** Begin Patch` format and the `patch`
argument the gate parses— plus the product's own engine and rules below.

**What the executor runs.** The product's own engine,
`application/patching/__init__.py:apply_patch` (`apply_patch(texto,
workspace)`), the one `tests/multiagentg/test_edit_patch.py` already covers: it
parses and computes the WHOLE change before a single byte is written, so a
patch that does not apply leaves nothing half-done, and its paths are closed
inside the conversation's workspace —no absolute path, no `..` escape. One
patch carries the four operations: add, update, move and delete.

**What is refused before anything is written.** Credentials, with the product's
own rule (`domain/secretos.py:hallazgos`): a patch carrying a token, a key or
a path that holds credentials is refused naming the KIND seen, never the
credential, and nothing is written. A patch that does not parse, or that names
a file it cannot find, is an error observation with the reason; a write the
disk refuses is an error observation too. The agent reads the reason and keeps
going, which is what the rest of the tools do.

**How it is governed.** Like every other tool of the agent, through the
execution gate `gate_ejecucion` installs on `Agent._requires_user_confirmation`
—no second permission mechanism— where the `("edit", ruta)` pairs above are
what the `edit` rules of `permisos.toml`, the protected paths and the modes
are tested against. It declares itself a write (`readOnlyHint` false) and
destructive (it can delete, and a move removes the source).
"""

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from openhands.sdk.tool import (
    Action,
    Observation,
    ToolAnnotations,
    ToolDefinition,
    ToolExecutor,
)
from pydantic import Field

from multiagentg.application.patching import apply_patch as aplicar_parche
from multiagentg.application.patching.patch import Commit, DiffError
from multiagentg.domain.secretos import hallazgos

if TYPE_CHECKING:
    from typing import Self

    from openhands.sdk.conversation import LocalConversation
    from openhands.sdk.conversation.state import ConversationState

#: The registry key and the name the model calls the tool by. It is written,
#: not derived from the class name, for the same reason `webfetch`'s is: the
#: vendor builds the key from the class (`PatchTool` -> `patch`) and the name
#: the gate already knows —and the agent a preset names— is `apply_patch`.
NAME = "apply_patch"

_DESCRIPTION = """Apply ONE patch that edits files of the workspace: add, update, move and delete in a single call.

The patch is text in the `*** Begin Patch` … `*** End Patch` format. One header per file, followed by the hunks of that file:

*** Begin Patch
*** Update File: src/app.py
@@
 unchanged line (a leading space)
-line that disappears
+line that takes its place
*** Add File: docs/new.md
+first line of the new file
+second line
*** Delete File: src/old.py
*** Update File: src/moved.py
*** Move to: src/renamed.py
*** End Patch

Rules of the format:

- Paths are relative to the workspace of the conversation, with `/` as separator. There is no way to name a file outside it.
- `*** Add File` needs the whole content of the new file; `*** Update File` needs hunks whose context matches the file exactly (`@@` with no numbers is fine); `*** Delete File` needs nothing else; a move is the `*** Update File` header of the file followed by `*** Move to:` with the destination.
- The four operations can travel together: one patch can add, update, move and delete. Each file belongs to ONE section, as source or as destination: a swap or a chain of moves takes several patches. A hunk that does not match aborts the patch with the reason, and then NOTHING is written —not even the parts that matched.
- Every path the patch names needs the `edit` permission and is checked one by one: if any of them is denied or protected, the WHOLE patch is denied and no file is touched.
- A credential —a key, a token, an assignment or a path that holds credentials— is refused with the kind of credential it is, before anything is written.

Use it to make several related edits at once, or to create or remove files. For one small change in a file you already have in context, the simpler edit tools are cheaper.
"""


class PatchAction(Action):
    """The argument of the call: the whole patch, in its text format."""

    patch: str = Field(
        description=(
            "The patch text, from '*** Begin Patch' to '*** End Patch', with "
            "one header per file ('*** Update File:', '*** Add File:', "
            "'*** Delete File:' and, for a move, '*** Move to:')."
        ),
    )


class PatchObservation(Observation):
    """What the patch did, or why it did nothing."""


def resumen(commit: Commit, fuzz: int) -> str:
    """What the patch did, in one line the agent can read.

    The summary comes from the engine's own commit —the computed change, not a
    guess— so every operation it reports did happen. A moved file reads as the
    pair it is (source to destination); `fuzz` is named only when it is not 0,
    because a hunk matched without being exact and the model should know.
    """
    partes: list[str] = []
    for ruta, cambio in commit.changes.items():
        if cambio.move_path:
            partes.append(f"move {ruta} -> {cambio.move_path}")
        else:
            partes.append(f"{cambio.type} {ruta}")
    if not partes:
        return "the patch changed nothing"
    texto = ", ".join(partes)
    if fuzz:
        texto += f" (some context matched with {fuzz} lines of fuzz)"
    return texto


class PatchExecutor(ToolExecutor[PatchAction, PatchObservation]):
    """The executor: the secrets rule first, then the product's engine.

    The workspace is bound at creation, the way the vendored patch tool binds
    it: the gate has already decided every path of this patch before the
    executor runs, so what is left is to apply it, and applying it writes
    nothing unless the whole patch applies.
    """

    def __init__(self, workspace_root: str | Path) -> None:
        self.workspace_root = Path(workspace_root).resolve()

    def __call__(
        self,
        action: PatchAction,
        conversation: "LocalConversation | None" = None,
    ) -> PatchObservation:
        vistos = hallazgos(action.patch)
        if vistos:
            return PatchObservation.from_text(
                text=(
                    "the patch was refused: it carries "
                    + " or ".join(vistos)
                    + ". Write the change without the credential."
                ),
                is_error=True,
            )
        try:
            _, fuzz, commit = aplicar_parche(action.patch, self.workspace_root)
        except DiffError as exc:
            # Nothing stays written: the whole change is computed before the
            # first write, and a disk that fails in the middle is undone (the
            # error names what could not be).
            return PatchObservation.from_text(text=str(exc), is_error=True)
        except OSError as exc:
            return PatchObservation.from_text(
                text=f"the patch could not be written: {exc}", is_error=True
            )
        return PatchObservation.from_text(text=resumen(commit, fuzz))


class PatchTool(ToolDefinition[PatchAction, PatchObservation]):
    """The tool: one name, one executor, write and destructive."""

    name: ClassVar[str] = NAME

    @classmethod
    def create(
        cls,
        conv_state: "ConversationState | None" = None,
        **params,
    ) -> Sequence["Self"]:
        """The tool with its executor, bound to the conversation's workspace.

        It takes no parameters: what it needs comes in every call. A profile
        that passes one is a profile that does not know this tool. Without a
        conversation state there is no workspace to write into, and a patch
        tool with no workspace would be a patch tool pointing wherever the
        server happens to run: that is refused here, not guessed.
        """
        if params:
            raise ValueError("apply_patch does not accept parameters")
        espacio = getattr(getattr(conv_state, "workspace", None), "working_dir", None)
        if not espacio:
            raise ValueError("apply_patch needs a conversation with a workspace")
        return [
            cls(
                description=_DESCRIPTION,
                action_type=PatchAction,
                observation_type=PatchObservation,
                annotations=ToolAnnotations(
                    title=NAME,
                    # It writes files, and it can remove them: the summary of
                    # the model's risk has to say so.
                    readOnlyHint=False,
                    destructiveHint=True,
                    idempotentHint=False,
                    openWorldHint=False,
                ),
                executor=PatchExecutor(espacio),
            )
        ]


def install() -> None:
    """Register the tool in the vendor's registry (idempotent).

    `create_app` calls it with the vendor already imported, next to the ones
    for `webfetch` and `pregunta` and before the tolerance of unregistered
    tools. Registering the same name twice only earns a duplicate warning from
    the registry, so it is checked first.
    """
    from openhands.sdk.tool.registry import list_registered_tools, register_tool

    if NAME in list_registered_tools():
        return
    register_tool(NAME, PatchTool)

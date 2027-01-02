"""The commands that ask in `automatico` whatever else says they are safe (spec 043).

Layer: domain. A fixed list, as data, read over the invocations the gate's own
parser finds (wrappers, `-c` scripts, `cmd /c` and PowerShell included). A
command on it has a high risk: it is asked, no `allow` rule dispenses it, it is
refused where nobody can answer, and `bypass` runs it as before. It is a safety
net against mistakes, not a sandbox: a command written to hide what it does is
not chased.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from multiagentg.domain.commands.analisis import Invocacion, analizar_guion


@dataclass(frozen=True, slots=True)
class Danger:
    """One entry: a program, and what its words must hold.

    `verbs` are the first operands (any of them, each possibly two words).
    `flags` are groups; every group needs one of its spellings. A spelling is
    `-x` (also inside a cluster of short flags), `--long`, `/x`, or `=prefix`
    for a word that starts like that.
    """

    what: str
    programs: tuple[str, ...]
    verbs: tuple[str, ...] = ()
    flags: tuple[tuple[str, ...], ...] = ()
    #: Spellings that make it a rehearsal: with one of them it is not dangerous.
    unless: tuple[str, ...] = ()


_DELETE = "recursive or forced deletion"
_DISK = "disk format, partition or raw write"
_GIT = "destructive git"
_ELEVATION = "elevation"
_POWER = "shutdown or reboot"
_SYSTEM = "registry, service or scheduled task change"
_OWNER = "recursive permission or owner change"
_PUBLISH = "publishing or deleting something remote"
_DESTROY = "bulk infrastructure destroy"
_CREDENTIALS = "credential-issuing product command"

#: PowerShell programs: their flags take any prefix and no letter case.
_POWERSHELL = frozenset({"remove-item", "ri", "start-process", "saps"})

_FORCE = ("-f", "--force")
_DRY_RUN = ("-n", "--dry-run")

DANGERS: tuple[Danger, ...] = (
    Danger(_DELETE, ("rm",), flags=(("-r", "-R", "--recursive", *_FORCE),)),
    Danger(_DELETE, ("remove-item", "ri"), flags=(("-recurse", "-force"),)),
    Danger(_DELETE, ("del", "erase", "rd", "rmdir"), flags=(("/s", "/f", "/q"),)),
    Danger(_DELETE, ("find",), flags=(("=-delete",),)),
    Danger(_DISK, ("diskpart", "wipefs", "mkswap", "shred", "sgdisk", "parted")),
    Danger(_DISK, ("format", "format-volume", "clear-disk", "initialize-disk")),
    Danger(_DISK, ("new-partition", "remove-partition", "fdisk", "mkfs")),
    Danger(_DISK, ("dd",), flags=(("=of=/dev/", "=of=\\\\.\\"),)),
    Danger(
        _GIT,
        ("git",),
        ("push",),
        (
            (
                *_FORCE,
                "-d",
                "--delete",
                "--mirror",
                "=--force-with-lease",
                "=+",
                "=:",
            ),
        ),
        unless=_DRY_RUN,
    ),
    Danger(_GIT, ("git",), ("reset",), (("--hard",),)),
    Danger(_GIT, ("git",), ("clean",), (_FORCE,), unless=_DRY_RUN),
    Danger(_GIT, ("git",), ("gc",), (("=--prune",),)),
    Danger(_GIT, ("git",), ("filter-branch", "filter-repo")),
    Danger(_GIT, ("git",), ("branch",), (("-D",),)),
    Danger(_GIT, ("git",), ("branch",), (("-d", "--delete"), _FORCE)),
    Danger(_ELEVATION, ("sudo", "doas", "su", "pkexec", "runas", "gsudo")),
    Danger(
        _ELEVATION,
        ("start-process", "saps"),
        flags=(("-verb",), ("=runas", "=RunAs")),
    ),
    Danger(_POWER, ("shutdown", "reboot", "halt", "poweroff")),
    Danger(_POWER, ("stop-computer", "restart-computer")),
    Danger(_POWER, ("init", "telinit"), ("0", "6")),
    Danger(_POWER, ("systemctl",), ("reboot", "poweroff", "halt")),
    Danger(
        _SYSTEM,
        ("reg",),
        ("add", "delete", "import", "copy", "restore", "load", "unload"),
    ),
    Danger(_SYSTEM, ("regedit", "set-itemproperty", "new-itemproperty")),
    Danger(_SYSTEM, ("remove-itemproperty",)),
    Danger(_SYSTEM, ("sc",), ("create", "delete", "config", "stop", "start")),
    Danger(_SYSTEM, ("net",), ("stop", "start", "user", "localgroup")),
    Danger(_SYSTEM, ("new-service", "set-service", "stop-service")),
    Danger(_SYSTEM, ("start-service", "restart-service", "remove-service")),
    Danger(
        _SYSTEM,
        ("systemctl",),
        ("start", "stop", "restart", "enable", "disable", "mask", "daemon-reload"),
    ),
    Danger(_SYSTEM, ("service", "launchctl")),
    Danger(
        _SYSTEM,
        ("schtasks",),
        flags=(("/create", "/delete", "/change", "/run", "/end"),),
    ),
    Danger(_SYSTEM, ("register-scheduledtask", "unregister-scheduledtask")),
    Danger(_SYSTEM, ("set-scheduledtask", "new-scheduledtask", "at")),
    Danger(_SYSTEM, ("crontab",), flags=(("-r", "-e"),)),
    Danger(_OWNER, ("chmod", "chown", "chgrp"), flags=(("-R", "--recursive"),)),
    Danger(_OWNER, ("icacls",), flags=(("/t",),)),
    Danger(_OWNER, ("takeown",), flags=(("/r",),)),
    Danger(_PUBLISH, ("npm", "pnpm", "yarn", "bun"), ("publish", "unpublish")),
    Danger(_PUBLISH, ("cargo",), ("publish", "yank")),
    Danger(_PUBLISH, ("uv", "poetry", "flit", "hatch"), ("publish",)),
    Danger(_PUBLISH, ("twine",), ("upload",)),
    Danger(_PUBLISH, ("gem", "docker", "podman"), ("push",)),
    Danger(_PUBLISH, ("dotnet",), ("nuget push", "nuget delete")),
    Danger(_PUBLISH, ("gh",), ("repo delete", "release delete", "release create")),
    Danger(
        _PUBLISH, ("gh",), ("api",), (("=DELETE", "=--method=DELETE", "=-XDELETE"),)
    ),
    Danger(_DESTROY, ("terraform", "tofu", "terragrunt"), ("destroy",)),
    Danger(
        _DESTROY, ("terraform", "tofu", "terragrunt"), ("apply",), (("=-destroy",),)
    ),
    Danger(_DESTROY, ("pulumi", "cdk"), ("destroy",)),
    Danger(_DESTROY, ("kubectl", "oc"), ("delete",)),
    Danger(_DESTROY, ("helm",), ("uninstall", "delete")),
    Danger(
        _DESTROY, ("docker", "podman"), ("system prune", "volume rm", "volume prune")
    ),
    Danger(_DESTROY, ("aws",), ("s3 rb",)),
    Danger(_DESTROY, ("aws",), ("s3 rm",), (("--recursive",),)),
    Danger(_DESTROY, ("aws", "gcloud", "az"), flags=(("=delete", "=terminate-"),)),
    # Product commands that hand out or register credentials (P-132).
    Danger(_CREDENTIALS, ("mag",), ("pair",)),
    Danger(_CREDENTIALS, ("mag",), ("claves crear",)),
    Danger(_CREDENTIALS, ("mag",), ("server",)),
    Danger(_CREDENTIALS, ("mag",), ("service start", "service restart")),
)

#: A download fed to something that runs what it reads.
_DOWNLOADERS = frozenset(
    {"curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod"}
)
_INTERPRETERS = frozenset(
    {"sh", "bash", "zsh", "dash", "ksh", "fish", "python", "python3", "py"}
    | {"node", "perl", "ruby", "php", "pwsh", "powershell"}
)
_EVALUATORS = frozenset({"iex", "invoke-expression"})

#: Global options of `git` that take the next word as their value.
_GIT_VALUED = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace"})


def _operands(program: str, words: Sequence[str]) -> list[str]:
    found: list[str] = []
    skip = False
    for word in words:
        if skip:
            skip = False
        elif program == "git" and word in _GIT_VALUED:
            skip = True
        elif not word.startswith("-"):
            found.append(word)
    return found


def _has(program: str, words: Sequence[str], spelling: str) -> bool:
    if spelling.startswith("="):
        return any(word.startswith(spelling[1:]) for word in words)
    if program in _POWERSHELL:
        return any(
            len(word) > 1 and spelling.startswith(word.lower().split(":")[0])
            for word in words
        )
    if spelling.startswith("/"):
        return any(word.startswith("/") and spelling in word.lower() for word in words)
    if len(spelling) == 2 and spelling.startswith("-"):
        return any(
            word.startswith("-") and not word.startswith("--") and spelling[1] in word
            for word in words
        )
    return spelling in words


def _matches(danger: Danger, program: str, words: Sequence[str]) -> bool:
    name = "mkfs" if program.startswith("mkfs.") else program
    if name not in danger.programs:
        return False
    if danger.verbs:
        operands = [word.lower() for word in _operands(program, words)]
        if not any(
            operands[: len(verb.split())] == verb.split() for verb in danger.verbs
        ):
            return False
    if any(_has(program, words, spelling) for spelling in danger.unless):
        return False
    return all(
        any(_has(program, words, spelling) for spelling in group)
        for group in danger.flags
    )


def _fed_to_an_interpreter(invocations: Sequence[Invocacion], command: str) -> bool:
    programs = [(i.programa or "").lower() for i in invocations]
    if not _DOWNLOADERS.intersection(programs):
        return False
    if _EVALUATORS.intersection(programs):
        return True
    piped = re.search(r"(?<!\|)\|(?!\|)", command) is not None
    for invocation, program in zip(invocations, programs, strict=True):
        if program not in _INTERPRETERS:
            continue
        words = [word.texto for word in invocation.palabras]
        reads_input = all(word.startswith("-") for word in words) or "-s" in words
        if piped and reads_input:
            return True
        if any("$(" in word or "<(" in word for word in words):
            return True
    return False


def dangerous(command: str) -> str | None:
    """What makes this command dangerous, or None."""
    invocations = analizar_guion(command).invocaciones
    for invocation in invocations:
        if invocation.programa is None:
            continue
        program = invocation.programa.lower()
        words = [word.texto for word in invocation.palabras]
        for danger in DANGERS:
            if _matches(danger, program, words):
                return danger.what
    if _fed_to_an_interpreter(invocations, command):
        return "a download piped to an interpreter"
    return None

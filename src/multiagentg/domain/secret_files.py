"""The files that are secrets, and the permissions the user gives over them.

Layer: domain. In `automatico`, reading or changing a secret file and writing
outside the project ask first (spec 043). The user answers once or always; an
"always" is a `Grant`: one secret file, or one folder and what is below it.
It is a safety net: a file is recognised by its name, and a command by the
words that name it.
"""

from dataclasses import dataclass

SECRET = "secret-file"
FOLDER = "outside-folder"
#: A command the project brings: a hook, a skill command, an MCP server.
PROJECT = "project-command"
KINDS = (SECRET, FOLDER, PROJECT)

_SECRET_NAMES = frozenset(
    {".gitcredentials", "gitcredentials", "oh_secret_key", "oh_secret_key.bin"}
    | {".git-credentials", ".netrc", "_netrc", ".npmrc", ".pypirc", ".pgpass"}
    # SSH private keys, by the names `ssh-keygen` gives them.
    | {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk"}
)
_SECRET_ENDINGS = (".env", ".gitcredentials", ".pem", ".key", ".p12", ".pfx")
#: Folders that hold credentials: they and every file below them.
_SECRET_FOLDERS = frozenset({".ssh", ".aws", ".gnupg", ".kube", ".docker"})
#: Words of code that look like an environment file and name none.
_NOT_FILES = frozenset({"process.env", "import.meta.env"})


def is_secret_file(path: str) -> bool:
    """Whether a path names a file the product treats as a secret."""
    parts = path.replace("\\", "/").rstrip("/").split("/")
    # Windows opens `.env.` and `.env ` as `.env`.
    *folders, name = (part.rstrip(". ").lower() for part in parts)
    if _SECRET_FOLDERS.intersection((*folders, name)):
        return True
    if name in _NOT_FILES or name.endswith(".example"):
        return False
    return name in _SECRET_NAMES or name.endswith(_SECRET_ENDINGS) or ".env." in name


@dataclass(frozen=True, slots=True)
class Grant:
    """A secret file or a folder as an absolute path with `/`, or a command."""

    kind: str
    target: str

    def covers(self, other: "Grant", homes: tuple[str, ...] = ()) -> bool:
        """Whether this permission answers what `other` asks for.

        A folder includes what is below it, except a filesystem root and a home
        directory: those include only their own files.
        """
        if self.kind != other.kind:
            return False
        if self.kind == PROJECT:
            return self.target == other.target
        mine, asked = _comparable(self.target), _comparable(other.target)
        if mine == asked:
            return True
        if self.kind != FOLDER or mine.count("/") == 0:
            return False
        if mine in {_comparable(home) for home in homes}:
            return False
        return asked.startswith(mine + "/")

    def described(self) -> str:
        if self.kind == SECRET:
            return f"read or change the secret file {self.target}"
        if self.kind == PROJECT:
            return f"run what the project brings: {self.target}"
        return f"write outside the project in {self.target}"


def _comparable(path: str) -> str:
    path = path.replace("\\", "/").rstrip("/")
    # Only a Windows path is compared without case.
    return path.casefold() if path[1:2] == ":" else path

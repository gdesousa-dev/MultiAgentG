"""Atajo sin instalar: `python scripts/loop_post_pr.py --pr 17 --extra ...`.

Vía c del loop post-PR. Sin lógica: arma el path y delega en
`multiagentg.presentation.cli.main(["loop-post-pr", ...])`.
"""

import sys
from pathlib import Path

if __name__ == "__main__":
    raiz = Path(__file__).resolve().parents[1]
    src = str(raiz / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from multiagentg.presentation.cli import main

    raise SystemExit(main(["loop-post-pr", *sys.argv[1:]]))

"""Keep what Windows PowerShell caches out of the checkout.

Some tests of this folder redirect `USERPROFILE`. Windows PowerShell then resolves
the default path of its module cache against the current folder, which is the
repository, and leaves the cache there.
"""

import pytest


@pytest.fixture(autouse=True)
def _module_cache_in_the_test_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("PSModuleAnalysisCachePath", str(tmp_path / "module-cache"))

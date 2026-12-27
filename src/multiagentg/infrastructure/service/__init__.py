"""The per-user background service: `mag service status/start/stop/restart` (D-1).

Layer: infrastructure. It launches the existing `mag server` detached from the
terminal and controls it afterwards without a stored credential: who the worker
is comes from the operating system (`process`), and what is kept on disk is one
record without secrets and two locks (`state`).
"""

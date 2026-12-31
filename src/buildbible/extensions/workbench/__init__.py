"""Workbench operations shipped with BuildBible, one module per workbench.

Each module calls ``buildbible.onboarding.jobs.register`` at import. The core imports
them only through ``jobs.load_operations``; nothing here is imported by the core itself.
"""

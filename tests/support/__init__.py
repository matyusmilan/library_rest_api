"""Reusable test infrastructure: API clients, test data builders and problem assertions.

Kept apart from conftest.py, which holds pytest fixtures only. Nothing here imports from
`app`, so the same code can drive a real server over HTTP later.
"""

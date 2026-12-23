"""Print infrastructure adapters.

Worker process selects CupsBackend / WindowsSpoolBackend via factory.
API process may use inventory only; pycups/pywin32 stay optional.
"""

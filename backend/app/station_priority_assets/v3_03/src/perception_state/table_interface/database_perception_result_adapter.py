from __future__ import annotations


class DatabasePerceptionResultAdapter:
    """Future platform database/cache reader boundary.

    The current runnable v3_03 package uses CsvPerceptionResultReader for local
    perceived_* CSV tables. This class intentionally does not pretend to be a
    live database connector.
    """

    def __init__(self, *args, **kwargs):
        raise NotImplementedError(
            "Real database/cache reading is not connected yet. "
            "Use CsvPerceptionResultReader for the local table-driven runtime."
        )

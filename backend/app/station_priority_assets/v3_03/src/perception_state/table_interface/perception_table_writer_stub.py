from __future__ import annotations

from .csv_perception_table_writer import CsvPerceptionTableWriter


class PerceptionTableWriterStub(CsvPerceptionTableWriter):
    """Compatibility alias for the local CSV writer.

    Real platform deployment can replace this with a database/cache writer that
    emits the same perceived_* schema.
    """


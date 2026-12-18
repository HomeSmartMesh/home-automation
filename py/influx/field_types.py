"""The one place that decides how a field is typed in InfluxDB.

InfluxDB fixes a field's type when the first value reaches a weekly shard and rejects any other
type until the next one. Every value therefore passes through the `influx_fields` table in
devices.yaml. Numbers are always floats, because JSON does not tell 21 from 21.0.
"""
import logging
import math

LOG = logging.getLogger(__name__)


class FieldTypes:
    def __init__(self, table):
        self.types = {name: kind for section in table.values() for name, kind in section.items()}
        unknown = set(self.types.values()) - {"float", "bool", "string"}
        if unknown:
            raise ValueError(f"Unknown InfluxDB field types in devices.yaml: {unknown}")
        self.payload = set(table["payload"])
        self.reported = set()

    def convert(self, name, value):
        """Return the value in its stored type, or None when it cannot be stored."""
        kind = self.types.get(name)
        if kind == "float" and type(value) in (int, float, str):
            try:
                value = float(value)
            except ValueError:
                value = math.nan
            if math.isfinite(value):
                return value
        elif (kind == "bool" and type(value) is bool) or (kind == "string" and type(value) is str):
            return value
        if (name, kind) not in self.reported:
            self.reported.add((name, kind))
            LOG.error("Field %s=%r not stored: %s", name, value, f"expected {kind}" if kind else
                      "add it to influx_fields in devices.yaml")
        return None

    def apply(self, fields):
        converted = {name: self.convert(name, value) for name, value in fields.items()}
        return {name: value for name, value in converted.items() if value is not None}

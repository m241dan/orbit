import sys

from orbit.protocol.schema import choose_schema_path, write_schema

write_schema(choose_schema_path(sys.argv))

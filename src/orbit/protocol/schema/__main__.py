"""Writes the protocol's schema to the path given as the one argument, or ``SCHEMA_PATH``; asked
for help or given anything else, prints its usage and writes nothing."""

import sys

from orbit.protocol.schema import choose_schema_path, write_schema

write_schema(choose_schema_path(sys.argv))

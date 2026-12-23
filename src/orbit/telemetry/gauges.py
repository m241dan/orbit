import logging
from collections.abc import Callable, Iterable

from opentelemetry.metrics import CallbackOptions, Meter, Observation

from orbit.tracing import Reading

logger = logging.getLogger(__name__)

Read = Callable[[], Iterable[Reading]]


class OtelGauges:
    def __init__(self, meter: Meter) -> None:
        self._meter = meter

    def register(self, name: str, unit: str, description: str, read: Read) -> None:
        self._meter.create_observable_gauge(
            name, callbacks=[_Observed(name, read)], unit=unit, description=description
        )


class _Observed:
    def __init__(self, name: str, read: Read) -> None:
        self._name = name
        self._read = read
        self._failing = False

    def __call__(self, options: CallbackOptions) -> list[Observation]:
        try:
            observations = [Observation(value, attributes) for value, attributes in self._read()]
        except Exception as error:
            if not self._failing:
                logger.warning("Couldn't read the gauge %s: %s", self._name, error)
            self._failing = True
            return []
        self._failing = False
        return observations

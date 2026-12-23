from dataclasses import dataclass

from orbit.agent.application.ports import Credentials, CredentialsUnreadable
from orbit.agent.domain.credentials import word_unset_because


@dataclass(frozen=True)
class LayeredCredentials:
    first: Credentials
    fallback: Credentials

    def __call__(self, name: str) -> str | None:
        """Raises :class:`CredentialsUnreadable` when ``first`` doesn't set ``name`` and
        ``fallback`` can't be read."""
        value = self.first(name)
        if value is not None:
            return value
        try:
            return self.fallback(name)
        except CredentialsUnreadable as exc:
            raise CredentialsUnreadable(word_unset_because(name, str(exc))) from None

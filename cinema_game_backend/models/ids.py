"""The ID of an actor or movie, as an opaque string.

IDs come from whichever data source a game uses: TMDb's are decimal strings
such as ``"287"``, Wikidata's are QIDs such as ``"Q35332"`` (ADR 0008). No code
parses one; IDs are compared only within one source.

Games stored before IDs were strings hold integers inside their ``moves`` and
``known_solution`` JSON, so an integer is accepted and turned into its decimal
string. Nothing else is coerced.
"""

from typing import Annotated, Any

from pydantic import BeforeValidator, StringConstraints


def _from_legacy_integer(value: Any) -> Any:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value


EntityId = Annotated[
    str,
    BeforeValidator(_from_legacy_integer),
    StringConstraints(min_length=1),
]

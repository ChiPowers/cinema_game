import pytest
from pydantic import BaseModel, ValidationError

from cinema_game_backend.models.ids import EntityId


class _Holder(BaseModel):
    id: EntityId


class _OptionalHolder(BaseModel):
    id: EntityId | None = None


class TestEntityId:
    def test_tmdb_id_as_string(self):
        assert _Holder(id="287").id == "287"

    def test_wikidata_id(self):
        assert _Holder(id="Q3454165").id == "Q3454165"

    def test_legacy_integer_becomes_its_decimal_string(self):
        """Games stored before string IDs hold integers in their JSON."""
        assert _Holder(id=287).id == "287"

    def test_serialises_as_string(self):
        assert _Holder(id=287).model_dump() == {"id": "287"}

    def test_rejects_empty_string(self):
        with pytest.raises(ValidationError):
            _Holder(id="")

    def test_rejects_bool(self):
        with pytest.raises(ValidationError):
            _Holder(id=True)

    def test_rejects_float(self):
        with pytest.raises(ValidationError):
            _Holder(id=287.0)

    def test_none_when_optional(self):
        assert _OptionalHolder(id=None).id is None

    def test_zero_is_not_no_id(self):
        """0 was the old 'no ID' marker; it is now just the string '0'."""
        assert _OptionalHolder(id=0).id == "0"

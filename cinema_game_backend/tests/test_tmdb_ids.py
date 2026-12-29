import pytest

from cinema_game_backend.sources.tmdb.ids import from_tmdb, to_tmdb


class TestToTmdb:
    def test_decimal_string(self):
        assert to_tmdb("287") == 287

    def test_none_stays_none(self):
        assert to_tmdb(None) is None

    def test_rejects_a_wikidata_id(self):
        """A QID reaching the TMDb client means the source is mixed up."""
        with pytest.raises(ValueError):
            to_tmdb("Q35332")


class TestFromTmdb:
    def test_integer(self):
        assert from_tmdb(287) == "287"

    def test_round_trip(self):
        assert to_tmdb(from_tmdb(17288)) == 17288

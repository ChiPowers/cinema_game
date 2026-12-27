from cinema_game_backend.tmdb_ids import from_tmdb, to_tmdb


class TestToTmdb:
    def test_an_id_is_the_tmdb_id(self):
        assert to_tmdb(287) == 287

    def test_none_stays_none(self):
        assert to_tmdb(None) is None


class TestFromTmdb:
    def test_a_tmdb_id_is_the_id(self):
        assert from_tmdb(287) == 287

    def test_round_trip(self):
        assert to_tmdb(from_tmdb(17288)) == 17288

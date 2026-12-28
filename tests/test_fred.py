"""Serie FRED: lettura dell'API e salto delle serie quando il server non risponde (27/12)."""
import json
import unittest
from unittest import mock

from src.collect import fred


class _Resp:
    def __init__(self, body: bytes):
        self.body = body

    def read(self):
        return self.body


class FredTest(unittest.TestCase):
    def setUp(self):
        fred._down = None

    def tearDown(self):
        fred._down = None

    def test_api_toglie_i_mancanti(self):
        body = json.dumps({"observations": [{"date": "2026-12-01", "value": "4.1"},
                                            {"date": "2026-12-02", "value": "."},
                                            {"date": "2026-12-03", "value": "4.2"}]}).encode()
        with mock.patch.object(fred, "_key", return_value="k"), \
                mock.patch("urllib.request.urlopen", return_value=_Resp(body)):
            s = fred.series("DFF")
        self.assertEqual(list(s.values), [4.1, 4.2])
        self.assertEqual(str(s.index[-1].date()), "2026-12-03")

    def test_server_giu_salta_le_altre_senza_aspettare(self):
        with mock.patch.object(fred, "_key", return_value="k"), \
                mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")) as op:
            for sid in ("DFF", "GS10", "UNRATE"):
                with self.assertRaises(fred.FredDown):
                    fred.series(sid)
        self.assertEqual(op.call_count, 1)          # solo il primo tentativo, poi le serie si saltano
        self.assertEqual(fred.is_down(), "TimeoutError")

    def test_errore_su_una_serie_non_ferma_le_altre(self):
        import urllib.error
        err = urllib.error.HTTPError("u", 400, "Bad Request", {}, None)
        ok = _Resp(json.dumps({"observations": [{"date": "2026-12-01", "value": "1"}]}).encode())
        with mock.patch.object(fred, "_key", return_value="k"), \
                mock.patch("urllib.request.urlopen", side_effect=[err, ok]):
            with self.assertRaises(urllib.error.HTTPError):
                fred.series("NONESISTE")
            self.assertEqual(len(fred.series("DFF")), 1)
        self.assertIsNone(fred.is_down())


if __name__ == "__main__":
    unittest.main()

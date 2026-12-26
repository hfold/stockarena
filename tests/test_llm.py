"""Test del modulo LLM senza rete: import (prende errori di sintassi), comportamento senza chiavi."""
import os
import unittest

from src import llm
from src.collect import verify_buyback_llm  # noqa: F401  (l'import stesso e' il test)


class TestSenzaChiavi(unittest.TestCase):
    def test_nessuna_chiave(self):
        saved_env = {p["key"]: os.environ.pop(p["key"], None) for p in llm.PROVIDERS}
        saved_file = llm.KEY_FILE
        llm.KEY_FILE = os.path.join(os.path.dirname(__file__), "file_inesistente.env")
        try:
            self.assertEqual(llm.available(), [])
            self.assertIsNone(llm.chat_json([{"role": "user", "content": "x"}], log=False))
            self.assertIn("nessuna chiave", llm.LAST_ERROR)
        finally:
            llm.KEY_FILE = saved_file
            for k, v in saved_env.items():
                if v is not None:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()

"""
test_web_json_valid.py — Tutti i JSON in web/ devono essere parsabili dal BROWSER.

Il bug (2026-10): buyback.json conteneva "pct_mktcap":NaN (un buyback senza market cap). NaN e
Infinity NON sono JSON validi: Python li scrive di default, ma JSON.parse del browser li RIFIUTA
con un errore -> un solo NaN nel file blocca TUTTO il render della pagina (box vuoti, nessun
messaggio). Qui controllo ogni JSON esportato con un parser STRICT (parse_constant che esplode su
NaN/Infinity, come fa il browser), cosi' un export che produce NaN diventa rosso subito.

Nessuna rete: legge i file gia' generati in web/.

Uso:  python -m unittest tests.test_web_json_valid -v
"""
import glob
import json
import os
import unittest

from src.paths import WEB_DIR


def _boom(x):
    raise ValueError(f"costante non-JSON ({x}): NaN/Infinity non sono JSON validi, il browser "
                     f"li rifiuta con JSON.parse e la pagina resta muta")


class TestWebJsonValid(unittest.TestCase):
    def test_tutti_i_json_sono_strict_valid(self):
        """Ogni .json in web/ (ricorsivo) deve parsare in modalita' STRICT: niente NaN/Infinity,
        come il JSON.parse del browser."""
        files = glob.glob(os.path.join(WEB_DIR, "**", "*.json"), recursive=True)
        self.assertGreater(len(files), 0, f"nessun JSON trovato in {WEB_DIR}")
        for p in files:
            with self.subTest(file=os.path.relpath(p, WEB_DIR)):
                with open(p, encoding="utf-8") as f:
                    txt = f.read()
                try:
                    # parse_constant scatta su NaN/Infinity/-Infinity (esattamente cio' che il
                    # browser rifiuta); una sintassi JSON rotta alza JSONDecodeError.
                    json.loads(txt, parse_constant=_boom)
                except (ValueError, json.JSONDecodeError) as e:
                    self.fail(f"{os.path.relpath(p, WEB_DIR)} non e' JSON valido per il browser: {e}")


if __name__ == "__main__":
    unittest.main()

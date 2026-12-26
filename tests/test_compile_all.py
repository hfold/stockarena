"""Ogni file di src/ deve compilare (18/11/2026): un errore di sintassi in run_daily.py (a capo vero dentro una
f-string) e' arrivato su GitHub e ha fermato il giro, perche' nessun test importava quel file."""
import glob
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestCompileAll(unittest.TestCase):
    def test_src_compila(self):
        files = glob.glob(os.path.join(ROOT, "src", "**", "*.py"), recursive=True)
        self.assertTrue(files)
        errori = []
        for f in files:
            try:
                compile(open(f, encoding="utf-8").read(), f, "exec")
            except SyntaxError as e:
                errori.append(f"{os.path.relpath(f, ROOT)}:{e.lineno}: {e.msg}")
        self.assertEqual(errori, [], "\n".join(errori))


if __name__ == "__main__":
    unittest.main()

import contextlib
import datetime as dt
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import respaldo as R  # noqa: E402


class Pruebas(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.db = self.d / "crm.db"
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("CREATE TABLE clientes (id INTEGER PRIMARY KEY, nombre TEXT)")
            c.executemany("INSERT INTO clientes (nombre) VALUES (?)", [("cliente %d" % i,) for i in range(500)])
            c.commit()
        (self.d / "robots/sub").mkdir(parents=True)
        (self.d / "robots/a.py").write_text("print('hola')")
        (self.d / "robots/sub/ñandú.txt").write_text("tildes en el nombre")
        (self.d / "robots/ruido.log").write_text("x" * 100)
        self.config = {"destino": str(self.d / "copias"), "sqlite": [str(self.db)], "carpetas": [str(self.d / "robots")], "excluir": ["*.log"]}

    def test_hace_y_comprueba(self):
        copia, n, _ = R.hacer(self.config)
        self.assertEqual(n, {"bases": 1, "filas": 500, "archivos": 2})
        self.assertEqual(copia.stat().st_mode & 0o777, 0o600)
        self.assertEqual(R.verificar(copia), n)

    def test_copia_la_base_mientras_otro_escribe(self):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("INSERT INTO clientes (nombre) VALUES ('sin confirmar')")
            _, n, _ = R.hacer(self.config)
            c.rollback()
        self.assertEqual(n["filas"], 500)

    def test_restaurar_deja_todo_igual_y_no_pisa(self):
        copia, _, _ = R.hacer(self.config)
        R.restaurar(copia, self.d / "vuelta")
        self.assertEqual((self.d / "vuelta/carpetas/0-robots/a.py").read_text(), "print('hola')")
        self.assertEqual(R.filas(self.d / "vuelta/bases/0-crm.db"), {"clientes": 500})
        self.assertRaises(R.NoSirve, R.restaurar, copia, self.d / "vuelta")

    def test_detecta_una_copia_danada(self):
        copia, _, _ = R.hacer(self.config)
        b = bytearray(copia.read_bytes())
        b[len(b) // 2] ^= 0xFF
        copia.write_bytes(bytes(b))
        self.assertRaises(R.NoSirve, R.verificar, copia)
        copia.write_bytes(bytes(b[: len(b) // 3]))
        self.assertRaises(R.NoSirve, R.verificar, copia)

    def test_una_base_que_no_existe_no_pasa_por_vacia(self):
        self.config["sqlite"].append(str(self.d / "otra.db"))
        self.assertRaises(R.NoSirve, R.hacer, self.config)
        self.assertEqual(list((self.d / "copias").iterdir()), [])
        self.assertFalse((self.d / "otra.db").exists())

    def test_rotacion(self):
        c = self.d / "r"
        c.mkdir()
        hoy = dt.date(2026, 12, 23)
        for i in range(60):
            (c / f"respaldo-{hoy - dt.timedelta(days=i):%Y%m%d}-030000.tar.gz").touch()
        (c / "otra-cosa.txt").touch()
        self.assertEqual(R.rotar(c, 7, 4), 51)
        quedan = sorted(p.name[9:17] for p in c.glob("respaldo-*"))
        self.assertEqual(quedan, ["20261206", "20261213", "20261217", "20261218", "20261219", "20261220", "20261221", "20261222", "20261223"])
        self.assertTrue((c / "otra-cosa.txt").exists())

    def test_consola(self):
        (self.d / "c.json").write_text(json.dumps(self.config))
        with contextlib.redirect_stdout(io.StringIO()) as s, contextlib.redirect_stderr(io.StringIO()) as e:
            self.assertEqual(R.main(["hacer", str(self.d / "c.json")]), 0)
            self.assertEqual(R.main(["verificar", str(self.d / "c.json")]), 1)
        self.assertIn("500 filas", s.getvalue())
        self.assertIn("NO SIRVE", e.getvalue())


if __name__ == "__main__":
    unittest.main()

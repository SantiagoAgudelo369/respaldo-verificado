#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Respaldo de bases SQLite y carpetas que solo dice "listo" después de haberlo restaurado. Solo librería estándar.

    respaldo.py hacer     config.json          copia, restaura en una carpeta temporal, compara y rota
    respaldo.py verificar copia.tar.gz         repite la comprobación de una copia vieja
    respaldo.py restaurar copia.tar.gz destino

config.json:
    {"destino": "/respaldos", "sqlite": ["/var/lib/crm/crm.db"], "carpetas": ["/srv/robots"],
     "excluir": ["__pycache__", "*.log"], "diarios": 7, "semanales": 4}

Una base SQLite en uso no se copia con cp: sale dañada o con datos a medias. Se usa la copia en caliente de la propia
SQLite. El manifiesto guarda la huella de cada archivo y las filas de cada tabla, y contra eso se compara lo restaurado.
"""
import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import sqlite3
import sys
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path

NOMBRE = re.compile(r"^respaldo-(\d{8})-(\d{6})\.tar\.gz$")


class NoSirve(Exception):
    """La copia no se puede usar para volver."""


def huella(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def filas(base):
    """Filas por tabla, después de comprobar que la base está sana."""
    with closing(sqlite3.connect(f"file:{base}?mode=ro", uri=True)) as db:
        estado = db.execute("PRAGMA integrity_check").fetchone()[0]
        if estado != "ok":
            raise NoSirve(f"{Path(base).name}: {estado}")
        tablas = [t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {t: db.execute('SELECT COUNT(*) FROM "%s"' % t.replace('"', '""')).fetchone()[0] for t in tablas}


def copiar_sqlite(origen, destino):
    if not Path(origen).is_file():              # connect() crearía una base vacía y el respaldo saldría "bien"
        raise NoSirve(f"no existe la base {origen}")
    with closing(sqlite3.connect(f"file:{origen}?mode=ro", uri=True, timeout=60)) as a, closing(sqlite3.connect(destino)) as b:
        a.backup(b)


def _archivos(carpeta, excluir):
    for base, dirs, nombres in os.walk(carpeta):
        dirs[:] = sorted(d for d in dirs if not any(fnmatch.fnmatch(d, x) for x in excluir))
        for n in sorted(nombres):
            r = Path(base, n)
            if r.is_file() and not r.is_symlink() and not any(fnmatch.fnmatch(n, x) for x in excluir):
                yield r


def hacer(config, ahora=None):
    ahora = ahora or dt.datetime.now()
    destino = Path(config["destino"])
    destino.mkdir(parents=True, exist_ok=True)
    final = destino / f"respaldo-{ahora:%Y%m%d-%H%M%S}.tar.gz"
    parcial = final.with_suffix(".parcial")
    manifiesto = {"hecho": ahora.isoformat(timespec="seconds"), "bases": {}, "archivos": {}}
    try:
        with tempfile.TemporaryDirectory() as t, tarfile.open(parcial, "w:gz", compresslevel=6) as tar:
            for i, base in enumerate(config.get("sqlite", [])):
                copia, dentro = Path(t, f"{i}.db"), f"bases/{i}-{Path(base).name}"
                copiar_sqlite(base, copia)
                manifiesto["bases"][dentro] = {"origen": str(base), "filas": filas(copia), "sha256": huella(copia)}
                tar.add(copia, dentro)
            for i, carpeta in enumerate(config.get("carpetas", [])):
                if not Path(carpeta).is_dir():
                    raise NoSirve(f"no existe la carpeta {carpeta}")
                for r in _archivos(carpeta, config.get("excluir", [])):
                    dentro, foto = f"carpetas/{i}-{Path(carpeta).name}/{r.relative_to(carpeta).as_posix()}", Path(t, "foto")
                    foto.write_bytes(r.read_bytes())            # la huella y lo guardado salen de la misma lectura
                    os.utime(foto, (r.stat().st_atime, r.stat().st_mtime))
                    foto.chmod(r.stat().st_mode & 0o777 | 0o600)
                    manifiesto["archivos"][dentro] = huella(foto)
                    tar.add(foto, dentro)
                    foto.unlink()
            m = Path(t, "manifiesto.json")
            m.write_text(json.dumps(manifiesto, ensure_ascii=False, indent=1), encoding="utf-8")
            tar.add(m, "manifiesto.json")
        parcial.chmod(0o600)
        resumen = verificar(parcial)
        os.replace(parcial, final)
    finally:
        parcial.unlink(missing_ok=True)
    return final, resumen, rotar(destino, config.get("diarios", 7), config.get("semanales", 4))


def _abrir(copia, carpeta):
    try:
        with tarfile.open(copia, "r:gz") as tar:
            tar.extractall(carpeta, filter="data")
        return json.loads(Path(carpeta, "manifiesto.json").read_text(encoding="utf-8"))
    except (tarfile.TarError, OSError, EOFError, ValueError) as e:
        raise NoSirve(f"no se pudo abrir: {e}") from e


def _comparar(m, carpeta):
    for dentro, b in m["bases"].items():
        r = Path(carpeta, dentro)
        if not r.is_file() or huella(r) != b["sha256"]:
            raise NoSirve(f"{dentro}: falta o cambió")
        if filas(r) != b["filas"]:
            raise NoSirve(f"{dentro}: no tiene las mismas filas")
    for dentro, h in m["archivos"].items():
        r = Path(carpeta, dentro)
        if not r.is_file() or huella(r) != h:
            raise NoSirve(f"{dentro}: falta o cambió")
    return {"bases": len(m["bases"]), "filas": sum(sum(b["filas"].values()) for b in m["bases"].values()), "archivos": len(m["archivos"])}


def verificar(copia):
    with tempfile.TemporaryDirectory() as t:
        return _comparar(_abrir(copia, t), t)


def restaurar(copia, destino):
    destino = Path(destino)
    if destino.exists() and any(destino.iterdir()):
        raise NoSirve(f"{destino} no está vacía; no se escribe encima")
    destino.mkdir(parents=True, exist_ok=True)
    return _comparar(_abrir(copia, destino), destino)


def rotar(destino, diarios, semanales):
    """Conserva la última copia de cada uno de los últimos días y de cada una de las últimas semanas."""
    copias = sorted((p for p in Path(destino).iterdir() if NOMBRE.match(p.name)), reverse=True)
    dias, semanas, quedan = set(), set(), set()
    for p in copias:
        f = dt.datetime.strptime(NOMBRE.match(p.name)[1], "%Y%m%d").date()
        if f not in dias and len(dias) < max(1, diarios):
            dias.add(f)
            quedan.add(p)
        s = f.isocalendar()[:2]
        if s not in semanas and len(semanas) < semanales:
            semanas.add(s)
            quedan.add(p)
    fuera = [p for p in copias if p not in quedan]
    for p in fuera:
        p.unlink()
    return len(fuera)


def main(argv=None):
    a = argparse.ArgumentParser(description="Respaldo que se restaura antes de decir que sirve")
    s = a.add_subparsers(dest="que", required=True)
    s.add_parser("hacer").add_argument("config")
    s.add_parser("verificar").add_argument("copia")
    r = s.add_parser("restaurar")
    r.add_argument("copia")
    r.add_argument("destino")
    o = a.parse_args(argv)
    try:
        if o.que == "hacer":
            copia, n, fuera = hacer(json.loads(Path(o.config).read_text(encoding="utf-8")))
            print(f"{copia} restaurada y comparada: {n['bases']} bases, {n['filas']} filas, {n['archivos']} archivos. Copias viejas borradas: {fuera}")
        else:
            n = verificar(o.copia) if o.que == "verificar" else restaurar(o.copia, o.destino)
            print(f"sirve: {n['bases']} bases, {n['filas']} filas, {n['archivos']} archivos")
    except (NoSirve, sqlite3.Error) as e:
        print(f"NO SIRVE: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

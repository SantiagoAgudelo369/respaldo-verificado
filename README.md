# respaldo-verificado

Respaldo de bases SQLite y carpetas que solo dice que sirve después de haberlo restaurado.

Un respaldo que nadie ha restaurado es una suposición. El día que reconstruí un servidor completo desde la copia descubrí que faltaban piezas que el respaldo reportaba bien todas las noches. Desde entonces la prueba de restaurar va dentro del mismo respaldo.

```bash
python3 respaldo.py hacer config.json
python3 respaldo.py verificar /respaldos/respaldo-20261223-030000.tar.gz
python3 respaldo.py restaurar /respaldos/respaldo-20261223-030000.tar.gz ./vuelta
```

```json
{
  "destino": "/respaldos",
  "sqlite": ["/var/lib/crm/crm.db"],
  "carpetas": ["/srv/robots"],
  "excluir": ["__pycache__", "*.log"],
  "diarios": 7,
  "semanales": 4
}
```

## Qué hace en cada corrida

1. Copia las bases en caliente con la función de respaldo de SQLite. Un `cp` de una base en uso sale dañado.
2. Guarda un manifiesto con la huella de cada archivo y cuántas filas tiene cada tabla.
3. Abre la copia en una carpeta temporal, revisa la integridad de cada base y compara todo contra el manifiesto.
4. Solo entonces le pone el nombre definitivo y borra las viejas que sobran.

Si una base de la lista no existe, falla. SQLite crea un archivo vacío cuando le piden abrir uno que no está, y así un respaldo puede salir perfecto con cero clientes adentro.

## Límites

La copia queda con permisos de solo el dueño y sin cifrar. Para sacarla del servidor conviene pasarla por `age` o `restic`. Los enlaces simbólicos no se copian.

## Pruebas

```bash
python3 -m unittest discover -s tests
```

Python 3.11 o más nuevo, sin instalar nada.

Lo escribo con Claude Code: yo defino qué tiene que pasar, lo pruebo y respondo por lo que publico. Licencia MIT.

*English: backs up SQLite databases and folders, then restores the archive to a temp dir and checks hashes, integrity and row counts before calling it good.*

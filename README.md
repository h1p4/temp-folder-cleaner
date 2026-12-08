# temp-folder-cleaner

Limpiador de carpetas temporales por línea de comandos: borra archivos viejos según reglas
de antigüedad, patrón de nombre y tamaño. Escrito en Python, **solo con la librería estándar**.

**Seguro por defecto:** si no pasas `--apply`, solo muestra lo que borraría (simulacro).

## Características

- Reglas por antigüedad (`--older-than` días), patrón glob (`--pattern`) y tamaño mínimo (`--min-size` KB).
- Varias reglas a la vez desde un archivo JSON.
- Exclusiones por archivo o carpeta (`--exclude`); las carpetas excluidas no se recorren.
- Opción para borrar subcarpetas que queden vacías (`--remove-empty-dirs`).
- No sigue enlaces simbólicos ni borra la carpeta raíz.
- Resumen final con número de archivos y espacio liberado.

## Instalación

Requiere Python 3.8 o superior. No hay dependencias.

```bash
git clone https://github.com/h1p4/temp-folder-cleaner.git
cd temp-folder-cleaner
python temp_cleaner.py --help
```

## Uso

```bash
# Simulacro: archivos de más de 7 días (valor por defecto)
python temp_cleaner.py /ruta/a/tmp

# Borrar de verdad los .tmp y .bak de más de 3 días
python temp_cleaner.py /ruta/a/tmp -p "*.tmp" -p "*.bak" -d 3 --apply

# Archivos de más de 30 días y más de 500 KB, excluyendo una carpeta
python temp_cleaner.py ~/Descargas -d 30 -s 500 -x "proyectos"

# Limpiar y borrar subcarpetas vacías, mostrando solo el resumen
python temp_cleaner.py C:\Temp\mi_app --remove-empty-dirs --apply -q
```

Ejemplo de salida:

```text
Se borraria: /ruta/a/tmp/cache/old.tmp (12.4 KB, 10.2 dias)
Se borraria: /ruta/a/tmp/build.log (1.3 MB, 45.0 dias)
2 archivo(s), 1.3 MB, 0 carpeta(s) vacia(s) [SIMULACRO: usa --apply para borrar]
```

### Archivo de reglas

Con `-c` puedes combinar varias reglas. Un archivo se borra si cumple **alguna** regla
(y dentro de una regla, **todas** sus condiciones). Mira [`rules.example.json`](rules.example.json):

```json
{
  "rules": [
    {"pattern": "*.tmp", "older_than_days": 3},
    {"pattern": "*.log", "older_than_days": 30},
    {"pattern": "*", "older_than_days": 90, "min_size_kb": 1024}
  ],
  "exclude": ["*.keep", "importante"],
  "remove_empty_dirs": true
}
```

```bash
python temp_cleaner.py /ruta/a/tmp -c rules.example.json          # simulacro
python temp_cleaner.py /ruta/a/tmp -c rules.example.json --apply  # borrar
```

Los `--exclude` de la línea de comandos se suman a los del archivo.

### Opciones

| Opción | Descripción |
|---|---|
| `-c, --config` | Archivo JSON con reglas |
| `-p, --pattern` | Patrón glob, repetible (por defecto `*`) |
| `-d, --older-than` | Antigüedad mínima en días (por defecto 7) |
| `-s, --min-size` | Tamaño mínimo en KB (por defecto 0) |
| `-x, --exclude` | Patrón o carpeta a excluir, repetible |
| `--remove-empty-dirs` | Borra subcarpetas que queden vacías |
| `--apply` | Borra de verdad (sin esto es un simulacro) |
| `-q, --quiet` | Solo muestra el resumen |

Códigos de salida: `0` correcto, `1` hubo errores al borrar algún archivo, `2` error de uso o configuración.

### Uso programado

Puedes ejecutarlo periódicamente con `cron` (Linux/macOS) o el Programador de tareas (Windows):

```cron
0 3 * * * python3 /opt/temp-folder-cleaner/temp_cleaner.py /var/tmp/mi_app -c /opt/rules.json --apply -q
```

## Tests

Los tests usan solo carpetas temporales, nunca tus archivos reales:

```bash
python -m unittest discover -s tests -v
```

## Licencia

[MIT](LICENSE) © 2026 h1p4

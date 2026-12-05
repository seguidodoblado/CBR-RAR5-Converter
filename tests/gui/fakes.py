"""Dobles de lo externo: el programa `rar` y los CBR de prueba."""
from pathlib import Path

from cbr_rar5_converter.detector import RAR4_SIGNATURE, RAR5_SIGNATURE

# Hace de `rar x …` (no extrae nada) y de `rar a … destino .` (escribe una cabecera RAR5). Si el
# origen contiene «ROTO», falla como un archivo dañado.
FAKE_RAR = f"""import sys
from pathlib import Path

if sys.argv[1] == "x":
    if b"ROTO" in Path(sys.argv[-2]).read_bytes():
        print("archivo dañado")
        sys.exit(3)
else:
    print("50%", flush=True)
    Path(sys.argv[-2]).write_bytes({RAR5_SIGNATURE + b"convertido"!r})
    print("100%")
"""


def cbr(folder: Path, name: str, content: bytes = RAR4_SIGNATURE + b"original") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(content)
    return path

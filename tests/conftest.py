import os

# Las pruebas comprueban los textos en español (el idioma fuente), vengan los .mo compilados o no:
# se fija antes de importar nada del paquete.
os.environ["LANGUAGE"] = "es"

# tests/gui solo se recoge dentro del entorno aislado que prepara test_gui.py: así un `pytest` normal
# nunca abre ventanas en el escritorio ni toca los datos del usuario.
collect_ignore = [] if os.environ.get("CBR_RAR5_CONVERTER_GUI") else ["gui"]

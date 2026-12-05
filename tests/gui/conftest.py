"""Andamiaje de las pruebas de interfaz. La primera parte vale para cualquier proyecto GTK 4; la segunda es la de
CBR RAR5 Converter: sus rutas, el programa `rar` (sustituido por uno falso) y el reinicio."""
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
import pytest
from fakes import FAKE_RAR
from gi.repository import GLib, Gtk

from cbr_rar5_converter import settings
from cbr_rar5_converter.ui.gui import create_application

# --- Genérico ----------------------------------------------------------------


def pump(condition=lambda: False, timeout: float = 15, what: str = ""):
    """Hace girar el bucle de GTK hasta que se cumpla `condition`."""
    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f"Se agotó el tiempo esperando: {what}")
        if not context.iteration(False):
            time.sleep(0.01)


def settle():
    """Espera a los hilos de trabajo y despacha lo que hayan dejado para la interfaz."""
    pump(lambda: threading.active_count() == 1, what="que terminen los hilos")
    context = GLib.MainContext.default()
    for _ in range(200):
        if not context.iteration(False):
            break


def descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


def texts(widget) -> list[str]:
    return [w.get_text() for w in descendants(widget) if isinstance(w, Gtk.Label)]


def button(widget, label: str):
    """El botón visible con ese texto (propio o de una etiqueta interior)."""
    found = [
        w for w in descendants(widget)
        if isinstance(w, Gtk.Button) and w.get_visible()
        and (w.get_label() == label or label in texts(w))
    ]
    assert len(found) == 1, f"botón «{label}»: {len(found)} coincidencias"
    return found[0]


def click(widget, label: str):
    target = button(widget, label)
    assert target.get_sensitive(), f"el botón «{label}» está desactivado"
    target.emit("clicked")


def visible_windows(excluding=()):
    return [w for w in Gtk.Window.list_toplevels() if w.get_visible() and w not in excluding]


def new_window(excluding):
    """Espera a la ventana (diálogo) que aparezca además de las de `excluding`."""
    pump(lambda: visible_windows(excluding), what="que aparezca un diálogo")
    found = visible_windows(excluding)
    assert len(found) == 1
    return found[0]


@pytest.fixture(autouse=True)
def no_silent_errors(monkeypatch, caplog):
    """Una excepción en un callback o un hilo hace fallar la prueba (GTK solo la imprime). También lo que la
    aplicación atrapa y registra: la prueba que provoque un error a propósito debe vaciarlo con `expected_log`."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda _type, error, _trace: errors.append(repr(error)))
    monkeypatch.setattr(threading, "excepthook", lambda args: errors.append(repr(args.exc_value)))
    monkeypatch.setattr(sys, "unraisablehook", lambda args: errors.append(repr(args.exc_value)))
    yield
    assert not errors
    logged = [r.getMessage() for r in caplog.get_records("call") if r.levelno >= logging.ERROR]
    assert not logged


@pytest.fixture
def expected_log(caplog):
    def check(*messages: str):
        assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == list(messages)
        caplog.get_records("call").clear()

    return check


@pytest.fixture(autouse=True)
def isolation(monkeypatch):
    """Comprueba el aislamiento que prepara test_gui.py y corta también los accesos desde Python."""
    assert os.environ.get("CBR_RAR5_CONVERTER_GUI") == "1"
    assert settings.SETTINGS_PATH.is_relative_to(os.environ["XDG_CONFIG_HOME"]), settings.SETTINGS_PATH
    assert Path(os.environ["XDG_CONFIG_HOME"]).parent == Path(os.environ["HOME"]).parent   # temporales
    assert [name for _, name in socket.if_nameindex()] == ["lo"], "el proceso tiene red"

    def refuse(*args, **_kwargs):
        raise AssertionError(f"las pruebas de interfaz no salen al exterior: {args}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(webbrowser, "open", refuse)


# --- CBR RAR5 Converter ------------------------------------------------------


@pytest.fixture(autouse=True)
def fake_rar(isolation, tmp_path, monkeypatch):
    """Pone delante en el PATH un `rar` falso y prohíbe lanzar cualquier otro programa (también el reinicio)."""
    folder = tmp_path / "bin"
    folder.mkdir()
    executable = folder / "rar"
    executable.write_text(f"#!{sys.executable}\n{FAKE_RAR}", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    assert Path(shutil.which("rar")) == executable
    real_popen = subprocess.Popen

    def only_fake_rar(command, *args, **kwargs):
        assert command[0] == "rar", f"las pruebas de interfaz no lanzan programas: {command}"
        return real_popen(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", only_fake_rar)


@pytest.fixture(autouse=True)
def clean_data(isolation):
    settings.SETTINGS_PATH.unlink(missing_ok=True)


@pytest.fixture(scope="session")
def app():
    application = create_application()
    assert application.register(None)
    return application


@pytest.fixture
def window(app):
    app.activate()
    settle()
    yield app.get_active_window()
    settle()
    for opened in visible_windows():
        opened.destroy()
    settle()

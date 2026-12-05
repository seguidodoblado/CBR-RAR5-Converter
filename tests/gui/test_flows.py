"""Flujos principales sobre la ventana real. No se ejecutan sueltos: los lanza tests/test_gui.py."""
import subprocess

import pytest
from conftest import button, click, descendants, new_window, pump, settle, texts, visible_windows
from fakes import RAR4_SIGNATURE, RAR5_SIGNATURE, cbr
from gi.repository import Gio, Gtk

from cbr_rar5_converter import settings


def rows(window) -> list[str]:
    return [window.list.get_string(i) for i in range(window.list.get_n_items())]


def choose(monkeypatch, method: str, result):
    """Sustituye el selector de archivos del sistema: responde en el acto con `result` (o lo lanza)."""
    def open_dialog(dialog, parent, _cancellable, callback):
        callback(dialog, None)

    def finish(_dialog, _result):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(Gtk.FileDialog, method, open_dialog)
    monkeypatch.setattr(Gtk.FileDialog, f"{method}_finish", finish)


def add_files(monkeypatch, window, *paths):
    files = Gio.ListStore.new(Gio.File)
    for path in paths:
        files.append(Gio.File.new_for_path(str(path)))
    choose(monkeypatch, "open_multiple", files)
    click(window, "Añadir archivos")
    settle()


def add_folder(monkeypatch, window, folder):
    choose(monkeypatch, "select_folder", Gio.File.new_for_path(str(folder)))
    click(window, "Añadir carpeta")
    settle()


def convert(window):
    click(window, "Preparar / iniciar")
    pump(lambda: not window.converting, what="que termine el lote")
    settle()


def open_from_menu(window, label: str):
    menu = next(w for w in descendants(window.get_titlebar()) if isinstance(w, Gtk.MenuButton))
    menu.popup()
    before = visible_windows()
    click(menu.get_popover(), label)
    return new_window(before)


# --- Arranque ----------------------------------------------------------------


def test_starts_empty(window, app):
    assert window.get_title() == "CBR RAR5 Converter"
    assert rows(window) == []
    assert button(window, "Preparar / iniciar").get_sensitive()
    app.activate()   # una segunda activación reutiliza la ventana
    settle()
    assert app.get_windows() == [window]


def test_start_without_files(window):
    click(window, "Preparar / iniciar")
    assert window.info.get_text() == "No hay archivos RAR4 preparados para convertir."
    assert not window.converting


# --- Añadir ------------------------------------------------------------------


def test_add_files_once(window, monkeypatch, tmp_path):
    old = cbr(tmp_path, "viejo.cbr")
    new = cbr(tmp_path, "nuevo.cbr", RAR5_SIGNATURE)
    add_files(monkeypatch, window, old, new)
    assert len(rows(window)) == 2
    assert window.info.get_text() == (
        "2 archivo(s) en la lista: 1 preparado(s), 1 omitido(s); 2 añadido(s) en esta selección.")
    add_files(monkeypatch, window, old)
    assert len(rows(window)) == 2


@pytest.mark.parametrize(("recursive", "count"), [(False, 1), (True, 2)])
def test_add_folder(window, monkeypatch, tmp_path, recursive, count):
    folder = tmp_path / "comics"
    cbr(folder, "uno.cbr")
    cbr(folder / "serie", "dos.cbr")
    cbr(folder / "Corregido", "ya.cbr")
    window.recursive.set_active(recursive)
    add_folder(monkeypatch, window, folder)
    assert len(rows(window)) == count


@pytest.mark.parametrize("label", ["Añadir archivos", "Añadir carpeta"])
def test_cancelled_selection(window, monkeypatch, label):
    method = "open_multiple" if label == "Añadir archivos" else "select_folder"
    choose(monkeypatch, method, RuntimeError("cancelado"))
    click(window, label)
    assert window.info.get_text() == "Selección cancelada o fallida: cancelado"
    assert rows(window) == []


# --- Conversión (hilo de trabajo) --------------------------------------------


def test_converts_without_touching_the_original(window, monkeypatch, tmp_path):
    source = cbr(tmp_path, "comic.cbr")
    add_files(monkeypatch, window, source)
    convert(window)
    assert (tmp_path / "Corregido" / "comic.cbr").read_bytes().startswith(RAR5_SIGNATURE)
    assert source.read_bytes() == RAR4_SIGNATURE + b"original"
    assert "Estado: Completado" in rows(window)[0]
    assert window.file_progress.get_fraction() == 1
    assert window.batch_progress.get_fraction() == 1
    assert window.info.get_text().endswith("Lote finalizado.")
    assert button(window, "Preparar / iniciar").get_sensitive()


def test_a_broken_file_does_not_stop_the_batch(window, monkeypatch, tmp_path):
    broken = cbr(tmp_path, "a-roto.cbr", RAR4_SIGNATURE + b"ROTO")
    good = cbr(tmp_path, "b-bueno.cbr")
    add_files(monkeypatch, window, broken, good)
    convert(window)
    assert "Estado: Error" in rows(window)[0]
    assert "Estado: Completado" in rows(window)[1]
    assert [p.name for p in (tmp_path / "Corregido").iterdir()] == ["b-bueno.cbr"]
    assert "1 con error" in window.info.get_text()


def test_existing_destination_is_not_overwritten(window, monkeypatch, tmp_path):
    existing = cbr(tmp_path / "Corregido", "comic.cbr", b"previo")
    add_files(monkeypatch, window, cbr(tmp_path, "comic.cbr"))
    convert(window)
    assert existing.read_bytes() == b"previo"
    assert "Estado: Error" in rows(window)[0]


@pytest.mark.xfail(strict=True, reason="Fallo conocido: _run_batch refresca la fila por la posición en el "
                   "lote de preparados, no en la lista, y pisa la de un archivo omitido anterior")
def test_rows_after_skipped_files_are_refreshed_in_place(window, monkeypatch, tmp_path):
    skipped = cbr(tmp_path, "a-nuevo.cbr", RAR5_SIGNATURE)
    ready = cbr(tmp_path, "b-viejo.cbr")
    add_files(monkeypatch, window, skipped, ready)
    convert(window)
    assert "a-nuevo.cbr" in rows(window)[0] and "Estado: Omitido" in rows(window)[0]
    assert "b-viejo.cbr" in rows(window)[1] and "Estado: Completado" in rows(window)[1]


# --- Preferencias y «Acerca de» ----------------------------------------------


def test_preferences_are_saved_and_the_app_restarts(window, app, monkeypatch):
    launched, quits = [], []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_kwargs: launched.append(command))
    monkeypatch.setattr(app, "quit", lambda: quits.append(True))
    preferences = open_from_menu(window, "Preferencias")
    preferences._language.set_selected(2)
    preferences._theme.set_selected(2)
    click(preferences, "Aplicar y reiniciar")
    assert settings.read_settings() == {"language": "en", "dark_mode": True}
    assert launched == [["/proc/self/exe", "-m", "cbr_rar5_converter"]] and quits == [True]


def test_preferences_cannot_restart_while_converting(window):
    window.converting = True
    preferences = open_from_menu(window, "Preferencias")
    assert not button(preferences, "Aplicar y reiniciar").get_sensitive()
    assert any("conversión en marcha" in text for text in texts(preferences))
    window.converting = False


def test_about_dialog(window):
    about = open_from_menu(window, "Acerca de CBR RAR5 Converter")
    assert isinstance(about, Gtk.AboutDialog)
    assert about.get_license_type() == Gtk.License.GPL_3_0
    about.destroy()

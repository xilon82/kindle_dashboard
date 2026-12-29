"""L'avviso di batteria e' un file che finisce su `eips`: formato e contenuto sono un contratto.

`eips` del K4 disegna solo immagini a 8 bit (`test_l.png` si, `test_1.png`/`test_p.png` rifiutate,
`test_rgb.png` deformata), e il framebuffer e' 600x800: un PNG con altre caratteristiche non
arriverebbe mai a schermo. Il test guarda anche che l'immagine non sia una pagina bianca, perche' un
avviso vuoto e' indistinguibile da un pannello che non si e' aggiornato.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from kindle import make_battery_panel


def _render(tmp_path: Path, kind: str = "battery") -> Image.Image:
    out = tmp_path / f"{kind}.png"
    assert make_battery_panel.main(["--kind", kind, "--out", str(out)]) == 0
    image = Image.open(out)
    image.load()
    return image


def test_the_warning_is_an_eight_bit_image_of_the_framebuffer(tmp_path: Path) -> None:
    image = _render(tmp_path)
    assert image.size == make_battery_panel.FRAMEBUFFER == (600, 800)
    # Modo "L" = 8 bit in scala di grigi: e' l'unico formato che `eips` disegna senza deformarlo.
    assert image.mode == "L"
    assert image.format == "PNG"


def test_the_warning_does_not_carry_a_generation_time() -> None:
    """L'avviso e' un file statico copiato al deploy: un'ora stampata dentro sarebbe quella del
    `deploy.ps1` (il 19/12) e resterebbe a schermo per giorni, dicendo «appena disegnata» quando non
    lo e'. L'ora utile e' quella del pannello, che arriva dal server.
    """

    source = Path(make_battery_panel.__file__).read_text(encoding="utf-8")
    assert "datetime" not in source
    assert "strftime" not in source


def test_the_warning_has_ink_and_is_not_a_blank_page(tmp_path: Path) -> None:
    image = _render(tmp_path).convert("L")
    black = image.histogram()[0]
    assert black > 1000, f"solo {black} pixel neri: l'avviso sarebbe quasi bianco"
    # Nemmeno un rettangolo pieno: il testo deve lasciare bianco (= 255) la maggior parte della tela.
    white = image.histogram()[255]
    assert white > image.width * image.height // 2


def test_the_stuck_panel_is_also_an_eight_bit_framebuffer_image(tmp_path: Path) -> None:
    """Il guardiano disegna questo file con lo stesso `eips` del pannello: stessi vincoli di
    formato, e non deve essere una pagina bianca — e' l'unica cosa che dice cosa fare quando il
    ciclo e' fermo (2026-12-29: senza, l'uscita e' stata il reset lungo).
    """
    image = _render(tmp_path, "stuck")
    assert image.size == make_battery_panel.FRAMEBUFFER == (600, 800)
    assert image.mode == "L"
    black = image.convert("L").histogram()[0]
    assert black > 1000, f"solo {black} pixel neri: l'avviso sarebbe quasi bianco"


def test_without_arguments_both_warnings_are_written(tmp_path: Path, monkeypatch) -> None:
    """`deploy.ps1` chiama il generatore senza argomenti: se ne uscisse un solo file, sul device
    mancherebbe l'altro avviso senza che il deploy lo dica.
    """
    battery = tmp_path / "battery-low.png"
    stuck = tmp_path / "cycle-stuck.png"
    monkeypatch.setitem(
        make_battery_panel.PANELS, "battery", (make_battery_panel.battery_panel, battery)
    )
    monkeypatch.setitem(make_battery_panel.PANELS, "stuck", (make_battery_panel.stuck_panel, stuck))
    assert make_battery_panel.main([]) == 0
    assert battery.is_file() and stuck.is_file()
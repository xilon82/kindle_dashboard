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


def _render(tmp_path: Path) -> Image.Image:
    out = tmp_path / "battery-low.png"
    assert make_battery_panel.main(["--out", str(out)]) == 0
    image = Image.open(out)
    image.load()
    return image


def test_the_warning_is_an_eight_bit_image_of_the_framebuffer(tmp_path: Path) -> None:
    image = _render(tmp_path)
    assert image.size == make_battery_panel.FRAMEBUFFER == (600, 800)
    # Modo "L" = 8 bit in scala di grigi: e' l'unico formato che `eips` disegna senza deformarlo.
    assert image.mode == "L"
    assert image.format == "PNG"


def test_the_warning_has_ink_and_is_not_a_blank_page(tmp_path: Path) -> None:
    image = _render(tmp_path).convert("L")
    black = image.histogram()[0]
    assert black > 1000, f"solo {black} pixel neri: l'avviso sarebbe quasi bianco"
    # Nemmeno un rettangolo pieno: il testo deve lasciare bianco (= 255) la maggior parte della tela.
    white = image.histogram()[255]
    assert white > image.width * image.height // 2
"""Genera l'avviso "batteria scarica" che il ciclo disegna sul Kindle a batteria critica.

Perché un PNG e non un testo: sul K4 l'unico modo di scrivere sullo schermo *verificato* è
`eips -f -g` con un'immagine a 8 bit, mentre le opzioni di testo di `eips` non sono mai state
provate su questo firmware (regola 25: niente opzioni inventate). Il file si genera qui con gli
stessi TTF del pannello (`kindle_dashboard.render.fonts`) e `deploy.ps1` lo copia accanto allo
script; il ciclo lo disegna al posto del pannello finché la batteria resta sotto la soglia.

    python kindle/make_battery_panel.py                    # scrive battery-low.png nell'estensione
    python kindle/make_battery_panel.py --out C:/tmp/x.png

La tela è 600x800 come il framebuffer (invariante 5): `eips` non scala nulla, quindi il file deve
avere già la dimensione giusta.
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

from kindle_dashboard.render import fonts, layout

REPO_ROOT = Path(__file__).resolve().parent.parent
# L'immagine vive accanto allo script del device: `deploy.ps1` la rigenera e la copia, quindi non
# è un binario da mantenere nel repo (sta in .gitignore).
DEFAULT_OUT = REPO_ROOT / "kindle" / "extensions" / "dashboard" / "battery-low.png"
# La tela del framebuffer: la stessa di `[panel] width/height`, non una a caso.
FRAMEBUFFER = (600, 800)
MARGIN = 48
# Testo ASCII: un carattere accentato in più non aggiunge nulla qui e allarga il rischio del
# "quadratino" sul device (regola 19).
TITLE = "Batteria scarica"
SUBTITLE = "Attacca il caricatore"
DETAIL = "Il pannello riparte da solo appena la batteria torna sopra il 10%."


def _centered(draw: ImageDraw.ImageDraw, text: str, font: fonts.Font, top: int, width: int) -> None:
    """Disegna ``text`` centrato in orizzontale: l'avviso non ha colonne da misurare."""
    draw.text(((width - font.getlength(text)) / 2, top), text, font=font, fill=0)


def battery_icon(draw: ImageDraw.ImageDraw, center_x: int, top: int) -> int:
    """Batteria vuota con il punto esclamativo: restituisce il bordo inferiore disegnato.

    Il glifo è geometrico (rettangolo, polo, `!`) e non un'icona importata: sul device non arriva
    nessun asset e le primitive si vedono bene a 8 bit senza antialiasing.
    """
    width, height = 220, 180
    left = center_x - width // 2
    right = left + width
    bottom = top + height
    draw.rectangle((left, top, right, bottom), outline=0, width=10)
    # Polo positivo, sopra il corpo: senza, la sagoma sembra un rettangolo qualsiasi.
    draw.rectangle((center_x - 30, top - 24, center_x + 30, top), fill=0)
    # Punto esclamativo: punto e asta, disegnati a parte per controllarne lo spessore.
    bar_width = 18
    draw.rectangle(
        (center_x - bar_width // 2, top + 34, center_x + bar_width // 2, bottom - 74), fill=0
    )
    dot = 20
    draw.rectangle(
        (center_x - dot // 2, bottom - 54, center_x + dot // 2, bottom - 54 + dot), fill=0
    )
    return bottom


def battery_panel() -> Image.Image:
    """Avviso a tutta pagina: icona, titolo, istruzione e ora in cui è stato disegnato.

    L'ora in basso è la stessa leva della scheda di test: dice subito se l'immagine a schermo è
    quella appena disegnata o un pannello vecchio rimasto lì.
    """
    width, height = FRAMEBUFFER
    image = Image.new("L", FRAMEBUFFER, "white")
    draw = ImageDraw.Draw(image)

    icon_bottom = battery_icon(draw, width // 2, 170)
    title_font = fonts.load(56, bold=True)
    subtitle_font = fonts.load(36)
    detail_font = fonts.load(26)
    stamp_font = fonts.load(20)

    title_top = icon_bottom + 60
    _centered(draw, TITLE, title_font, title_top, width)
    _centered(draw, SUBTITLE, subtitle_font, title_top + 90, width)

    # Il dettaglio va a capo con lo stesso helper del pannello: nessuna seconda implementazione.
    detail_top = title_top + 160
    for index, line in enumerate(layout.wrap_text(DETAIL, detail_font, width - 2 * MARGIN, lines=2)):
        _centered(draw, line, detail_font, detail_top + index * 40, width)

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    draw.text(
        (width - MARGIN - stamp_font.getlength(stamp), height - MARGIN - 20),
        stamp,
        font=stamp_font,
        fill=0,
    )
    return image


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Genera l'avviso 'batteria scarica' per il Kindle (PNG 600x800, 8 bit)."
    )
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT, help=f"file di uscita ({DEFAULT_OUT})"
    )
    args = parser.parse_args(argv)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    # `optimize` non cambia il contenuto: il file finisce su una partizione da 4 GB via USB.
    battery_panel().save(args.out, format="PNG", optimize=True)
    print(f"{args.out} ({args.out.stat().st_size}B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
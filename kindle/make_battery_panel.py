"""Genera gli avvisi a tutta pagina che il Kindle mostra al posto del pannello.

Due immagini, una forma sola: un PNG e non un testo, perché sul K4 l'unico modo di scrivere sullo
schermo *verificato* è `eips -f -g` con un'immagine a 8 bit, mentre le opzioni di testo di `eips`
non sono mai state provate su questo firmware (regola 25: niente opzioni inventate). I file si
generano qui con gli stessi TTF del pannello (`kindle_dashboard.render.fonts`) e `deploy.ps1` li
copia accanto allo script.

    battery-low.png   batteria critica: la disegna il ciclo (`draw_battery_warning`)
    cycle-stuck.png   ciclo fermo: la disegna il guardiano quando il battito non arriva più

Il secondo esiste perché un ciclo morto non può disegnare il proprio avviso: ci vuole un secondo
processo, e il 2026-12-29 senza uno l'unica uscita è stato tenere premuto il pulsante 20 secondi.

    python kindle/make_battery_panel.py                    # scrive entrambi nell'estensione
    python kindle/make_battery_panel.py --kind stuck --out C:/tmp/x.png

La tela è 600x800 come il framebuffer (invariante 5): `eips` non scala nulla, quindi il file deve
avere già la dimensione giusta.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw

from kindle_dashboard.render import fonts, layout

REPO_ROOT = Path(__file__).resolve().parent.parent
# Le immagini vivono accanto allo script del device: `deploy.ps1` le rigenera e le copia, quindi non
# sono binari da mantenere nel repo (stanno in .gitignore).
DEFAULT_OUT = REPO_ROOT / "kindle" / "extensions" / "dashboard" / "battery-low.png"
DEFAULT_STUCK_OUT = REPO_ROOT / "kindle" / "extensions" / "dashboard" / "cycle-stuck.png"
# La tela del framebuffer: la stessa di `[panel] width/height`, non una a caso.
FRAMEBUFFER = (600, 800)
MARGIN = 48
# Testo ASCII: un carattere accentato in più non aggiunge nulla qui e allarga il rischio del
# "quadratino" sul device (regola 19).
TITLE = "Batteria scarica"
SUBTITLE = "Attacca il caricatore"
DETAIL = "Il pannello riparte da solo appena la batteria torna sopra il 10%."
TITLE_STUCK = "Pannello fermo"
SUBTITLE_STUCK = "Riavvia il Kindle"
# Tre righe: il testo è più lungo di quello della batteria e a 26 px su 504 px stanno ~38 caratteri
# per riga. Meglio accorciare qui che vedere un'ellissi sul device.
DETAIL_STUCK = (
    "Tieni premuto il tasto accensione per 20 secondi. "
    "Poi il pannello riparte da Dashboard, Avvia pannello."
)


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


def warning_triangle(draw: ImageDraw.ImageDraw, center_x: int, top: int) -> int:
    """Triangolo con il punto esclamativo: restituisce il bordo inferiore disegnato.

    Tre `line` invece di un `polygon` con contorno spesso: la larghezza del contorno di `polygon`
    esiste solo nelle Pillow recenti, e qui non serve rischiare. Geometria e non asset, come per la
    batteria: sul device non arriva nessuna icona.
    """
    width, height = 250, 210
    left = center_x - width // 2
    right = center_x + width // 2
    bottom = top + height
    draw.line((center_x, top, right, bottom), fill=0, width=12)
    draw.line((center_x, top, left, bottom), fill=0, width=12)
    draw.line((left, bottom, right, bottom), fill=0, width=12)
    bar_width = 18
    draw.rectangle(
        (center_x - bar_width // 2, top + 74, center_x + bar_width // 2, bottom - 78), fill=0
    )
    dot = 20
    draw.rectangle(
        (center_x - dot // 2, bottom - 56, center_x - dot // 2 + dot, bottom - 56 + dot), fill=0
    )
    return bottom


def _panel(
    icon: Callable[[ImageDraw.ImageDraw, int, int], int],
    title: str,
    subtitle: str,
    detail: str,
    lines: int,
) -> Image.Image:
    """Avviso a tutta pagina: icona, titolo e istruzione.

    L'immagine è **statica** e non porta un'ora: quella del `deploy` resterebbe a schermo per giorni
    e direbbe «appena disegnata» quando non lo è (il file era del 19/12 e a schermo il 22/12). L'ora
    che conta è quella del pannello, che arriva dal server.
    """
    width = FRAMEBUFFER[0]
    image = Image.new("L", FRAMEBUFFER, "white")
    draw = ImageDraw.Draw(image)

    icon_bottom = icon(draw, width // 2, 170)
    title_font = fonts.load(56, bold=True)
    subtitle_font = fonts.load(36)
    detail_font = fonts.load(26)

    title_top = icon_bottom + 60
    _centered(draw, title, title_font, title_top, width)
    _centered(draw, subtitle, subtitle_font, title_top + 90, width)

    # Il dettaglio va a capo con lo stesso helper del pannello: nessuna seconda implementazione.
    detail_top = title_top + 160
    wrapped = layout.wrap_text(detail, detail_font, width - 2 * MARGIN, lines=lines)
    for index, line in enumerate(wrapped):
        _centered(draw, line, detail_font, detail_top + index * 40, width)
    return image


def battery_panel() -> Image.Image:
    """Avviso di batteria critica: lo disegna il ciclo al posto del pannello."""
    return _panel(battery_icon, TITLE, SUBTITLE, DETAIL, lines=2)


def stuck_panel() -> Image.Image:
    """Avviso di ciclo fermo: lo disegna il guardiano quando il battito non arriva più."""
    return _panel(warning_triangle, TITLE_STUCK, SUBTITLE_STUCK, DETAIL_STUCK, lines=3)


# Una tabella sola per i due avvisi: il nome del file e il default di uscita non possono divergere
# da ciò che `deploy.ps1` copia e da ciò che il template cerca.
PANELS = {
    "battery": (battery_panel, DEFAULT_OUT),
    "stuck": (stuck_panel, DEFAULT_STUCK_OUT),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Genera gli avvisi a tutta pagina per il Kindle (PNG 600x800, 8 bit)."
    )
    parser.add_argument(
        "--kind",
        choices=sorted(PANELS),
        help="quale avviso generare (default: tutti e due)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="file di uscita (solo con --kind; default: quello dell'estensione)",
    )
    args = parser.parse_args(argv)
    if args.out and not args.kind:
        parser.error("--out richiede --kind: due avvisi non possono finire nello stesso file")

    for kind in [args.kind] if args.kind else sorted(PANELS):
        build, default_out = PANELS[kind]
        target = args.out if args.out else default_out
        target.parent.mkdir(parents=True, exist_ok=True)
        # `optimize` non cambia il contenuto: il file finisce su una partizione da 4 GB via USB.
        build().save(target, format="PNG", optimize=True)
        print(f"{target} ({target.stat().st_size}B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
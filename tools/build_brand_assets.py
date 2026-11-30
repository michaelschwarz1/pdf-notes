"""Erzeugt die Markenbilder der App (pdf_notes/assets/brand) aus den Capellio-SVGs.

Aufruf:  python tools/build_brand_assets.py [--marke ORDNER] [--werkzeuge ORDNER]

Gerendert wird mit resvg (node + @resvg/resvg-js, siehe design/werkzeuge im
musik-noten-verwaltung-Repo) in hoher Auflösung und danach mit Lanczos verkleinert,
damit der Farbverlauf der Notenlinien stimmt. Proportionen bleiben unverändert.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = Path(r"G:\work\mmschwarz\ai-work\musik-noten-verwaltung\design")
OUT = ROOT / "pdf_notes" / "assets" / "brand"

NODE_RENDER = """
const { Resvg } = require(process.argv[2] + '/node_modules/@resvg/resvg-js');
const fs = require('fs');
const svg = fs.readFileSync(process.argv[3], 'utf8');
const png = new Resvg(svg, { fitTo: { mode: 'width', value: parseInt(process.argv[5], 10) } }).render().asPng();
fs.writeFileSync(process.argv[4], png);
"""


def render(werkzeuge: Path, svg: Path, width: int, tmp: Path) -> Image.Image:
    script = tmp / "render.js"
    script.write_text(NODE_RENDER, encoding="utf-8")
    target = tmp / (svg.stem + ".png")
    subprocess.run(["node", str(script), str(werkzeuge), str(svg), str(target), str(width)], check=True)
    return Image.open(target).convert("RGBA")


def scaled(image: Image.Image, height: int) -> Image.Image:
    width = round(image.width * height / image.height)
    return image.resize((width, height), Image.LANCZOS)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--marke", type=Path, default=DEFAULT_BASE / "marke")
    parser.add_argument("--werkzeuge", type=Path, default=DEFAULT_BASE / "werkzeuge")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        dark = render(args.werkzeuge, args.marke / "capellio-logo-dunkel.svg", 1956, tmp)
        scaled(dark, 30).save(OUT / "logo-dunkel.png")  # Wortmarke für dunklen Grund (Kopfleiste)
        light = render(args.werkzeuge, args.marke / "capellio-logo-hell.svg", 1956, tmp)
        scaled(light, 40).save(OUT / "logo-hell.png")  # für hellen Grund (Über-Dialog)
        signet = render(args.werkzeuge, args.marke / "capellio-signet.svg", 1024, tmp)
        signet.resize((256, 256), Image.LANCZOS).save(OUT / "signet-256.png")
        signet.save(OUT / "signet.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    for path in sorted(OUT.iterdir()):
        print(path.name, Image.open(path).size)


if __name__ == "__main__":
    main()

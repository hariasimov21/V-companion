"""Generates per-character background images for the desktop app, locally on the GPU.

Usage (from the repo root; `make background` wraps it):
    tools/background/.venv/bin/python tools/background/generate_backgrounds.py akari
    tools/background/.venv/bin/python tools/background/generate_backgrounds.py akari --pick 2
    tools/background/.venv/bin/python tools/background/generate_backgrounds.py --export

Each character describes its place in characters/<id>/background.yaml (prompt, framing,
ambient effect). Generating writes candidates to characters/<id>/background-candidates/;
picking one copies it to characters/<id>/background.png and exports the app assets
(a WebP plus scene.json) to apps/desktop/src/renderer/src/scene/assets/<id>/, gitignored.

Model: Animagine XL 4.0 (SDXL, anime style like the avatars), fp16 on CUDA. It needs about
9 GB of free VRAM: close the app (Ollama's chat model and the voice) while generating.
"""

import argparse
import json
import random
import shutil
import sys
from pathlib import Path

import yaml
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
CHARACTERS = REPO_ROOT / "characters"
OUTPUT_ROOT = REPO_ROOT / "apps/desktop/src/renderer/src/scene/assets"
CONFIG_FILE = "background.yaml"
CANDIDATES_DIR = "background-candidates"
PICKED_FILE = "background.png"

MODEL = "cagliostrolab/animagine-xl-4.0"
# SDXL's native size closest to 16:9, then a second pass at 1.5x adds real detail
# (a plain upscale looks soft on a large screen).
BASE_SIZE = (1344, 768)
HIRES_SCALE = 1.5
STEPS = 28
HIRES_STEPS = 30
HIRES_STRENGTH = 0.35
GUIDANCE = 5.0
MIN_FREE_VRAM_GB = 9.0
QUALITY_TAGS = "masterpiece, high score, great score, absurdres"
NEGATIVE = (
    "1girl, 1boy, person, people, human, character, animal, face, "
    "lowres, bad anatomy, text, error, cropped, worst quality, low quality, low score, "
    "bad score, average score, signature, watermark, username, blurry, jpeg artifacts"
)
AMBIENCES = ("none", "motes", "magic", "rain", "glow")
MAX_EXPORT_WIDTH = 2560
WEBP_QUALITY = 86


def load_config(character_id: str) -> dict:
    path = CHARACTERS / character_id / CONFIG_FILE
    if not path.is_file():
        sys.exit(f"{path} not found: describe the place there first.")
    config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(config.get("prompt"), str) or not config["prompt"].strip():
        sys.exit(f"{path}: `prompt` is required.")
    focus = config.get("focus", {"x": 0.5, "y": 0.5})
    if not all(0 <= float(focus.get(axis, -1)) <= 1 for axis in ("x", "y")):
        sys.exit(f"{path}: `focus` needs x and y between 0 and 1.")
    if config.get("ambience", "none") not in AMBIENCES:
        sys.exit(f"{path}: `ambience` must be one of {', '.join(AMBIENCES)}.")
    return config


def build_pipelines():
    import torch
    from diffusers import (
        EulerAncestralDiscreteScheduler,
        StableDiffusionXLImg2ImgPipeline,
        StableDiffusionXLPipeline,
    )

    if not torch.cuda.is_available():
        sys.exit("CUDA is not available: this tool needs the NVIDIA GPU.")
    free, _total = torch.cuda.mem_get_info()
    if free / 2**30 < MIN_FREE_VRAM_GB:
        sys.exit(
            f"Only {free / 2**30:.1f} GB of VRAM free (need ~{MIN_FREE_VRAM_GB:.0f}). "
            "Close the app (make dev) so Ollama and the voice release the GPU, then retry."
        )
    print(f"Loading {MODEL} (fp16)…")
    base = StableDiffusionXLPipeline.from_pretrained(
        MODEL, dtype=torch.float16, use_safetensors=True
    )
    base.scheduler = EulerAncestralDiscreteScheduler.from_config(base.scheduler.config)
    base.to("cuda")
    base.vae.enable_tiling()  # the 2016x1152 decode would not fit otherwise
    # Built from the same modules: `from_pipe` copied the whole model (13 GB instead of 6.6),
    # and the second pass then spilled out of VRAM (minutes per image instead of seconds).
    hires = StableDiffusionXLImg2ImgPipeline(**base.components)
    return base, hires


def generate(character_id: str, count: int, base, hires) -> Path:
    import torch

    config = load_config(character_id)
    prompt = f"no humans, scenery, {config['prompt'].strip()}, {QUALITY_TAGS}"
    negative = f"{NEGATIVE}, {config['negative']}" if config.get("negative") else NEGATIVE
    folder = CHARACTERS / character_id / CANDIDATES_DIR
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.png"):
        old.unlink()
    seeds = []
    for n in range(1, count + 1):
        seed = random.randrange(2**31)
        seeds.append(seed)
        print(f"  {character_id} {n}/{count} (seed {seed})…")
        generator = torch.Generator("cuda").manual_seed(seed)
        image = base(
            prompt=prompt,
            negative_prompt=negative,
            width=BASE_SIZE[0],
            height=BASE_SIZE[1],
            num_inference_steps=STEPS,
            guidance_scale=GUIDANCE,
            generator=generator,
        ).images[0]
        size = (int(BASE_SIZE[0] * HIRES_SCALE), int(BASE_SIZE[1] * HIRES_SCALE))
        image = hires(
            prompt=prompt,
            negative_prompt=negative,
            image=image.resize(size, Image.LANCZOS),
            strength=HIRES_STRENGTH,
            num_inference_steps=HIRES_STEPS,
            guidance_scale=GUIDANCE,
            generator=generator,
        ).images[0]
        image.save(folder / f"{n}.png")
    (folder / "seeds.txt").write_text(
        "\n".join(f"{n}: {seed}" for n, seed in enumerate(seeds, 1)) + "\n", encoding="utf-8"
    )
    contact_sheet(folder, count)
    return folder


def contact_sheet(folder: Path, count: int) -> None:
    """All candidates side by side, numbered, to choose at a glance."""
    from PIL import ImageDraw

    thumbs = [Image.open(folder / f"{n}.png").convert("RGB") for n in range(1, count + 1)]
    width = 640
    height = round(thumbs[0].height * width / thumbs[0].width)
    columns = 2
    rows = (len(thumbs) + columns - 1) // columns
    sheet = Image.new("RGB", (width * columns, height * rows), "black")
    for i, thumb in enumerate(thumbs):
        x, y = (i % columns) * width, (i // columns) * height
        sheet.paste(thumb.resize((width, height), Image.LANCZOS), (x, y))
        ImageDraw.Draw(sheet).text((x + 12, y + 8), str(i + 1), fill="white", font_size=40)
    sheet.save(folder / "sheet.jpg", quality=88)


def pick(character_id: str, number: int) -> None:
    source = CHARACTERS / character_id / CANDIDATES_DIR / f"{number}.png"
    if not source.is_file():
        sys.exit(f"{source} not found: generate candidates first.")
    shutil.copyfile(source, CHARACTERS / character_id / PICKED_FILE)
    export(character_id)


def export(character_id: str) -> bool:
    """Writes the app assets from characters/<id>/background.png (if it exists)."""
    source = CHARACTERS / character_id / PICKED_FILE
    if not source.is_file():
        return False
    config = load_config(character_id)
    image = Image.open(source).convert("RGB")
    if image.width > MAX_EXPORT_WIDTH:
        height = round(image.height * MAX_EXPORT_WIDTH / image.width)
        image = image.resize((MAX_EXPORT_WIDTH, height), Image.LANCZOS)
    out = OUTPUT_ROOT / character_id
    out.mkdir(parents=True, exist_ok=True)
    image.save(out / "background.webp", quality=WEBP_QUALITY, method=6)
    focus = config.get("focus", {"x": 0.5, "y": 0.5})
    manifest = {
        "version": 1,
        "id": character_id,
        "background": "background.webp",
        "focus": {"x": float(focus["x"]), "y": float(focus["y"])},
        "ambience": config.get("ambience", "none"),
    }
    (out / "scene.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    size_kb = (out / "background.webp").stat().st_size // 1024
    print(f"  {character_id}: exported {image.width}x{image.height} ({size_kb} KB)")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("characters", nargs="*", help="character ids (default: all with a config)")
    parser.add_argument("--count", type=int, default=4, help="candidates per character")
    parser.add_argument("--pick", type=int, help="use this candidate as the background")
    parser.add_argument("--export", action="store_true", help="only re-export picked images")
    args = parser.parse_args()

    ids = args.characters or sorted(p.parent.name for p in CHARACTERS.glob(f"*/{CONFIG_FILE}"))
    if not ids:
        sys.exit(f"No characters/*/{CONFIG_FILE} found.")
    if args.export:
        for character_id in ids:
            if not export(character_id):
                print(f"  {character_id}: no {PICKED_FILE} yet")
        return
    if args.pick is not None:
        if len(ids) != 1:
            sys.exit("--pick needs exactly one character.")
        pick(ids[0], args.pick)
        return
    base, hires = build_pipelines()
    for character_id in ids:
        folder = generate(character_id, args.count, base, hires)
        print(f"  candidates in {folder.relative_to(REPO_ROOT)} (sheet.jpg to compare)")


if __name__ == "__main__":
    main()

"""Write the redesign's photo renditions from the PNG masters (m003 TASK-005, ARCH-006).

    python scripts/images/renditions.py --library <dir>  # write the renditions, the manifest and the index
    python scripts/images/renditions.py --index          # write only the client index, from the catalog
    python scripts/images/renditions.py --check          # verify them, write nothing; exit 1 on a problem

Reads the image library's catalog, `catalog.json` beside this script, and, for
the full write only, the PNG masters in the folder `--library` names. Writes AVIF
renditions at 480, 800 and 1200 px wide and WebP fallbacks at 480 and 800 px into
`web/src/lib/images/`, plus `manifest.json` (`{"images": [{"id", "sport", "category", "tags", "alt",
"decorative", "renditions": [{"file", "format", "width", "height"}]}]}`, `file` relative to the
manifest's folder; `check_ui_image_budget` reads `id`, `alt`, `decorative` and each rendition's `file` and
`width`, the photo selection reads the rest) and
`photos.json`, the compact index the app itself loads (m003 TASK-009, for ARCH-017's budget).

- **Quality.** Each rendition steps its quality down from a starting value until it fits
  its ceiling, with a margin under the guard's. At a quality floor it stops with an error,
  rather than ship a smeared photo.
- **Metadata.** None is embedded (SEC-006).
- **Masters.** They are not in the repository (WP26): the owner keeps them outside it, in the
  `traen-exports\\design-masters-2026-11-22` folder, with the casting script, the prompts and a
  README; a lost master is regenerated from its prompt. Every picture is fictional, black and white
  with one muted-orange item; a decorative one takes empty alt. Before
  anything is written or removed, every master the catalog lists is checked against the
  catalog's `sha256`; one missing or different stops the run. Nothing here copies a master into `web/`.
  `--index` and `--check` open no master.
- **Encoder builds.** A full write re-encodes every rendition, and another Pillow or libavif
  build writes other bytes: to drop a picture, remove its catalog and manifest entries and its
  files, then run `--index`.
- **Pillow.** Generating needs Pillow with AVIF support (the locked version's wheels have it). So does
  `--check`, which decodes each rendition to confirm its format, width and lack of metadata.
  `tests/traen/scripts/test_image_renditions.py` makes the Pillow-free half of the same checks in
  the gate.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: The catalog: the pictures the app can show (the masters themselves are not here; `--library`).
CATALOG = Path(__file__).resolve().with_name("catalog.json")
OUT = ROOT / "web" / "src" / "lib" / "images"
MANIFEST = OUT / "manifest.json"
#: What the client imports (photos.js): each image without its rendition list, which the
#: client reads from the built files' names instead. The full manifest is for the image
#: guard and the tests; importing it would put ~50 KB in every athlete's first load (ARCH-017).
INDEX = OUT / "photos.json"

WIDTHS = (480, 800, 1200)
#: The guard's ceilings (check_ui_image_budget), and the margins this script aims under.
GUARD_CEILING_800 = 120_000
GUARD_CEILING_ANY = 200_000
AIM_CEILING_800 = 115_000
AIM_CEILING_ANY = 195_000
#: (extension, Pillow format, starting quality, floor quality, encoder options, widths).
#: AVIF is what every current phone browser decodes (Safari since 16), so it carries all
#: three widths. WebP is the fallback for a browser without AVIF, and stops at 800 px:
#: at 1200 px a detailed photo (the pine path) only fits its ceiling below the quality floor.
#: WebP's floor is 42, not 45, for the portrait forest run: at 800 x 1200 px its fallback
#: needs q42 (110,874 bytes) to fit, and shows no smearing at that quality. The step-down
#: stops at the first quality that fits, so no other rendition moves.
FORMATS = (
    ("avif", "AVIF", 60, 30, {"speed": 6}, (480, 800, 1200)),
    ("webp", "WEBP", 78, 42, {"method": 6}, (480, 800)),
)
QUALITY_STEP = 4
#: The catalog's categories as the app's sports; `None` is a venue, a landscape or kit.
#: Yoga is a strength session's mobility work in the plan's vocabulary.
SPORT_BY_CATEGORY = {"running": "run", "cycling": "bike", "swimming": "swim", "strength": "strength",
                     "yoga": "strength"}


def sport_for(entry: dict) -> str | None:
    """The app sport an image shows, or None for a venue, landscape or kit photo."""
    if entry["category"] in SPORT_BY_CATEGORY:
        return SPORT_BY_CATEGORY[entry["category"]]
    stem = Path(entry["file"]).stem
    if entry["category"] == "preparation" and stem.startswith(("strength-", "recovery-")):
        return "strength"
    return None


def expected(catalog: dict) -> list[dict]:
    """The manifest entries the catalog calls for, rendition files named, sorted by id."""
    images = []
    for entry in catalog["images"]:
        stem = Path(entry["file"]).stem
        height_ratio = entry["height"] / entry["width"]
        images.append({
            "id": stem,
            "sport": sport_for(entry),
            "category": entry["category"],
            "tags": list(entry["tags"]),
            "alt": entry["alt"],
            "decorative": False,
            "renditions": [
                {"file": f"{stem}-{width}.{ext}", "format": ext, "width": width,
                 "height": round(width * height_ratio)}
                for width in WIDTHS for ext, *_, widths in FORMATS if width in widths
            ],
        })
    return sorted(images, key=lambda image: image["id"])


def client_index(images: list[dict]) -> dict:
    """The compact index photos.js imports: what selection needs, and the 800 px height."""
    return {
        "about": "The photo index the app loads (m003 ARCH-009, ARCH-017). Written by scripts/images/renditions.py "
                 "from the catalog; do not edit by hand.",
        "images": [
            {key: image[key] for key in ("id", "sport", "category", "tags", "alt", "decorative")}
            | {"h800": next(r["height"] for r in image["renditions"] if r["width"] == 800)}
            for image in images
        ],
    }


def write_index() -> int:
    """Write only the client index, from the catalog (no image is re-encoded)."""
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    INDEX.write_text(json.dumps(client_index(expected(catalog)), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {INDEX.relative_to(ROOT).as_posix()}")
    return 0


def _encode(image, pil_format: str, start: int, floor: int, options: dict, ceiling: int) -> tuple[bytes, int]:
    quality = start
    while True:
        buffer = io.BytesIO()
        image.save(buffer, pil_format, quality=quality, **options)
        data = buffer.getvalue()
        if len(data) <= ceiling:
            return data, quality
        quality -= QUALITY_STEP
        if quality < floor:
            raise SystemExit(f"cannot fit {pil_format} under {ceiling:,} bytes above quality {floor}")


#: What a full write says when it is not told where the masters are.
NO_LIBRARY = ("The PNG masters are not in the repository: they are in the owner's "
              "traen-exports\\design-masters-2026-11-22 folder; "
              "pass that folder with --library <dir>.")


def verified_masters(catalog: dict, library: Path | None) -> dict[str, Path]:
    """Each catalog image's master in `library`, by id, once its bytes match the catalog's
    `sha256`. Stops with one sentence when no library is given, or a master is missing or
    differs, so a full write never starts from an unverified picture."""
    if library is None:
        raise SystemExit(NO_LIBRARY)
    if not library.is_dir():
        raise SystemExit(f"--library {library} is not a folder. {NO_LIBRARY}")
    masters, found = {}, []
    for entry in catalog["images"]:
        path = library / entry["file"]
        if not path.is_file():
            found.append(f"{entry['file']} is missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            found.append(f"{entry['file']} does not match the catalog's sha256")
        else:
            masters[Path(entry["file"]).stem] = path
    if found:
        raise SystemExit(f"The masters in {library} are not the catalog's ({len(found)} of "
                         f"{len(catalog['images'])}): " + "; ".join(found))
    return masters


def write(library: Path | None) -> int:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    masters = verified_masters(catalog, library)
    from PIL import Image

    images = expected(catalog)
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = {r["file"] for image in images for r in image["renditions"]} | {MANIFEST.name, INDEX.name}
    for stale in OUT.iterdir():
        if stale.is_file() and stale.name not in wanted:
            stale.unlink()  # a rendition of an image the catalog no longer lists
    for image in images:
        with Image.open(masters[image["id"]]) as master:
            master = master.convert("RGB")
            for rendition in image["renditions"]:
                ext = rendition["format"]
                _, pil_format, start, floor, options, _widths = next(f for f in FORMATS if f[0] == ext)
                resized = master.resize((rendition["width"], rendition["height"]), Image.LANCZOS)
                resized.info = {}  # no ICC, EXIF or XMP carried over (SEC-006)
                ceiling = AIM_CEILING_800 if rendition["width"] == 800 else AIM_CEILING_ANY
                data, quality = _encode(resized, pil_format, start, floor, options, ceiling)
                (OUT / rendition["file"]).write_bytes(data)
                rendition["quality"] = quality
        print(f"{image['id']}: " + ", ".join(
            f"{r['width']}{r['format'][0]}q{r['quality']}" for r in image["renditions"]))
    MANIFEST.write_text(json.dumps({
        "about": "Photo renditions for the app (m003 ARCH-006). Written by scripts/images/renditions.py "
                 "from the design-direction image library; do not edit by hand.",
        "images": images,
    }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    INDEX.write_text(json.dumps(client_index(images), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    total = sum((OUT / r["file"]).stat().st_size for image in images for r in image["renditions"])
    print(f"{len(images)} images, {sum(len(i['renditions']) for i in images)} renditions, {total:,} bytes")
    return 0


def problems_without_decoding(root: Path = ROOT) -> list[str]:
    """What `--check` finds without Pillow: the manifest agrees with the catalog, every
    rendition exists within the guard's ceilings, and nothing else sits in the folder."""
    out = root / OUT.relative_to(ROOT)
    catalog = json.loads((root / CATALOG.relative_to(ROOT)).read_text(encoding="utf-8"))
    manifest_path = out / MANIFEST.name
    if not manifest_path.is_file():
        return [f"{manifest_path.relative_to(root).as_posix()} is missing — run scripts/images/renditions.py"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    found = []
    want = {image["id"]: image for image in expected(catalog)}
    have = {image["id"]: image for image in manifest.get("images", [])}
    for missing in sorted(want.keys() - have.keys()):
        found.append(f"{missing} is in the catalog but not the manifest")
    for extra in sorted(have.keys() - want.keys()):
        found.append(f"{extra} is in the manifest but not the catalog")
    listed = {MANIFEST.name, INDEX.name}
    index_path = out / INDEX.name
    index_rel = index_path.relative_to(root).as_posix()
    if not index_path.is_file():
        found.append(f"{index_rel} is missing — run scripts/images/renditions.py --index")
    elif json.loads(index_path.read_text(encoding="utf-8"))["images"] != client_index(list(want.values()))["images"]:
        found.append(f"{index_rel} disagrees with the catalog — run scripts/images/renditions.py --index")
    for image_id in sorted(want.keys() & have.keys()):
        w, h = want[image_id], have[image_id]
        for key in ("sport", "category", "tags", "alt", "decorative"):
            if w[key] != h.get(key):
                found.append(f"{image_id}: {key} is {h.get(key)!r}, the catalog says {w[key]!r}")
        if [(r["file"], r["width"]) for r in w["renditions"]] != [(r.get("file"), r.get("width")) for r in
                                                               h.get("renditions", [])]:
            found.append(f"{image_id}: its renditions are not the {len(w['renditions'])} the script writes")
            continue
        for rendition in h["renditions"]:
            listed.add(rendition["file"])
            path = out / rendition["file"]
            if not path.is_file():
                found.append(f"{rendition['file']} is missing")
                continue
            ceiling = GUARD_CEILING_800 if rendition["width"] == 800 else GUARD_CEILING_ANY
            if path.stat().st_size > ceiling:
                found.append(f"{rendition['file']} is {path.stat().st_size:,} bytes, over {ceiling:,}")
    for stray in sorted(p.name for p in out.iterdir() if p.is_file() and p.name not in listed):
        found.append(f"{stray} is in {out.relative_to(root).as_posix()} but not the manifest")
    return found


def check() -> int:
    from PIL import Image

    found = problems_without_decoding()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"images": []}
    for image in manifest["images"]:
        for rendition in image.get("renditions", []):
            path = OUT / rendition["file"]
            if not path.is_file():
                continue
            with Image.open(path) as decoded:
                if decoded.format.lower() != rendition["format"] or decoded.width != rendition["width"]:
                    found.append(f"{rendition['file']} decodes as {decoded.format} {decoded.width} px")
                if any(decoded.info.get(key) for key in ("exif", "xmp", "XML:com.adobe.xmp", "icc_profile")):
                    found.append(f"{rendition['file']} carries embedded metadata (SEC-006)")
    for problem in found:
        print(f"  - {problem}")
    print("renditions: OK" if not found else f"renditions: {len(found)} problem(s)")
    return 1 if found else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="verify the renditions and manifest; write nothing")
    parser.add_argument("--index", action="store_true", help="write only the client index (photos.json)")
    parser.add_argument("--library", type=Path, metavar="DIR",
                        help="the folder holding the PNG masters (needed only for the full write)")
    args = parser.parse_args(argv)
    return check() if args.check else write_index() if args.index else write(args.library)


if __name__ == "__main__":
    sys.exit(main())

"""Build an evaluation manifest from a folder of class sub-folders.

Works with the PlantDoc layout (``<root>/<Class Name>/*.jpg``) and any dataset
organized the same way. A folder of non-plant photos can be added to measure
the plant gate.

Usage (from the backend folder):

    python -m evaluation.build_manifest \
        --images path/to/PlantDoc-Dataset/test \
        --non-plant path/to/non_plant_photos \
        --per-class 10 --out data/eval/manifest.csv
"""

from __future__ import annotations

import argparse
import csv
import os
import random
from pathlib import Path

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

# PlantDoc folder name -> (crop, label, aliases). Unlisted folders fall back to
# crop = first word of the folder name and label = the folder name itself.
PLANTDOC_CLASSES: dict[str, tuple[str, str, list[str]]] = {
    "Apple Scab Leaf": ("Apple", "Apple scab", ["scab"]),
    "Apple leaf": ("Apple", "Healthy", []),
    "Apple rust leaf": ("Apple", "Cedar apple rust", ["apple rust", "rust"]),
    "Bell_pepper leaf": ("Bell pepper", "Healthy", []),
    "Bell_pepper leaf spot": ("Bell pepper", "Bacterial spot", ["leaf spot"]),
    "Blueberry leaf": ("Blueberry", "Healthy", []),
    "Cherry leaf": ("Cherry", "Healthy", []),
    "Corn Gray leaf spot": ("Corn", "Gray leaf spot", ["cercospora leaf spot", "grey leaf spot"]),
    "Corn leaf blight": ("Corn", "Northern leaf blight", ["leaf blight", "turcicum"]),
    "Corn rust leaf": ("Corn", "Common rust", ["rust"]),
    "Peach leaf": ("Peach", "Healthy", []),
    "Potato leaf": ("Potato", "Healthy", []),
    "Potato leaf early blight": ("Potato", "Early blight", ["alternaria"]),
    "Potato leaf late blight": ("Potato", "Late blight", ["phytophthora"]),
    "Raspberry leaf": ("Raspberry", "Healthy", []),
    "Soyabean leaf": ("Soybean", "Healthy", []),
    "Soybean leaf": ("Soybean", "Healthy", []),
    "Squash Powdery mildew leaf": ("Squash", "Powdery mildew", []),
    "Strawberry leaf": ("Strawberry", "Healthy", []),
    "Tomato Early blight leaf": ("Tomato", "Early blight", ["alternaria"]),
    "Tomato Septoria leaf spot": ("Tomato", "Septoria leaf spot", ["septoria"]),
    "Tomato leaf": ("Tomato", "Healthy", []),
    "Tomato leaf bacterial spot": ("Tomato", "Bacterial spot", []),
    "Tomato leaf late blight": ("Tomato", "Late blight", ["phytophthora"]),
    "Tomato leaf mosaic virus": ("Tomato", "Mosaic virus", ["mosaic"]),
    "Tomato leaf yellow virus": ("Tomato", "Yellow leaf curl virus", ["yellow leaf curl", "tylcv"]),
    "Tomato mold leaf": ("Tomato", "Leaf mold", ["mold", "mould"]),
    "Tomato two spotted spider mites leaf": ("Tomato", "Spider mites", ["two spotted spider mite", "mites"]),
    "grape leaf": ("Grape", "Healthy", []),
    "grape leaf black rot": ("Grape", "Black rot", []),
}

FIELDNAMES = ["sample_id", "image_path", "crop", "label", "aliases", "is_plant", "notes", "lat", "lng"]


def list_images(folder: Path) -> list[Path]:
    return sorted(path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)


def build_rows(
    images_root: Path,
    out_path: Path,
    *,
    per_class: int,
    non_plant_dir: Path | None = None,
    non_plant_count: int | None = None,
    seed: int = 42,
) -> list[dict[str, str]]:
    rng = random.Random(seed)
    rows: list[dict[str, str]] = []

    for class_dir in sorted(path for path in images_root.iterdir() if path.is_dir()):
        crop, label, aliases = PLANTDOC_CLASSES.get(
            class_dir.name, (class_dir.name.split()[0].replace("_", " ").title(), class_dir.name, [])
        )
        images = list_images(class_dir)
        rng.shuffle(images)
        for index, image in enumerate(sorted(images[:per_class])):
            rows.append(
                {
                    "sample_id": f"{_slug(class_dir.name)}_{index:03d}",
                    "image_path": _relative(image, out_path.parent),
                    "crop": crop,
                    "label": label,
                    "aliases": "|".join(aliases),
                    "is_plant": "1",
                    "notes": "",
                    "lat": "",
                    "lng": "",
                }
            )

    if non_plant_dir is not None:
        images = list_images(non_plant_dir)
        rng.shuffle(images)
        if non_plant_count is not None:
            images = images[:non_plant_count]
        for index, image in enumerate(sorted(images)):
            rows.append(
                {
                    "sample_id": f"non_plant_{index:03d}",
                    "image_path": _relative(image, out_path.parent),
                    "crop": "",
                    "label": "Not a plant",
                    "aliases": "",
                    "is_plant": "0",
                    "notes": "",
                    "lat": "",
                    "lng": "",
                }
            )
    return rows


def write_manifest(rows: list[dict[str, str]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


def _relative(path: Path, start: Path) -> str:
    return Path(os.path.relpath(path.resolve(), start.resolve())).as_posix()


def _slug(text: str) -> str:
    return "_".join(text.lower().replace("_", " ").split())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--images", required=True, type=Path, help="Folder with one sub-folder per class")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--per-class", type=int, default=10)
    parser.add_argument("--non-plant", type=Path, default=None, help="Folder of non-plant photos")
    parser.add_argument("--non-plant-count", type=int, default=None)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    rows = build_rows(
        args.images,
        args.out,
        per_class=args.per_class,
        non_plant_dir=args.non_plant,
        non_plant_count=args.non_plant_count,
        seed=args.seed,
    )
    write_manifest(rows, args.out)
    print(f"Wrote {len(rows)} rows to {args.out}")


if __name__ == "__main__":
    main()

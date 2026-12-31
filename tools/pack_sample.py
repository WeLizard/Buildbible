"""Make a sample project of BuildBible out of a live one: python tools/pack_sample.py PRODUCT COMPANION ID --title … --about …

The result is ``src/buildbible/samples/<ID>``; how a copy of it is put in place — ``onboarding/sample_projects.py``.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from buildbible.onboarding import sample_projects  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("product", type=Path)
    parser.add_argument("companion", type=Path)
    parser.add_argument("id")
    parser.add_argument("--title", required=True, help="how the project is called in the list")
    parser.add_argument("--about", required=True, help="one sentence for the page where it is offered")
    parser.add_argument("--state", type=Path, help="data folder of the Studio the project lives in: marks and ratings are kept there")
    parser.add_argument("--days", type=int, default=0, help="spread the work over so many days")
    args = parser.parse_args()
    target = sample_projects.SAMPLES / args.id
    told = sample_projects.pack(args.product, args.companion, target, title=args.title, about=args.about, state_dir=args.state, days=args.days)
    print({k: v for k, v in told.items() if k != "files"})
    sizes = sorted(((f.stat().st_size, f.relative_to(target).as_posix()) for f in target.rglob("*") if f.is_file()), reverse=True)
    print(f"{len(sizes)} files, {sum(s for s, _ in sizes) / 1e6:.1f} MB; the largest:", *[f"{s / 1e6:6.2f}  {n}" for s, n in sizes[:12]], sep="\n")

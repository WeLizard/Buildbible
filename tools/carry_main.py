"""Move a shared checkout forward to a commit and leave the unfinished edits of others in it as they are.

    python tools/carry_main.py COMMIT [--repo FOLDER] [--dry-run]

Several people edit one checkout. ``git merge --ff-only`` refuses as soon as a file came in that somebody is still editing. Here every such
file is merged aside first: the commit it stands on, the new commit, the copy with the edits. Nothing in the checkout is touched before all of
them fit, so a refusal leaves everything as it was. Files are refused, never guessed: a clash of lines, a picture edited on both sides, a new file that lies there uncommitted.
"""
import argparse
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path


class Refused(Exception):
    pass


def git(repo: Path, *args, check=True) -> bytes:
    done = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True)
    if check and done.returncode:
        raise Refused(done.stderr.decode("utf-8", "replace").strip() or f"git {args[0]}: code {done.returncode}")
    return done.stdout


def names(repo: Path, *args) -> set:
    return {name for name in git(repo, *args, "-z").decode("utf-8").split("\0") if name}


def edits(repo: Path, files) -> Counter:
    """The lines somebody has added and removed, without where they stand: this must be the same before and after."""
    if not files:
        return Counter()
    lines = git(repo, "diff", "HEAD", "--", *sorted(files)).decode("utf-8", "replace").split("\n")
    return Counter(line.rstrip("\r") for line in lines if line[:1] in "+-" and line[:3] not in ("+++", "---"))


def merged(repo: Path, name: str, target: str) -> bytes:
    """The file of the new commit with the edits of this copy in it."""
    copy = repo / name
    if not copy.is_file():
        raise Refused(f"{name}: удалён в папке, а в новой версии изменён")
    if not git(repo, "ls-tree", target, "--", name):
        raise Refused(f"{name}: в новой версии удалён, а в папке правится")
    here = copy.read_bytes()
    base, ours = (git(repo, "show", f"{rev}:{name}") for rev in ("HEAD", target))
    if b"\0" in here or b"\0" in ours:
        raise Refused(f"{name}: не текст, а изменён и там и тут")
    crlf = b"\r\n" in here
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for part, data in (("ours", ours), ("base", base), ("theirs", here)):
            paths.append(Path(folder) / part)
            paths[-1].write_bytes(data.replace(b"\r\n", b"\n"))
        done = subprocess.run(["git", "merge-file", "-p", *map(str, paths)], capture_output=True)
    if done.returncode:
        raise Refused(f"{name}: одни и те же строки изменены и там и тут")
    return done.stdout.replace(b"\n", b"\r\n") if crlf else done.stdout


def carry(repo: Path, commit: str, dry: bool = False) -> dict:
    repo = Path(git(repo, "rev-parse", "--show-toplevel").decode("utf-8").strip())
    target = git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").decode().strip()
    if subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", target], cwd=repo, capture_output=True).returncode:
        raise Refused("В папке есть коммиты, которых нет в новой версии: сначала слейте их")
    if names(repo, "diff", "--cached", "--name-only"):
        raise Refused("В индексе лежат чьи-то файлы: кто-то как раз делает коммит")
    coming, edited = names(repo, "diff", "--name-only", "--no-renames", "HEAD", target), names(repo, "diff", "--name-only", "--no-renames", "HEAD")
    lying = sorted(coming & names(repo, "ls-files", "--others", "--exclude-standard"))
    if lying:
        raise Refused("Эти файлы лежат в папке незакоммиченными, а в новой версии они есть: " + ", ".join(lying))
    both = sorted(coming & edited)
    ready, clashes = {}, []
    for name in both:
        try:
            ready[name] = merged(repo, name, target)
        except Refused as no:
            clashes.append(str(no))
    if clashes:
        raise Refused("\n".join(clashes))
    told = {"from": git(repo, "rev-parse", "--short", "HEAD").decode().strip(), "to": target[:8], "came": len(coming), "both": both, "kept": len(edited)}
    if dry:
        return told
    before, was = edits(repo, edited), {name: (repo / name).read_bytes() for name in both}
    try:
        if both:
            git(repo, "checkout", "-q", "HEAD", "--", *both)
        git(repo, "merge", "-q", "--ff-only", target)
    except Refused:
        for name, data in was.items():
            (repo / name).write_bytes(data)
        raise
    for name, data in ready.items():
        (repo / name).write_bytes(data)
    after = edits(repo, edited)
    told["gone"], told["new"] = sorted((before - after).elements()), sorted((after - before).elements())
    return told


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("commit")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        told = carry(args.repo, args.commit, args.dry_run)
    except Refused as no:
        print(f"Папка не тронута.\n{no}", file=sys.stderr)
        return 1
    print(f"{'Перешла бы' if args.dry_run else 'Папка перешла'}: {told['from']} → {told['to']}, файлов пришло {told['came']}, с чужими правками {told['kept']}.")
    if told["both"]:
        print("Сведены вместе с правками: " + ", ".join(told["both"]))
    if told.get("gone") or told.get("new"):
        print("Незаконченные правки теперь выглядят иначе (часть могла уже войти в новую версию). Посмотрите:")
        print("\n".join(f"  было {line}" for line in told["gone"]) + "\n".join(f"\n  стало {line}" for line in told["new"]))
        return 2
    if not args.dry_run:
        print("Чужие незаконченные правки те же, что были.")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())

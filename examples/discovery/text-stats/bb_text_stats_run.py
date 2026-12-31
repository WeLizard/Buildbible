"""Read the pinned text input and produce a JSON report."""
import json


def run(inputs, params, out):
    with inputs["document"].open("rb") as source:
        raw = source.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("Text input exceeds 1 MiB")
    text = raw.decode("utf-8-sig")
    lines = text.splitlines()
    report = {"words": len(text.split()), "lines": len(lines) if params.count_blank_lines
              else sum(bool(line.strip()) for line in lines)}
    result = out / "stats.json"
    result.write_text(json.dumps(report), encoding="utf-8")
    return {"report": result}

def make_sheet(inputs, params, out):
    from PIL import Image
    from .media_workbench.keyframes import contact_sheet

    pictures = []
    for name in ("first", "second", "third", "fourth"):
        if name not in inputs:
            continue
        path = inputs[name]
        with Image.open(path, formats=["PNG"]) as image:
            width, height = image.size
            if width * height > 16_000_000 or height > width * 8:
                raise ValueError("PNG exceeds the pilot image limits")
            image.verify()
        pictures.append((path, path.stem))
    return {"sheet": contact_sheet(pictures, out / "sheet.png", params.columns)}

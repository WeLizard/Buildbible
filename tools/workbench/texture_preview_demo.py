"""Reproducible demo of the real local texture operation, not a mock screenshot.

Writes only synthetic fixtures and the actual operation's outputs to --out.
No model weights, owner assets, network, or master revisions are involved.
"""
import argparse
import io
import json
from pathlib import Path

from PIL import Image, ImageDraw
from buildbible.extensions.texture_workbench import render_preview


def png(image):
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    size = (256, 256)
    source = Image.new('RGBA', size, (26, 37, 54, 255))
    brush = ImageDraw.Draw(source)
    for y in range(0, 256, 16):
        for x in range(0, 256, 16):
            brush.rectangle((x, y, x + 15, y + 15), fill=(30 + x // 2, 45 + y // 2, 120, 255))
    brush.rectangle((76, 74, 180, 184), fill=(175, 80, 65, 255))
    brush.line((80, 90, 176, 170), fill=(15, 10, 20, 255), width=5)
    brush.line((85, 172, 174, 86), fill=(15, 10, 20, 255), width=5)
    alpha = Image.new('L', size, 0)
    ImageDraw.Draw(alpha).rounded_rectangle((4, 4, 251, 251), radius=24, fill=255)
    source.putalpha(alpha)
    mask = Image.new('L', size, 0)
    brush = ImageDraw.Draw(mask)
    brush.ellipse((68, 65, 190, 190), fill=96)
    brush.ellipse((78, 75, 180, 180), fill=255)
    patch = Image.new('RGBA', size, (40, 160, 200, 190))
    brush = ImageDraw.Draw(patch)
    for x in range(0, 256, 8):
        brush.line((x, 0, x, 255), fill=(20, 80, 120, 190), width=2)
    source_bytes, mask_bytes = png(source), png(mask)
    (args.out / 'source.png').write_bytes(source_bytes)
    (args.out / 'mask.png').write_bytes(mask_bytes)
    tiles, receipts = [('SOURCE', source), ('MASK', mask.convert('RGBA'))], []
    for name, options in [('fill', {'color': [45, 160, 210]}), ('patch', {}), ('blur', {'radius': 8})]:
        result = render_preview(source_bytes, mask_bytes, operation=name, parameters=options,
                                patch_png=png(patch) if name == 'patch' else None)
        (args.out / f'{name}.png').write_bytes(result.png)
        with Image.open(io.BytesIO(result.png)) as im:
            tiles.append((name.upper(), im.copy()))
        receipts.append(result.receipt)
    sheet = Image.new('RGB', (5 * 272 + 16, 308), (246, 247, 250))
    draw = ImageDraw.Draw(sheet)
    for i, (name, im) in enumerate(tiles):
        x = 16 + i * 272
        draw.text((x, 10), name, fill=(10, 22, 35))
        sheet.paste(im, (x, 38), im.getchannel('A'))
    sheet.save(args.out / 'comparison.png')
    (args.out / 'receipts.json').write_text(json.dumps(receipts, indent=2), encoding='utf-8')
    assert all(r['outside_mask_changed_pixels'] == 0 and r['alpha_preserved'] for r in receipts)
    print(json.dumps({'operations': len(receipts), 'outside_mask_changed_pixels': 0, 'alpha_preserved': True}))


if __name__ == '__main__':
    main()

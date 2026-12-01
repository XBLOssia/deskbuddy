"""Prepare compact, black-backed copies of the bundled prism artwork."""
from io import BytesIO
from itertools import accumulate
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / '.local' / 'image-tools'))
sys.path.insert(0, str(repo))
from PIL import Image, ImageChops
from deskbuddy.symbols import ROLES, TILE_SIZE, exhausted_frame_ms, sprite_path

chunks = ['#pragma once\n#include <stdint.h>\n']


def encode_frame(name, source, *, symbol=False, quality=92, subsampling=0, indexed=False):
    buffer = BytesIO()
    if symbol:
        source = source.convert('RGB')
        if indexed:
            source = source.quantize(colors=256, dither=Image.Dither.NONE)
        source.resize((208, 208), Image.Resampling.NEAREST).save(buffer, format='PNG', optimize=True)
    else:
        source = source.convert('RGBA')
        background = Image.new('RGBA', source.size, (0, 0, 0, 255))
        background.alpha_composite(source)
        background.convert('RGB').save(buffer, format='JPEG', quality=quality, subsampling=subsampling, optimize=True)
    values = [f'0x{byte:02x}' for byte in buffer.getvalue()]
    chunks.append(f'const uint8_t {name}[] PROGMEM = {{\n' +
                  ',\n'.join(','.join(values[i:i+20]) for i in range(0, len(values), 20)) + '\n};\n')
    return len(values)


pet = repo / 'assets' / 'pets' / 'diogenes' / 'skins'
for role in ('default', 'working', 'attention', 'done', 'name'):
    path = pet / f'{role}.png'
    with Image.open(path) as source:
        if source.size != (192, 208):
            raise ValueError(f'Unexpected dimensions in {path.name}')
        size = encode_frame(f'pet_{role}', source)
    print(f'{role}: {size} bytes')

# Use the same pixels as the desktop preview, scaled up without interpolation.
for role in ROLES:
    if role == 'exhausted':
        continue
    with Image.open(sprite_path(role)) as source:
        if source.size != (TILE_SIZE, TILE_SIZE):
            raise ValueError(f'Unexpected symbol dimensions: {role}')
        size = encode_frame(f'symbol_{role}', source, symbol=True)
    print(f'symbol_{role}: {size} bytes')

frame_ms = exhausted_frame_ms()
frame_count = len(frame_ms) + 1
frame_ends = ', '.join(map(str, accumulate(frame_ms)))
chunks.append(f'constexpr uint8_t USAGE_FRAME_COUNT = {frame_count};\n')
chunks.append(f'constexpr uint16_t USAGE_FRAME_ENDS[] = {{{frame_ends}}};\n')
chunks.append('struct UsageFrame { const uint8_t *data; size_t size; };\n')
# Use one complete pot for the first draw. Each animation step replaces the
# same rectangular part of the image, which keeps the sketch in its partition.
# Align the patch to JPEG MCU boundaries so its edge matches the full image.
patch = (48, 48, 192, 208)
chunks.append(f'constexpr uint8_t USAGE_PET_PATCH_X = {patch[0]}, USAGE_PET_PATCH_Y = {patch[1]};\n')
for kind, path, width, height in (
    ('pet', pet / 'exhausted.png', 192, 208),
    ('symbol', sprite_path('exhausted'), TILE_SIZE, TILE_SIZE),
):
    names = []
    encoded = {}
    with Image.open(path) as strip:
        if strip.size != (width * frame_count, height):
            raise ValueError(f'Unexpected dimensions for {kind} exhaustion animation')
        total = 0
        if kind == 'pet':
            empty_frame = 5
            base = strip.crop((width * empty_frame, 0, width * (empty_frame + 1), height))
            total += encode_frame('pet_exhausted_base', base, quality=87, subsampling=2)
        for frame in range(frame_count):
            name = f'{kind}_exhausted_{frame}'
            image = strip.crop((width * frame, 0, width * (frame + 1), height))
            pixels = image.tobytes()
            if pixels in encoded:
                names.append(encoded[pixels])
                continue
            if kind == 'pet':
                delta = ImageChops.difference(base, image).getbbox(alpha_only=False)
                if delta and (delta[0] < patch[0] or delta[1] < patch[1] or delta[2] > patch[2] or delta[3] > patch[3]):
                    raise ValueError(f'Frame {frame} changes the pot outside the animation patch.')
                total += encode_frame(name, image.crop(patch), quality=87, subsampling=2)
            else:
                total += encode_frame(name, image, symbol=True, indexed=True)
            encoded[pixels] = name
            names.append(name)
    chunks.append(f'const UsageFrame {kind}_exhausted[] = {{' +
                  ', '.join(f'{{{name}, sizeof({name})}}' for name in names) + '};\n')
    print(f'{kind} exhausted animation: {total} bytes')
(Path(__file__).resolve().parent / 'pet.h').write_text(''.join(chunks), encoding='utf-8')

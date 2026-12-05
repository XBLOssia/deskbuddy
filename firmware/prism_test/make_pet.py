"""Prepare compact, black-backed copies of the bundled prism artwork."""
from io import BytesIO
from itertools import accumulate
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / '.local' / 'image-tools'))
sys.path.insert(0, str(repo))
from PIL import Image, ImageChops, ImageDraw
from deskbuddy.connection_icons import icon_strokes
from deskbuddy.sprites import STATUS_LOOPS, SYMBOL_MOTION_FRAMES, SYMBOL_POSE_MS
from deskbuddy.symbols import (EXHAUSTED_ART, ROLES, SYMBOL_LOOP_ROLES, TILE_SIZE,
                               exhausted_frame_ms, motion_path, recovery_frame_ms, sprite_path)
from draw_low_usage import recolor_portrait

chunks = ['#pragma once\n#include <stdint.h>\n']

def encode_array(name, data):
    values = [f'0x{byte:02x}' for byte in data]
    chunks.append(f'const uint8_t {name}[] PROGMEM = {{\n' +
                  ',\n'.join(','.join(values[i:i+20]) for i in range(0, len(values), 20)) + '\n};\n')
    return len(values)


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
    return encode_array(name, buffer.getvalue())


def black_backed(source):
    background = Image.new('RGBA', source.size, '#000000')
    background.alpha_composite(source.convert('RGBA'))
    return background


def encode_repaint(name, previous, current):
    """Store the changed pigment as a compact transparent PNG over the base still."""
    base, red = black_backed(previous), black_backed(current)
    r, g, b = ImageChops.difference(base.convert('RGB'), red.convert('RGB')).split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda value: 255 if value else 0)
    x, y, right, bottom = mask.getbbox()
    transparent = Image.new('RGBA', red.size)
    overlay = Image.composite(red, transparent, mask).crop((x, y, right, bottom))
    palette = overlay.quantize(colors=96, dither=Image.Dither.NONE)
    buffer = BytesIO()
    palette.save(buffer, format='PNG', optimize=True)
    chunks.append(f'constexpr uint8_t {name}_x = {x}, {name}_y = {y};\n')
    return encode_array(name, buffer.getvalue())


pet = repo / 'assets' / 'pets' / 'diogenes' / 'skins'
for role in ('default', 'working', 'attention', 'done', 'name'):
    path = pet / f'{role}.png'
    with Image.open(path) as source:
        if source.size != (192, 208):
            raise ValueError(f'Unexpected dimensions in {path.name}')
        size = encode_frame(f'pet_{role}', source)
    print(f'{role}: {size} bytes')

for role, base_name in (('idle', 'default'), ('working', 'working')):
    with Image.open(pet / f'{base_name}.png') as previous:
        if role == 'idle':
            size = encode_repaint('pet_low_idle', previous, recolor_portrait(previous, role))
        else:
            with Image.open(pet / 'low_working.png') as current:
                size = encode_repaint('pet_low_working', previous, current)
    print(f'pet_low_{role}: {size} bytes')

# Use the same pixels as the desktop preview, scaled up without interpolation.
for role in ROLES:
    if role in EXHAUSTED_ART:
        continue
    with Image.open(sprite_path(role)) as source:
        if source.size != (TILE_SIZE, TILE_SIZE):
            raise ValueError(f'Unexpected symbol dimensions: {role}')
        size = encode_frame(f'symbol_{role}', source, symbol=True)
    print(f'symbol_{role}: {size} bytes')

chunks.append('struct ArtworkFrame { const uint8_t *data; size_t size; };\n')
chunks.append('enum StatusRole : uint8_t {' + ', '.join(f'{role.upper()}_ART' for role in STATUS_LOOPS) + '};\n')
chunks.append('struct StatusLoop { uint16_t rest, alternate; int8_t x, y; };\n')
chunks.append('constexpr StatusLoop status_loops[] = {' + ', '.join(
    '{' + ', '.join(map(str, motion)) + '}' for motion in STATUS_LOOPS.values()) + '};\n')
for name, images in (
    ('status_portraits', [f'pet_{"default" if role == "idle" else role}' for role in STATUS_LOOPS]),
    ('status_symbols', [f'symbol_{role}' for role in STATUS_LOOPS]),
    ('low_symbols', ['symbol_low_idle', 'symbol_low_working']),
):
    chunks.append(f'const ArtworkFrame {name}[] = {{' + ', '.join(
        f'{{{image}, sizeof({image})}}' for image in images) + '};\n')

chunks.append(f'constexpr uint8_t SYMBOL_MOTION_FRAMES = {SYMBOL_MOTION_FRAMES};\n')
chunks.append(f'constexpr uint16_t SYMBOL_POSE_MS = {SYMBOL_POSE_MS};\n')
chunks.append(f'constexpr uint8_t LOW_SYMBOL_MOTION = {SYMBOL_LOOP_ROLES.index("low_idle")};\n')
poses = []
with Image.open(motion_path()) as sheet:
    if sheet.size != (TILE_SIZE * SYMBOL_MOTION_FRAMES, TILE_SIZE * len(SYMBOL_LOOP_ROLES)):
        raise ValueError('Unexpected symbol motion sheet dimensions')
    for row, role in enumerate(SYMBOL_LOOP_ROLES):
        images = []
        for column in range(SYMBOL_MOTION_FRAMES):
            name = f'symbol_{role}_pose_{column + 1}'
            tile = sheet.crop((column * TILE_SIZE, row * TILE_SIZE, (column + 1) * TILE_SIZE, (row + 1) * TILE_SIZE))
            encode_frame(name, tile, symbol=True, indexed=True)
            images.append(f'{{{name}, sizeof({name})}}')
        poses.append('{' + ', '.join(images) + '}')
chunks.append('const ArtworkFrame symbol_poses[][SYMBOL_MOTION_FRAMES] = {' + ', '.join(poses) + '};\n')

for icon in ('network', 'service'):
    tile = Image.new('RGB', (208, 208), '#000000')
    draw = ImageDraw.Draw(tile)
    for points, width, color in icon_strokes(icon, '#000000'):
        coords = [(round(20.8 + 1.664 * x), round(20.8 + 1.664 * y)) for x, y in points]
        width = round(width * 1.664)
        draw.line(coords, fill=color, width=width, joint='curve')
        radius = width // 2
        for x, y in (coords[0], coords[-1]):
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
    buffer = BytesIO()
    tile.quantize(colors=4, dither=Image.Dither.NONE).save(buffer, format='PNG', optimize=True)
    encode_array(f'connection_{icon}', buffer.getvalue())

frame_ms = exhausted_frame_ms()
frame_count = len(frame_ms) + 1
chunks.append(f'constexpr uint8_t USAGE_FRAME_COUNT = {frame_count};\n')
for name, timings in (('USAGE_FRAME_ENDS', frame_ms), ('RECOVERY_FRAME_ENDS', recovery_frame_ms(frame_ms))):
    frame_ends = ', '.join(map(str, accumulate(timings)))
    chunks.append(f'constexpr uint16_t {name}[] = {{{frame_ends}}};\n')
chunks.append('struct UsageLayer { const uint8_t *data; size_t size; uint8_t x, y; };\n')
# The three pot treatments use the same transparent character and sign motion.
plates, layers, symbols = [], [], []
for index, role in enumerate(EXHAUSTED_ART):
    with Image.open(pet / f'{role}.png') as portraits:
        if portraits.size != (192 * frame_count, 208):
            raise ValueError(f'Unexpected portrait strip dimensions: {role}')
        name = f'usage_pot_{index}'
        encode_frame(name, portraits.crop((192 * 5, 0, 192 * 6, 208)), quality=87, subsampling=2)
        plates.append(f'{{{name}, sizeof({name})}}')
    with Image.open(sprite_path(role)) as tiles:
        if tiles.size != (TILE_SIZE * frame_count, TILE_SIZE):
            raise ValueError(f'Unexpected symbol strip dimensions: {role}')
        names, encoded = [], {}
        for frame in range(frame_count):
            cell = tiles.crop((TILE_SIZE * frame, 0, TILE_SIZE * (frame + 1), TILE_SIZE))
            pixels = cell.tobytes()
            if pixels not in encoded:
                name = f'usage_symbol_{index}_{frame}'
                encode_frame(name, cell, symbol=True, indexed=True)
                encoded[pixels] = name
            names.append(encoded[pixels])
        symbols.append('{' + ', '.join(f'{{{name}, sizeof({name})}}' for name in names) + '}')

with Image.open(pet / 'usage_motion.png') as motion:
    if motion.mode != 'RGBA' or motion.size != (192 * frame_count, 208):
        raise ValueError('Unexpected portrait motion strip dimensions')
    total = 0
    encoded = {}
    for frame in range(frame_count):
        layer = motion.crop((192 * frame, 0, 192 * (frame + 1), 208))
        bounds = layer.getbbox()
        if not bounds:
            layers.append('{nullptr, 0, 0, 0}')
            continue
        crop = layer.crop(bounds)
        pixels = (crop.size, crop.tobytes())
        if pixels not in encoded:
            name = f'usage_motion_{frame}'
            buffer = BytesIO()
            crop.quantize(colors=128, dither=Image.Dither.NONE).save(buffer, format='PNG', optimize=True)
            total += encode_array(name, buffer.getvalue())
            encoded[pixels] = name
        name = encoded[pixels]
        layers.append(f'{{{name}, sizeof({name}), {bounds[0]}, {bounds[1]}}}')
    print(f'Shared portrait motion: {total} bytes')
chunks.append('const ArtworkFrame usage_pots[] = {' + ', '.join(plates) + '};\n')
chunks.append('const UsageLayer usage_layers[] = {' + ', '.join(layers) + '};\n')
chunks.append('const ArtworkFrame usage_symbols[][USAGE_FRAME_COUNT] = {' + ', '.join(symbols) + '};\n')
(Path(__file__).resolve().parent / 'pet.h').write_text(''.join(chunks), encoding='utf-8')

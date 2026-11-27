"""Prepare compact, black-backed copies of the bundled prism artwork."""
from io import BytesIO
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / '.local' / 'image-tools'))
sys.path.insert(0, str(repo))
from PIL import Image
from deskbuddy.symbols import ROLES, TILE_SIZE, sprite_path

chunks = ['#pragma once\n#include <stdint.h>\n']
for role in ('default', 'working', 'attention', 'done', 'name'):
    path = repo / 'assets' / 'pets' / 'diogenes' / 'skins' / f'{role}.png'
    source = Image.open(path).convert('RGBA')
    if source.size != (192, 208):
        raise ValueError(f'Unexpected dimensions in {path.name}')
    background = Image.new('RGBA', source.size, (0, 0, 0, 255))
    background.alpha_composite(source)
    buffer = BytesIO()
    background.convert('RGB').save(buffer, format='JPEG', quality=92, subsampling=0, optimize=True)
    data = buffer.getvalue()
    values = [f'0x{byte:02x}' for byte in data]
    chunks.append(f'const uint8_t pet_{role}[] PROGMEM = {{\n' +
                  ',\n'.join(','.join(values[i:i+20]) for i in range(0, len(values), 20)) + '\n};\n')
    print(f'{role}: {len(data)} bytes')

# Use the same pixels as the desktop preview, scaled up without interpolation.
for role in ROLES:
    with Image.open(sprite_path(role)) as source:
        if source.size != (TILE_SIZE, TILE_SIZE):
            raise ValueError(f'Unexpected symbol dimensions: {role}')
        canvas = source.convert('RGB').resize((208, 208), Image.Resampling.NEAREST)
    buffer = BytesIO()
    canvas.save(buffer, format='PNG', optimize=True)
    values = [f'0x{byte:02x}' for byte in buffer.getvalue()]
    chunks.append(f'const uint8_t symbol_{role}[] PROGMEM = {{\n' +
                  ',\n'.join(','.join(values[i:i+20]) for i in range(0, len(values), 20)) + '\n};\n')
    print(f'symbol_{role}: {len(values)} bytes')
(Path(__file__).resolve().parent / 'pet.h').write_text(''.join(chunks), encoding='utf-8')

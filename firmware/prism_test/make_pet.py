import tkinter as tk
from pathlib import Path

repo = Path(__file__).resolve().parents[2]
root = tk.Tk()
root.withdraw()
image = tk.PhotoImage(file=str(repo / 'assets/pets/diogenes/skins/default.png'))
assert (image.width(), image.height()) == (192, 208)
values = []
for y in range(208):
    for x in range(192):
        r, g, b = (0, 0, 0) if image.transparency_get(x, y) else image.get(x, y)
        values.append(f'0x{((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3):04x}')
(Path(__file__).resolve().parent / 'pet.h').write_text(
    '#pragma once\n#include <stdint.h>\nconst uint16_t pet[] PROGMEM = {\n' +
    ',\n'.join(','.join(values[i:i+16]) for i in range(0, len(values), 16)) + '\n};\n', encoding='utf-8')
root.destroy()

"""A local library of copied pet artwork and a separate persistent selection."""

import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid

from .sprites import PetAppearance, PetSpriteSheet, ROLE_ROWS


class PetLibrary:
    def __init__(self, master, directory, bundled):
        self.master = master
        self.directory = Path(directory)
        self.bundled = Path(bundled)

    def entries(self):
        entries = {"robot": "Original robot"}
        if self.bundled.is_file():
            entries["diogenes"] = "Diogenes (included)"
        if self.directory.is_dir():
            for folder in sorted(self.directory.iterdir()):
                if not folder.is_dir() or folder.is_symlink() or not re.fullmatch(r"[0-9a-f]{32}", folder.name):
                    continue
                try:
                    data = json.loads((folder / "pet.json").read_text(encoding="utf-8"))
                    name = data["name"]
                    if not isinstance(name, str) or not name.strip() or len(name) > 80:
                        continue
                    entries[folder.name] = f"{name} · {folder.name[:6]}"
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        return entries

    def default(self):
        return "diogenes" if self.bundled.is_file() else "robot"

    def selected(self):
        path = self.directory / "selection.json"
        if not path.exists():
            return self.default()
        if path.stat().st_size > 4096:
            raise ValueError("Pet selection file is too large.")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1 or data.get("selected") not in self.entries():
            raise ValueError("The saved pet selection is unavailable or invalid.")
        return data["selected"]

    def load(self, key):
        if key == "robot":
            return None
        if key == "diogenes" and self.bundled.is_file():
            return PetAppearance(self.master, self.bundled)
        if key not in self.entries() or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise ValueError("Pet not found in the local library.")
        return PetAppearance(self.master, self.directory / key / "appearance.json")

    def select(self, key):
        pet = self.load(key)
        self.directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.directory, delete=False) as file:
            temporary = Path(file.name)
            try:
                json.dump({"version": 1, "selected": key}, file)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(self.directory / "selection.json")
        finally:
            temporary.unlink(missing_ok=True)
        return pet

    def import_pet(self, source, name):
        source = Path(source).expanduser().resolve()
        name = name.strip()
        if not name or len(name) > 80:
            raise ValueError("Enter a pet name of 1 to 80 characters.")
        exhausted_timing = []
        if source.suffix.lower() == ".json":
            if source.stat().st_size > 100_000:
                raise ValueError("Appearance manifest is too large.")
            data = json.loads(source.read_text(encoding="utf-8"))
            # Decode the exact source before copying anything into the library.
            appearance = PetAppearance(self.master, source)
            exhausted_timing = list(appearance.exhausted_frame_ms)
            base = source.parent / data["base_sheet"]
            skins = {role: source.parent / path for role, path in data.get("status_skins", {}).items()}
        elif source.suffix.lower() == ".png":
            PetSpriteSheet(self.master, source)
            base, skins = source, {}
        else:
            raise ValueError("Choose a PNG sprite sheet or appearance JSON file.")
        self.directory.mkdir(parents=True, exist_ok=True)
        key = uuid.uuid4().hex
        with tempfile.TemporaryDirectory(prefix=".import-", dir=self.directory) as temp:
            stage = Path(temp)
            shutil.copyfile(base, stage / "spritesheet.png")
            mapped = {}
            for role, path in skins.items():
                if role not in ROLE_ROWS:
                    raise ValueError("Unknown status skin.")
                mapped[role] = f"{role}.png"
                shutil.copyfile(path, stage / mapped[role])
            manifest = {"version": 1, "base_sheet": "spritesheet.png", "status_skins": mapped}
            if exhausted_timing:
                manifest["exhausted_frame_ms"] = exhausted_timing
            (stage / "appearance.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            (stage / "pet.json").write_text(json.dumps({"name": name}, ensure_ascii=False), encoding="utf-8")
            PetAppearance(self.master, stage / "appearance.json")
            os.replace(stage, self.directory / key)
        return key

    def delete(self, key):
        if not re.fullmatch(r"[0-9a-f]{32}", key) or key not in self.entries():
            raise ValueError("Only imported pets can be deleted.")
        folder = self.directory / key
        if folder.is_symlink() or folder.resolve().parent != self.directory.resolve():
            raise ValueError("Cannot delete this pet folder.")
        shutil.rmtree(folder)

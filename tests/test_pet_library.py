import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from deskbuddy.app import App
from deskbuddy.pet_library import PetLibrary
from deskbuddy.sprites import PetAppearance
from test_sprites import write_fixture


class PetLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.root = tk.Tk()
        self.root.withdraw()
        self.source = self.folder / "original.png"
        write_fixture(self.source)
        self.library = PetLibrary(self.root, self.folder / "pets", self.folder / "no-bundled.json")

    def tearDown(self):
        if self.root.winfo_exists():
            self.root.destroy()
        self.temp.cleanup()

    def test_import_selection_restart_and_delete_preserve_original(self):
        key = self.library.import_pet(self.source, "A pet")
        self.assertIsInstance(self.library.select(key), PetAppearance)
        fresh = PetLibrary(self.root, self.folder / "pets", self.folder / "no-bundled.json")
        self.assertEqual(fresh.selected(), key)
        fresh.select("robot")
        fresh.delete(key)
        self.assertEqual(fresh.selected(), "robot")
        self.assertNotIn(key, fresh.entries())
        self.assertTrue(self.source.is_file())
        with self.assertRaises(ValueError):
            fresh.delete("robot")

    def test_import_manifest_copies_skins_and_survives_source_removal(self):
        skin = self.folder / "skin.png"
        write_fixture(skin, 192, 208)
        manifest = self.folder / "source.json"
        manifest.write_text(json.dumps({"version": 1, "base_sheet": self.source.name,
                                        "status_skins": {"working": skin.name}}))
        key = self.library.import_pet(manifest, "With skin")
        self.source.unlink()
        skin.unlink()
        pet = self.library.load(key)
        self.assertEqual(len(pet.frames("working", 216)), 1)
        self.assertEqual(len(pet.frames("attention", 216)), 6)

    def test_invalid_import_does_not_create_library_entry(self):
        bad = self.folder / "bad.png"
        bad.write_bytes(b"not a png")
        with self.assertRaises(ValueError):
            self.library.import_pet(bad, "Bad")
        self.assertEqual(self.library.entries(), {"robot": "Original robot"})

    def test_import_and_delete_update_floating_pet_and_preserve_prism_status_art(self):
        app = App(self.root, self.folder / "state.json")
        app.open_compact()
        with patch("deskbuddy.app.filedialog.askopenfilename", return_value=str(self.source)), \
             patch("deskbuddy.app.simpledialog.askstring", return_value="New pet"), \
             patch("deskbuddy.app.messagebox.showerror") as error:
            app.import_pet()
            error.assert_not_called()
        key = app.selected_pet
        self.assertIn(key, app.library.entries())
        self.assertIs(app.compact_buddy.pet, app.pet)
        self.assertIs(app.buddy.pet, app.prism_pet)
        self.assertIs(app.display_buddy.pet, app.prism_pet)
        with patch("deskbuddy.app.messagebox.askyesno", return_value=True):
            app.delete_pet()
        self.assertNotIn(key, app.library.entries())
        self.assertEqual(app.selected_pet, "diogenes")
        self.assertIs(app.compact_buddy.pet, app.pet)
        self.assertIs(app.buddy.pet, app.prism_pet)
        self.assertIs(app.display_buddy.pet, app.prism_pet)
        self.assertTrue(self.source.exists())
        app.close()
        self.root = tk.Tk()
        self.root.withdraw()
        reopened = App(self.root, self.folder / "state.json")
        self.assertEqual(reopened.selected_pet, "diogenes")
        reopened.close()
        self.root = tk.Tk()
        self.root.withdraw()


if __name__ == "__main__":
    unittest.main()

# Pet artwork in Desk Buddy

The prototype reads a local exported Codex/ChatGPT pet PNG or an appearance
manifest with separate status skins. Diogenes V2 is bundled as the default.
Desk Buddy chooses the displayed state; the artwork does not supply live AI
activity or mirror another app's pet widget.

## Change, import or delete a pet

Use the **PET** selector below the main preview. Select Diogenes, the original
robot, or a pet you have imported. Your selection is saved on this PC and also
appears in the floating view.

Select **Import…**, choose a compatible PNG sprite sheet or an appearance JSON
manifest, and give the pet a name. Desk Buddy validates and copies the sheet and
any referenced status skins into `.local/pets/`. The source files are not moved
or changed. The import is selected immediately; names can be repeated because
each entry receives a short identifying suffix.

To remove an imported pet, select it and choose **Delete…**. After confirmation,
the local copy is removed and the app switches to the included default. Your
original files and any online pet are unaffected. The included robot and Diogenes
cannot be deleted from the selector. `.local/` is excluded from Git, so imported
pets and the selection are local to this installation.

## Adapt a Codex or ChatGPT pet

1. Obtain the pet's original sprite sheet. If your environment has the Pets
   connector, you can ask the assistant to download your pet's sprite sheet;
   otherwise use the PNG or WebP sheet from your own pet's saved artwork. A
   still preview or screenshot is not an animated sprite sheet.
2. Use a transparent PNG at most 20 MiB. A v1 sheet is `1536 by 1872`; a v2
   sheet is `1536 by 2288`. Both use eight columns of `192 by 208` cells.
   Keep the original grid, frame order and transparency; do not resize the
   entire sheet or flatten it onto a background. V2's extra look directions are
   accepted but not displayed by this app.
3. If the export is WebP, convert it losslessly to PNG before importing. One
   option is Pillow: install it separately with `python -m pip install Pillow`,
   then run `python -c "from PIL import Image; Image.open('pet.webp').save('pet.png')"`
   in the directory containing the export. Pillow is only needed for this optional
   conversion, not to run Desk Buddy. Check the output dimensions and transparency.
4. In Desk Buddy, select **Import…**, choose the PNG, and name it. Try the
   working, approval, reply and name test controls to check the displayed poses.
   Import checks dimensions and decoding; it does not validate the quality or
   semantics of every animation frame.

The first nine rows, in order, are idle (6 frames), running-right (8),
running-left (8), waving (4), jumping (5), failed (8), waiting (6), running or
focused work (6), and review (6). Frames start in the leftmost cell; unused
cells should be transparent. The app currently uses rows 0, 6, 7 and 8 as mapped
below. Other pet formats need an appropriately arranged sheet before importing.

For custom status artwork, put a full compatible sheet or a transparent
`192 by 208` still next to a JSON appearance manifest as shown below. Import the
JSON rather than only the sheet; the app copies all the referenced files. A
status treatment is optional: roles without an override use the base sheet.

## Command-line loading

```powershell
python -m deskbuddy --pet-sheet 'C:\path\to\pet.png'
```

The PNG is read in place and is not recolored or overwritten. Both windows use
it. Native alpha is retained, and the UI adds a separate status border and label.
Gentle animation is on by default. Reduced motion uses the first frame.

Supported PNG layouts are v1 (`1536 by 1872`) and v2 (`1536 by 2288`), using
`192 by 208` cells and eight columns. The reader checks file size, dimensions
and Tk decoding. It does not decode WebP or replace the Pets artwork validator.

The command-line override is temporary and does not change the saved selection.
Use `--default-buddy` for the original robot or `--pet-config` for an appearance
manifest. Selecting a pet in the app saves the new choice. Refreshing an export
is manual; the app does not update or synchronize any remote pet record.

## Role mapping

| Desk Buddy role | Animation row | Meaning |
| --- | --- | --- |
| Idle | 0, idle | Resting animation |
| Working | 7, running | Focused work/thinking, rather than directional movement |
| AI input needed | 6, waiting | Expectant attention pose |
| Name alert | 6, waiting | Attention pose with a distinct label and app color |
| Reply ready / timer finished | 8, review | A checking pose; the label distinguishes the event |
| Codex out of usage | Custom closing skin, or idle with a CLOSED sign | Ordinary Codex work is blocked by usage limits |

A review pose does not imply that work has passed review. V2 look directions are
included in the sheet but are not used by this desktop reader yet.

## Appearance manifests

Paths are relative to the manifest. A status override can be either a prepared
`192 by 208` transparent still or a full supported sprite sheet. For example:

```json
{
  "version": 1,
  "base_sheet": "spritesheet.png",
  "status_skins": {
    "working": "skins/working.png",
    "attention": "skins/attention.png",
    "done": "skins/done.png",
    "name": "skins/name.png",
    "exhausted": "skins/exhausted.png"
  }
}
```

Diogenes's white/cobalt default uses the animated V2 sheet. The four status pot
treatments are static cells with the same resting face, scale and baseline.
They do not animate or recolor his face. See the [artwork notes](../assets/pets/diogenes/README.md)
and [separate image license](../assets/pets/diogenes/LICENSE-ART.md).

An `exhausted` override can also be a horizontal strip of up to 24
`192 by 208` cells. Desk Buddy plays it once if gentle animation is enabled
and holds the last frame until the state clears. The optional
`exhausted_frame_ms` array sets a duration of 40 to 5,000 milliseconds for
each frame before the final pose. The default is 200 milliseconds per frame.
Diogenes uses the red `exhausted_idle` or `exhausted_working` strip to hang
a **Be back later** sign. The square view uses matching artwork. Recovery
plays the original blue `exhausted` strip in reverse. Imported pets with
their own closing strip can use it for both transitions.

## Verification and limits

The reader passed synthetic geometry and Tk decoding tests. The actual Diogenes
sheet and four status skins were checked in both desktop views at 250% Windows
scaling, including restoration of the default after clearing test signals.

The final V2 artwork passed the bundled production quality checks and independent
direction review. The public export has the exact validated file hash recorded
in its artwork notes. Private pet IDs, Library records and production archives
are not required to run the app and are excluded from the published Git files.

Both built-in pets have Character and Symbol views on the prism. Original robot
uses the desktop character's vector design, drawn directly on the device.
Older firmware may only switch the symbols. Check **Prisms** for an update
notice. Imported pets use Diogenes for prism status art and supply their own
artwork for the floating character, clock and graph companion.

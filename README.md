# Bookhopper

A PySide6 desktop app that takes books downloaded with Kindle for PC/Mac, runs them through
Calibre (with the DeDRM plugin removing DRM on import), converts them to EPUB or CBZ, and adds
the result to your Calibre library.

![Main window after a run](screenshot.png)

## Requirements

- Python 3.10+
- [Calibre](https://calibre-ebook.com) with its command-line tools (`calibredb`, `ebook-convert`,
  `ebook-meta`, `calibre-customize`)
- Calibre plugins:
  - **DeDRM** (noDRM fork), only needed if you want the app to remove DRM. Its keys are set up in
    Calibre: Preferences → Plugins → DeDRM → Customize plugin.
  - **KFX Input**, to read KFX books
  - **CBZ Output**, included in this repo under `calibre-plugin/` (see below)

## Run it

```bash
pip install -e .
```

```bash
python -m bookhopper
```

If Calibre isn't on your PATH or in its usual install folder, set the Calibre folder in Settings.
**Close Calibre before running** (or pick a library it doesn't have open), because `calibredb`
refuses to write to a library the Calibre app is using. The app tells you when that happens.

## The CBZ Output plugin

Calibre has no CBZ output format of its own. `calibre-plugin/cbz_output/` is a Calibre plugin that
adds one: it pulls each page image out of the book in reading order (the spine, falling back to
manifest order) and zips them into a `.cbz`. Once it's installed, both the Calibre Convert dialog
and `ebook-convert book.kfx-zip out.cbz` can write CBZ, and Bookhopper uses it for comics.

Install it from the folder (also the quickest way to try an edit):

```bash
calibre-customize -b calibre-plugin/cbz_output
```

Or build the zip Calibre installs and share:

```bash
python calibre-plugin/build.py
```

```bash
calibre-customize -a "dist/CBZ Output.zip"
```

Restart Calibre after installing. When you change the plugin, bump `version` in its
`__init__.py` so Calibre picks up the new copy.

## How it works

Each book goes through up to four stages. You can turn each one on or off in the left panel.

| Stage | Command | Notes |
|---|---|---|
| 1 · Import | `calibredb add <book>` | KFX Input gathers the Kindle for PC sidecar files |
| 2 · Remove DRM | (the same `calibredb add`) | DeDRM runs as an import plugin. Turn this stage off if you removed DRM by hand: the file is then converted as it is |
| 3 · Convert | `ebook-convert <stored file> out.epub` or `out.cbz` | `.cbz` uses your output plugin |
| 4 · Add to Calibre | `calibredb add_format <id> out.epub` | Removes the original KFX from the record unless "Keep originals" is on |

With "Add to Calibre library" off, the import goes into a scratch library that is deleted when the
app closes, and only the converted file is kept, in the output folder.

**EPUB or CBZ.** In Auto mode a book becomes a CBZ when:
- its title, series or tags contain a comic keyword (comic, manga, graphic novel, …; editable), or
- 10 or more embedded images make up at least 85% of the file's bytes.

Otherwise it becomes an EPUB. You can override the format per book in the details panel, or for
several books from the right-click menu.

**When something goes wrong:**
- *DRM still present*: DeDRM had no matching key. The locked copy is removed from the library (it
  goes to Calibre's trash), so after adding the key you can just run again.
- *Calibre has this library open*: close Calibre and run again.
- *Already in this Calibre library*: `calibredb` won't add a duplicate. Remove the old copy in
  Calibre, or turn off "Add to Calibre library".

`calibredb` calls on the same library run one at a time; conversions run in parallel ("Books at
once" in Settings).

## Layout

```
bookhopper/
  config.py           settings dataclass (saved with QSettings)
  calibre.py          finding the tools, parsing their output, file-name templates
  detect.py           scanning folders, sniffing format and DRM, comic or book
  pipeline.py         the steps for one book, as a generator (no Qt, unit-tested)
  runner.py           runs those steps with QProcess; per-library lock; worker pool
  queue_model.py      the queue table
  main_window.py      the window
  settings_dialog.py  settings
  theme.py            dark theme
calibre-plugin/
  cbz_output/         the CBZ Output Calibre plugin
  build.py            packs it into dist/CBZ Output.zip
tests/
  test_core.py        parsing, detection and every pipeline path with fake results
  test_plugin.py      the plugin's name and format, and the zip build
  test_gui.py         the real window and QProcess pipeline against fake Calibre tools
  fakebin/            stand-ins for calibredb, ebook-convert, ebook-meta, calibre-customize
```

Run the tests:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest
```

## Not tested yet against real Calibre

The tests use fake Calibre tools that print what the real ones print, as far as I know. Things to
check on a real setup:

- that `calibredb add` on a Kindle for PC `.azw` (KFX) file gets decrypted and stored as KFX-ZIP
- the exact `calibre-customize -l` line for your CBZ plugin (the check matches `Name (`)
- the comic/book image heuristic on your real files
- DRM-error wording from `ebook-convert` (matched on `DRMError` / "locked by DRM")

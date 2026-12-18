<img src="bookhopper/assets/icons/bookhopper-128.png" alt="Bookhopper icon: a book hopping from one box to the next" width="96" align="right">

# Bookhopper

A PySide6 desktop app that takes books downloaded with Kindle for PC/Mac, runs them through
Calibre (with the DeDRM plugin removing DRM on import), converts them to EPUB or CBZ, and adds
the result to your Calibre library.

![Main window after a run](screenshot.png)

## Requirements

- Python 3.10+
- [Calibre](https://calibre-ebook.com) with its command-line tools (`calibredb`, `ebook-convert`,
  `ebook-meta`, `calibre-customize`, `calibre-debug`)
- Calibre plugins:
  - **DeDRM** (noDRM or a newer fork), only needed if you want the app to remove DRM. Use the copy
    Calibre has, or point Bookhopper at a DeDRM tools folder (see [Removing DRM](#removing-drm)).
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

**Change folder…** in the left panel lists the Kindle book folders on this computer, with the one
in use checked: Kindle from the Microsoft Store, Kindle for PC (`Documents\My Kindle Content`, or
under OneDrive) and Kindle for Mac. Pick one to scan it, or **Choose another folder…** to browse.
The source panel shows which Kindle app the folder belongs to. On first run Bookhopper starts with
the first one it finds, in that order.
**Close Calibre before running** (or pick a library it doesn't have open), because `calibredb`
refuses to write to a library the Calibre app is using. The app tells you when that happens.

## The Windows program

Bookhopper is built into a Windows program that runs without Python: `Bookhopper.exe` plus its
`_internal` folder (a one-folder PyInstaller build, which starts quickly and is what the installer
installs). It finds Calibre the same way as when run from source (`C:\Program Files\Calibre2`,
or the folder set in Settings). It doesn't need Python for DRM removal either: that runs in
Calibre's DeDRM plugin, and a DeDRM tools folder's archiver is an `.exe` of its own.

### The installer

`Bookhopper-<version>.msi` installs the program for all users in `C:\Program Files\Bookhopper`,
with a Start menu shortcut and an entry in Settings → Apps → Installed apps (with the icon) to
uninstall it. Installing a newer version replaces the old one; installing an older version over
a newer one is refused. Your settings and the list of converted books live in your user profile
(`HKEY_CURRENT_USER\Software\Bookhopper`), which the installer never touches, so they survive
upgrades and uninstalling.

The installer isn't code-signed yet, so Windows SmartScreen may warn about it the first time:
**More info → Run anyway**.

### How it's built

Every push to `main` and every pull request runs the tests on Linux and Windows, then on
Windows:

1. builds the program, starts it to check it has all its files, and checks the version in its
   properties;
2. builds the installer with [WiX Toolset](https://wixtoolset.org) 5 (`packaging/bookhopper.wxs`)
   and runs WiX's checks on it;
3. installs it on the build machine, checks the files, shortcut, Installed apps entry and that the
   installed program starts, upgrades it to a higher version, checks an older version is refused,
   then uninstalls it and checks everything is gone (`packaging/test_msi.ps1`);
4. keeps the program folder and the installer as the run's downloads (Actions → the run →
   Artifacts).

**Releasing.** From GitHub: **Actions → Tests and Windows build → Run workflow**, on `main`,
with **Version** set (three numbers, such as `0.2.0`; empty uses `__version__` from
`bookhopper/__init__.py`) and **Publish a GitHub release** ticked. The run tests and builds that
version (the exe's properties and the installer carry it), then makes the release `v<version>`:
it creates the tag on the commit it built and attaches the `.msi` and a `.zip` of the program
folder. It refuses a version that has already been released and releasing from other branches.
If the version differs from `__version__`, the run's summary says so: bump `__version__` in a pull
request afterwards so later builds match. Without the box ticked, Run workflow just builds that
version, for trying it out.

Pushing a tag `v<version>` that matches `__version__` makes a release too:

```bash
git tag v0.2.0
```

```bash
git push origin v0.2.0
```

**Building it yourself**, on Windows with Python and the .NET SDK, from the repository folder:

```bash
pip install . pyinstaller
```

```bash
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

That makes `dist\Bookhopper\Bookhopper.exe` and `dist\Bookhopper-<version>.msi` (it installs
WiX the first time). `pyinstaller --noconfirm packaging/bookhopper.spec` builds just the program.

The version comes from `bookhopper/__init__.py` (`__version__`) alone: the package, the exe's
properties, the installer and the release all use it. The packaged program writes unexpected
errors to `%LOCALAPPDATA%\Bookhopper\crash.log`, since it has no console, and shows where.
Programs it starts (Calibre's tools, the archiver) don't inherit its Qt settings or folder, so they
use their own DLLs.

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

### CBZ options

The plugin adds a **CBZ output** page to Calibre's Convert dialog. The same options work as
`ebook-convert` flags, and Bookhopper has the same controls in Settings → CBZ output. There,
"Passes" shows the flags they turn into (only options changed from the plugin's defaults are
sent, so the defaults also work with CBZ Output 1.0), and "Extra flags" takes anything else.
With every option at its default, pages are copied byte for byte, as in version 1.0.

One book can have its own CBZ options: choose **CBZ, custom options** in its Output dropdown
(details panel or right-click → Output as). The controls appear under the dropdown, filled in
from Settings; changing them affects only that book, and the queue shows its output as `CBZ*`
(hover for the flags). Extra flags from Settings still apply. Right-click several books →
Output as → CBZ, custom options copies the selected book's options to all of them.

| Option | Flag | Default | What it does |
|---|---|---|---|
| Image format | `--cbz-image-format keep\|jpeg\|png` | `keep` | Re-encode pages. `keep` copies them unless they must be resized or grayscaled |
| JPEG quality | `--cbz-jpeg-quality 1-100` | `90` | Used whenever pages are saved as JPEG |
| Max page width | `--cbz-max-width PX` | `0` (no limit) | Shrinks wider pages, keeping the aspect ratio. Never enlarges |
| Max page height | `--cbz-max-height PX` | `0` (no limit) | Shrinks taller pages, keeping the aspect ratio. Never enlarges |
| Grayscale | `--cbz-grayscale` | off | For e-ink readers; also smaller files |
| Include cover | `--cbz-include-cover` | off | Puts the cover first if it isn't already a page |
| ComicInfo.xml | `--cbz-comicinfo` | off | Title, series and number, writer, publisher, language, year, page count, for comic readers and servers such as Komga and Kavita |

For example:

```bash
ebook-convert book.kfx-zip book.cbz --cbz-image-format jpeg --cbz-max-height 2400 --cbz-comicinfo
```

Pages are written to the archive in reading order (`00.jpg`, `01.jpg`, …), so readers that go
by archive order rather than sorting names also get them right.

## Where Bookhopper looks for plugins

Settings → Calibre plugins shows, for DeDRM, KFX Input and CBZ Output, where the plugin's zip is
and whether Calibre has it installed (from `calibre-customize -l`, which also shows if one is
disabled). If a zip is found but not installed, **Install** runs `calibre-customize -a` on it.

Calibre itself keeps installed plugins as `<settings folder>/plugins/<Plugin Name>.zip`, apart
from the programs. Bookhopper looks, in order, in:

1. `CALIBRE_CONFIG_DIRECTORY`, if set
2. the Calibre program folder from Settings, and the usual ones (`C:\Program Files\Calibre2`,
   `/Applications/calibre.app/Contents/MacOS`, `/opt/calibre`), each with `plugins\` under it
   and a sibling `Calibre Settings\plugins` (Calibre Portable's layout)
3. Calibre's standard settings folder: `%APPDATA%\calibre\plugins` on Windows,
   `~/Library/Preferences/calibre/plugins` on a Mac, `~/.config/calibre/plugins` on Linux
4. `Downloads`, and `Downloads/*DeDRM*/` for an unzipped DeDRM release (`DeDRM_plugin.zip`)
5. for CBZ Output, this repo's `calibre-plugin/cbz_output`

When Settings → DRM removal uses a DeDRM tools folder, that folder's `DeDRM_plugin.zip` comes
first for DeDRM. A zip only counts if the plugin name inside it matches. If yours is somewhere else, browse to it;
that path is saved.

## Removing DRM

Settings → DRM removal has two choices. Either way the DRM comes off inside Calibre, when
`calibredb add` imports the book and the DeDRM plugin runs.

**Calibre's DeDRM plugin** (the default). Bookhopper uses whatever DeDRM Calibre has installed,
with the keys set in Calibre → Preferences → Plugins → DeDRM → Customize plugin.

**A DeDRM tools folder.** For a different DeDRM version and its tools, such as an unzipped release
in `Downloads\DeDRM_toolsv2` with:

| File | What Bookhopper does with it |
|---|---|
| `DeDRM_plugin.zip` | Shown under Calibre plugins with its version next to Calibre's; **Install** replaces Calibre's copy |
| `MSIXKFXArchiver*.exe` / `KFXArchiver*.exe` | **Archive & scan** runs it from the folder, with your Kindle folder, `archived_kfx` and `oldbooks.k4i` as its arguments, then queues the `.kfx-zip` files it wrote. The Store (MSIX) archiver is picked when Kindle from the Microsoft Store is installed |
| `oldbooks.k4i` | The book keys the archiver found. **Use it in Calibre's DeDRM** sets it as DeDRM's *extra key file* |

`oldbooks.k4i` isn't a classic Kindle key file (`kindlekey.k4i`): it lists one key per book
(`<book>$secret_key:<hex>`), and DeDRM reads it through its extra key file setting
(`kindleextrakeyfile` in Calibre's `plugins/dedrm.json`), not its list of Kindle keys. Importing it
as a Kindle key does nothing, which is a common reason DeDRM in Calibre "doesn't work with the
k4i". Close Calibre before setting it, since Calibre may write its old settings back when it exits.

The archiver's command line can be changed in Settings (`{content}`, `{output}`, `{keyfile}`,
`{folder}`, or `default` to keep one of its own defaults), and turning off *Run the archiver when
scanning* makes Scan just read `archived_kfx`. The archiver only runs on Windows.

Kindle from the Microsoft Store keeps its books inside its app package, in
`%LOCALAPPDATA%\Packages\AMZNKindle.AmazonKindleReadingApp_*\LocalState\Classic\Content`;
Bookhopper uses that as the Kindle folder when it exists, and lists it under **Change folder…**
as *Kindle (Microsoft Store)*.

## How it works

Each book goes through up to four stages. You can turn each one on or off in the left panel.

**Choosing what runs.** Each book in the queue has a checkbox, and the box at the top of that
column checks or unchecks them all (it shows a dash when only some are checked). **Run pipeline**
runs the checked books; its count says how many. New books come in checked, books that finish are
unchecked, so the next run only picks up what's left; check a finished book to run it again.
Space checks or unchecks the selected rows, and the right-click menu has Check / Uncheck.

**Titles.** Kindle names its files after the book's Amazon ID (ASIN), such as
`B00ABC1234_EBOK.azw`. Bookhopper reads the real title and author from, in order: the book's own
header (MOBI/AZW), then Kindle's library list (`KindleSyncMetadataCache.xml` in Kindle for PC's
`Cache` folder, or in the Store app's `LocalState`), then for KFX the book's own metadata (the
`.md` file beside it, the `.kfx-zip` archive, or the KFX container itself). If none of them has it, the queue shows the
ID in grey italics (hover for why). After the import, if Calibre's record is named after the ID too
but Bookhopper found the title, `calibredb set_metadata` fixes the record. KFX metadata is read
directly (a small Ion reader in `kfxmeta.py`); encrypted parts are skipped, so a book whose
metadata is only in its encrypted pages keeps its ID until Calibre imports it.

**Looking titles up on Amazon.** Books that still show only their ID after a scan are looked up
by ASIN with Calibre's Amazon.com metadata source, the same one as Edit metadata → Download
metadata, which searches amazon.com. A title it finds replaces the ID in the queue, is used when
the book is imported, and is remembered, so later scans don't look it up again. Right-click →
**Look up title on Amazon** looks up any book with an ASIN again, and Settings → Output rules turns
the automatic lookup off. The log says which Kindle library list was read during a scan, or that
none was found.

Amazon blocks anything that isn't a web browser, so since Calibre 9.17 that source fetches pages
with a hidden browser, which takes a while to start. Bookhopper looks every book up in one Calibre
process, so the browser starts once, and each title shows as soon as it's found:

```bash
calibre-debug --run-without-debug bookhopper/calibre_lookup.py B00ABC1234 B00DEF5678
```

The first book still waits for the browser (and, the first time ever, for Calibre to download
it). For faster but less exact lookups, Calibre can search with a search engine instead:
Preferences → Metadata download → Amazon.com → Configure → *Server*. If Amazon starts asking for a
sign in, it has seen too many lookups: wait a while and right-click → Look up title on Amazon.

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
several books from the right-click menu, and give a book its own CBZ options there.

**When something goes wrong:**
- *DRM still present*: DeDRM had no matching key. The locked copy is removed from the library (it
  goes to Calibre's trash), so after adding the key you can just run again.
- *Calibre has this library open*: close Calibre and run again.
- *Already in this Calibre library*: `calibredb` won't add a duplicate. Remove the old copy in
  Calibre, or turn off "Add to Calibre library".

`calibredb` calls on the same library run one at a time; conversions run in parallel ("Books at
once" in Settings).

## Releases and issues

Planned work is tracked in the [release tracker](https://github.com/dexxfm/bookhopper/issues/7):
each release is a milestone, and the tracker lists its issues, how many are done, and the pull
requests working on them. It's rebuilt by a GitHub Action (`.github/workflows/release-tracker.yml`)
whenever an issue, pull request or milestone changes; `python scripts/release_tracker.py --print`
shows the same thing locally. Once the tracker issue is closed the Action leaves it alone and
doesn't open a new one; reopen it to track again, or run the script with `--create` to start a
fresh tracker.

How work flows:
1. Anything new gets an issue (Feature or Bug template), and a milestone once it's planned.
2. Work happens on a branch. Commit messages name the issue (`Refs #3`).
3. The pull request says `Closes #3`, so merging it closes the issue and ticks it off in the tracker.
4. Pull requests are reviewed and merged by the maintainer; nothing is pushed straight to `main`.

## The icon

A book hopping from one box to the next. `bookhopper/assets/bookhopper.svg` is used from 32 px up,
and `bookhopper-small.svg` (a bigger book and box, without the trail) at 16-24 px, where the trail
would only blur. The app uses it for its window and taskbar icon, the toolbar and About.
After changing an SVG, rebuild the PNGs (`assets/icons/`) and the Windows `.ico` (16-256 px, for
the exe and the installer):

```bash
python scripts/build_icons.py
```

A test fails if the committed PNGs or the `.ico` no longer match the SVGs.

## Layout

```
bookhopper/
  config.py           settings dataclass (saved with QSettings)
  calibre.py          finding the tools, parsing their output, file-name templates
  plugins.py          finding plugin zips, reading `calibre-customize -l`
  dedrm.py            DeDRM tools folders: archiver, oldbooks.k4i, Calibre's DeDRM settings
  kindle.py           the Kindle book folders on this computer (Store app, PC, OneDrive, Mac)
  detect.py           scanning folders, sniffing format and DRM, comic or book
  kfxmeta.py          title and author from KFX files and Kindle's library list
  lookup.py           looks titles up on Amazon by ASIN, many books per Calibre process
  calibre_lookup.py   runs inside Calibre (calibre-debug): Calibre's Amazon source for each ASIN
  pipeline.py         the steps for one book, as a generator (no Qt, unit-tested)
  runner.py           runs those steps with QProcess; per-library lock; worker pool
  queue_model.py      the queue table
  main_window.py      the window
  settings_dialog.py  settings
  theme.py            dark theme
  icon.py             the icon: which SVG for which size, the QIcon the app uses
  frozen.py           the packaged program: clean environment for tools, crash log, smoke check
  assets/             bookhopper.svg, bookhopper-small.svg, bookhopper.ico, icons/*.png
packaging/
  bookhopper.spec     PyInstaller build of the Windows program
  launcher.py         what the program runs
  bookhopper.wxs      the installer (WiX 5)
  build.ps1           builds the program and the installer on Windows
  test_msi.ps1        installs, upgrades and uninstalls the installer to check it (CI)
scripts/
  release_tracker.py  rebuilds the release tracker issue
  build_icons.py      draws the icon's PNGs and .ico from its SVGs
.github/              issue and PR templates, the release tracker and build workflows
calibre-plugin/
  cbz_output/         the CBZ Output Calibre plugin (widget.py is its Convert-dialog page)
  build.py            packs it into dist/CBZ Output.zip
tests/
  test_core.py        parsing, detection and every pipeline path with fake results
  test_plugin.py      the plugin's name, format and options page, and the zip build
  test_dedrm.py       DeDRM tools folders, the archiver command, DeDRM's extra key file
  test_icon.py        the icon's SVGs, that its PNGs and .ico are current, window and About
  test_frozen.py      the packaged program's tool environment, smoke check, crash log
  test_kfxmeta.py     KFX titles: Ion metadata, containers, .kfx-zip, Kindle's library list
  test_lookup.py      looking titles up by ASIN: one process, remembered titles, setting and menu
  test_kindle.py      finding Kindle folders, their order and labels
  test_plugins.py     finding plugin zips (Calibre2, Portable, Downloads, settings folder)
  test_real_calibre.py  the whole pipeline on a real Calibre (skipped if it isn't installed)
  test_release_tracker.py  the tracker issue's layout
  test_gui.py         the real window and QProcess pipeline against fake Calibre tools
  fakebin/            stand-ins for calibredb, ebook-convert, ebook-meta, calibre-customize,
                      calibre-debug (with .cmd wrappers so Windows can run them)
  fakecalibre/        the bits of Calibre calibre_lookup.py imports, for calibre-debug's fake
```

Run the tests:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest
```

## Tested so far

`tests/test_real_calibre.py` runs the pipeline on a real Calibre (7.6, Linux): `calibredb add`,
`list`, `add_format` and `remove_format`, and `ebook-convert` to EPUB and, through the CBZ Output
plugin, to CBZ, including the plugin's options and its Convert-dialog page. It uses its own
Calibre settings folder, so it never changes your real Calibre.

Not tested yet, because it needs your books and Windows:

- `calibredb add` on a Kindle for PC `.azw` (KFX) file with DeDRM and KFX Input installed
- the comic/book image check on your real files
- the DRM-error wording from `ebook-convert` (matched on `DRMError` / "locked by DRM")
- the Windows plugin locations (the search order is covered by tests with fake folders)

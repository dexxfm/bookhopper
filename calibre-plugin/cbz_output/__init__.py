import os
import shutil

from calibre.customize.conversion import OutputFormatPlugin
from calibre.ptempfile import PersistentTemporaryDirectory
from calibre import CurrentDir


class CBZOutput(OutputFormatPlugin):
    """
    Registers "CBZ" as a real output format in Calibre's Convert dialog.

    Calibre only ships a "ZIP" output format natively (extract every page
    image and zip them up) - there is no built-in CBZ output, which is why
    people end up manually renaming .zip to .cbz afterwards. This plugin
    does the same image extraction, but writes the result straight to a
    .cbz file, and - unlike a plain rename of Calibre's ZIP output - walks
    the book's spine (its actual reading order) rather than the manifest,
    so pages land in the archive in the right order.
    """

    name = 'CBZ Output'
    description = (
        'Extracts page images from a book, in reading order, and packages '
        'them as a CBZ comic archive.'
    )
    supported_platforms = ['windows', 'osx', 'linux']
    author = 'Damien'
    version = (1, 0, 0)
    minimum_calibre_version = (5, 0, 0)

    # This is the key line: it's what makes "CBZ" appear in the Output
    # format dropdown in Convert books.
    file_type = 'cbz'

    IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/gif', 'image/webp'}

    def convert(self, oeb_book, output_path, input_plugin, opts, log):
        from calibre.ebooks.oeb.base import XLINK, XPath
        from calibre.utils import zipfile

        img_xpath = XPath('//h:img[@src]|//svg:image[@xl:href]')

        ordered_items = []
        seen_ids = set()

        # Walk the spine (reading order), pull the image each page
        # displays. This is what keeps pages in the right order in the
        # resulting CBZ - manifest order alone does not guarantee that.
        for spine_item in oeb_book.spine:
            try:
                images = img_xpath(spine_item.data)
            except Exception:
                images = ()

            for img in images:
                href = img.get('src') or img.get(XLINK('href'))
                if not href:
                    continue
                try:
                    href = spine_item.abshref(href)
                except Exception:
                    continue

                manifest_item = oeb_book.manifest.hrefs.get(href)
                if manifest_item is None or manifest_item.id in seen_ids:
                    continue
                if manifest_item.media_type in self.IMAGE_TYPES:
                    ordered_items.append(manifest_item)
                    seen_ids.add(manifest_item.id)

        # Fallback for books where that spine walk finds nothing (e.g. no
        # <img> tags in the spine pages) - fall back to manifest order so
        # the plugin still produces *something* rather than failing.
        if not ordered_items:
            log.warn('No spine-ordered page images found; using manifest order instead')
            for item in oeb_book.manifest:
                if item.media_type in self.IMAGE_TYPES:
                    ordered_items.append(item)

        if not ordered_items:
            raise ValueError('No images were found in this book - cannot create a CBZ from it.')

        tempdir = os.path.realpath(PersistentTemporaryDirectory())
        log.info('Extracting %d page image(s) to %s' % (len(ordered_items), tempdir))

        width = len(str(len(ordered_items)))
        with CurrentDir(tempdir):
            for i, item in enumerate(ordered_items):
                ext = os.path.splitext(item.href)[1] or '.jpg'
                file_name = os.path.join(tempdir, str(i).zfill(width) + ext)
                with open(file_name, 'wb') as f:
                    f.write(item.data)

            log.info('Packaging images into ' + output_path)
            zf = zipfile.ZipFile(output_path, mode='w')
            zf.add_dir(tempdir)
            zf.close()

        shutil.rmtree(tempdir, ignore_errors=True)
        log.info('CBZ created successfully.')

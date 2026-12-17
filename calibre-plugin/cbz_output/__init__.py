import os
import shutil
from xml.sax.saxutils import escape

from calibre.customize.conversion import OptionRecommendation, OutputFormatPlugin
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

    Options (a "CBZ output" page in the Convert dialog, or flags such as
    `ebook-convert book.kfx-zip out.cbz --cbz-image-format jpeg`) can
    re-encode, shrink or grayscale the pages, add the cover, and write a
    ComicInfo.xml. With every option at its default the pages are copied
    byte for byte, as in version 1.0.
    """

    name = 'CBZ Output'
    description = (
        'Extracts page images from a book, in reading order, and packages '
        'them as a CBZ comic archive.'
    )
    supported_platforms = ['windows', 'osx', 'linux']
    author = 'Damien'
    version = (1, 1, 0)
    minimum_calibre_version = (5, 0, 0)

    # This is the key line: it's what makes "CBZ" appear in the Output
    # format dropdown in Convert books.
    file_type = 'cbz'

    IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/gif', 'image/webp'}

    options = {
        OptionRecommendation(
            name='cbz_image_format', recommended_value='keep',
            choices=['keep', 'jpeg', 'png'],
            help='Image format for the pages. "keep" copies each page as it is '
                 'unless it has to be resized or grayscaled. "jpeg" is smallest '
                 'and works in every comic reader; "png" is lossless.'),
        OptionRecommendation(
            name='cbz_jpeg_quality', recommended_value=90,
            help='JPEG quality from 1 to 100, used when pages are saved as JPEG.'),
        OptionRecommendation(
            name='cbz_max_width', recommended_value=0,
            help='Shrink pages wider than this many pixels, keeping the aspect '
                 'ratio. 0 leaves the width alone. Pages are never enlarged.'),
        OptionRecommendation(
            name='cbz_max_height', recommended_value=0,
            help='Shrink pages taller than this many pixels, keeping the aspect '
                 'ratio. 0 leaves the height alone. Pages are never enlarged.'),
        OptionRecommendation(
            name='cbz_grayscale', recommended_value=False,
            help='Convert pages to grayscale, for e-ink readers. Saves space too.'),
        OptionRecommendation(
            name='cbz_include_cover', recommended_value=False,
            help="Put the book's cover first if it is not already one of the pages."),
        OptionRecommendation(
            name='cbz_comicinfo', recommended_value=False,
            help='Add a ComicInfo.xml with the title, series, authors and other '
                 'details, which comic readers and servers such as Komga and '
                 'Kavita read.'),
    }

    def gui_configuration_widget(self, parent, get_option_by_name,
                                 get_option_help, db, book_id=None):
        # Imported here so command-line conversions never load Qt.
        from calibre_plugins.cbz_output.widget import PluginWidget
        return PluginWidget(parent, get_option_by_name, get_option_help, db, book_id)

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
                    seen_ids.add(item.id)

        if opts.cbz_include_cover:
            cover = self._cover_item(oeb_book)
            if cover is None:
                log.warn('Include cover is on, but the book has no cover image')
            elif cover.id not in seen_ids:
                ordered_items.insert(0, cover)
                seen_ids.add(cover.id)
                log.info('Added the cover as the first page')

        if not ordered_items:
            raise ValueError('No images were found in this book - cannot create a CBZ from it.')

        tempdir = os.path.realpath(PersistentTemporaryDirectory())
        log.info('Extracting %d page image(s) to %s' % (len(ordered_items), tempdir))
        settings = self._describe(opts)
        if settings:
            log.info('Page settings: ' + settings)

        width = len(str(len(ordered_items)))
        written = []
        with CurrentDir(tempdir):
            for i, item in enumerate(ordered_items):
                data, ext = self._page_data(item, opts, log)
                file_name = str(i).zfill(width) + ext
                with open(os.path.join(tempdir, file_name), 'wb') as f:
                    f.write(data)
                written.append(file_name)

            if opts.cbz_comicinfo:
                with open(os.path.join(tempdir, 'ComicInfo.xml'), 'wb') as f:
                    f.write(self._comicinfo(oeb_book, len(ordered_items)))
                written.append('ComicInfo.xml')
                log.info('Wrote ComicInfo.xml')

            # Write pages in page order: some readers go by archive order
            # rather than sorting the names.
            log.info('Packaging images into ' + output_path)
            zf = zipfile.ZipFile(output_path, mode='w')
            for file_name in written:
                zf.write(os.path.join(tempdir, file_name), file_name)
            zf.close()

        shutil.rmtree(tempdir, ignore_errors=True)
        log.info('CBZ created successfully.')

    # -- pages -----------------------------------------------------------------

    def _page_data(self, item, opts, log):
        """Return (bytes, extension) for one page, applying the image options."""
        ext = os.path.splitext(item.href)[1].lower() or '.jpg'
        fmt = opts.cbz_image_format
        max_w, max_h = int(opts.cbz_max_width or 0), int(opts.cbz_max_height or 0)
        if fmt == 'keep' and not (max_w or max_h or opts.cbz_grayscale):
            return item.data, ext

        from calibre.utils.img import (grayscale_image, image_from_data,
                                       image_to_data, resize_to_fit)
        try:
            img = image_from_data(item.data)
        except Exception as e:
            log.warn('Could not read %s (%s); copying it unchanged' % (item.href, e))
            return item.data, ext
        if max_w or max_h:
            big = 1 << 30
            _resized, img = resize_to_fit(img, max_w or big, max_h or big)
        if opts.cbz_grayscale:
            img = grayscale_image(img)
        if fmt == 'keep':
            # Re-encoding is unavoidable here: stay JPEG for JPEGs, PNG otherwise.
            fmt = 'jpeg' if ext in ('.jpg', '.jpeg') else 'png'
        quality = max(1, min(100, int(opts.cbz_jpeg_quality or 90)))
        if fmt == 'jpeg':
            return image_to_data(img, compression_quality=quality, fmt='JPEG'), '.jpg'
        return image_to_data(img, fmt='PNG'), '.png'

    def _describe(self, opts):
        bits = []
        if opts.cbz_image_format != 'keep':
            bits.append(opts.cbz_image_format.upper())
        max_w, max_h = int(opts.cbz_max_width or 0), int(opts.cbz_max_height or 0)
        if opts.cbz_image_format == 'jpeg' or (
                opts.cbz_image_format == 'keep' and (max_w or max_h or opts.cbz_grayscale)):
            bits.append('JPEG quality %d' % int(opts.cbz_jpeg_quality or 90))
        if max_w or max_h:
            bits.append('fit within %sx%s px' % (max_w or 'any', max_h or 'any'))
        if opts.cbz_grayscale:
            bits.append('grayscale')
        return ', '.join(bits)

    @staticmethod
    def _cover_item(oeb_book):
        m = oeb_book.metadata
        if m.cover:
            item = oeb_book.manifest.ids.get(str(m.cover[0]))
            if item is not None and item.media_type in CBZOutput.IMAGE_TYPES:
                return item
        return None

    # -- ComicInfo.xml ---------------------------------------------------------

    @staticmethod
    def _comicinfo(oeb_book, page_count):
        m = oeb_book.metadata

        def first(term):
            values = getattr(m, term, None) or []
            return str(values[0]).strip() if values else ''

        authors = [str(c).strip() for c in (m.creator or [])
                   if str(c).strip() and getattr(c, 'role', 'aut') in (None, 'aut')]
        fields = [
            ('Title', first('title')),
            ('Series', first('series')),
            ('Number', CBZOutput._number(first('series_index')) if first('series') else ''),
            ('Summary', first('description')),
            ('Writer', ', '.join(authors)),
            ('Publisher', first('publisher')),
            ('LanguageISO', CBZOutput._iso639_1(first('language'))),
            ('Year', first('date')[:4] if first('date')[:4].isdigit() else ''),
            ('PageCount', str(page_count)),
        ]
        lines = ['<?xml version="1.0" encoding="utf-8"?>',
                 '<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
                 'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">']
        for tag, value in fields:
            if value:
                lines.append('  <%s>%s</%s>' % (tag, escape(value), tag))
        lines.append('</ComicInfo>')
        return ('\n'.join(lines) + '\n').encode('utf-8')

    @staticmethod
    def _iso639_1(code):
        # ComicInfo wants a two-letter code ("en"); calibre stores three ("eng").
        if not code:
            return ''
        try:
            from calibre.utils.localization import lang_as_iso639_1
            return lang_as_iso639_1(code) or code
        except Exception:
            return code

    @staticmethod
    def _number(value):
        try:
            f = float(value)
        except (TypeError, ValueError):
            return ''
        return str(int(f)) if f == int(f) else ('%g' % f)

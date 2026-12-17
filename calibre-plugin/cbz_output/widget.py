"""The "CBZ output" page in Calibre's Convert dialog.

Calibre's Widget base class reads and saves each option through a widget named
`opt_<option name>`, so the names here must match the plugin's options.
"""
try:
    from qt.core import QCheckBox, QComboBox, QFormLayout, QLabel, QSpinBox
except ImportError:  # calibre 5 (Qt 5)
    from PyQt5.Qt import QCheckBox, QComboBox, QFormLayout, QLabel, QSpinBox

from calibre.gui2.convert import Widget

OPTIONS = ['cbz_image_format', 'cbz_jpeg_quality', 'cbz_max_width', 'cbz_max_height',
           'cbz_grayscale', 'cbz_include_cover', 'cbz_comicinfo']


class PluginWidget(Widget):

    TITLE = 'CBZ output'
    HELP = 'Options specific to CBZ output'
    COMMIT_NAME = 'cbz_output'
    ICON = 'mimetypes/cbz.png'

    def __init__(self, parent, get_option, get_help, db=None, book_id=None):
        Widget.__init__(self, parent, OPTIONS)
        self.db, self.book_id = db, book_id
        self.initialize_options(get_option, get_help, db, book_id)

    def setupUi(self, form):
        layout = QFormLayout(form)

        # The item text is the saved value, so it must match the option's choices.
        self.opt_cbz_image_format = QComboBox(form)
        self.opt_cbz_image_format.addItems(['keep', 'jpeg', 'png'])
        self._row(layout, '&Image format:', self.opt_cbz_image_format)

        self.opt_cbz_jpeg_quality = QSpinBox(form)
        self.opt_cbz_jpeg_quality.setRange(1, 100)
        self._row(layout, 'JPEG &quality:', self.opt_cbz_jpeg_quality)

        for name, label in (('cbz_max_width', 'Max page &width:'),
                            ('cbz_max_height', 'Max page &height:')):
            box = QSpinBox(form)
            box.setRange(0, 20000)
            box.setSingleStep(100)
            box.setSuffix(' px')
            box.setSpecialValueText('No limit')
            setattr(self, 'opt_' + name, box)
            self._row(layout, label, box)

        self.opt_cbz_grayscale = QCheckBox('Convert pages to &grayscale', form)
        self.opt_cbz_include_cover = QCheckBox('Put the &cover first if it is not a page', form)
        self.opt_cbz_comicinfo = QCheckBox('Add Comic&Info.xml (title, series, authors)', form)
        for box in (self.opt_cbz_grayscale, self.opt_cbz_include_cover, self.opt_cbz_comicinfo):
            layout.addRow(box)

    @staticmethod
    def _row(layout, text, widget):
        label = QLabel(text)
        label.setBuddy(widget)
        layout.addRow(label, widget)

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPainter, QTextCharFormat, QTextFormat  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import upnote  # noqa: E402

_settings_dir = tempfile.TemporaryDirectory()  # keep test settings out of the registry
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, _settings_dir.name)

app = QApplication.instance() or QApplication(sys.argv)
app.setOrganizationName("UpNoteTest")
app.setApplicationName("UpNoteTest")


def make_window(theme="light"):
    QSettings().clear()
    if theme:
        QSettings().setValue("theme", theme)
    with mock.patch.object(upnote, "system_animations_enabled", return_value=False):
        window = upnote.MarkdownEditor()
    window.resize(1200, 800)
    window.show()
    app.processEvents()
    return window


class HighlighterTests(unittest.TestCase):
    def setUp(self):
        self.window = make_window()
        self.doc = self.window.editor.document()

    def tearDown(self):
        self.doc.setModified(False)
        self.window.close()

    def formats_of(self, line_no):
        return self.doc.findBlockByNumber(line_no).layout().formats()

    def test_fenced_block_is_code_until_closing_fence(self):
        self.window.editor.setPlainText("before\n```\nprint(1)\n```\nafter")
        state = [self.doc.findBlockByNumber(i).userState() for i in range(5)]
        self.assertEqual([s > 0 for s in state], [False, True, True, False, False])
        inner = self.formats_of(2)
        self.assertTrue(inner and upnote.CODE_FONT in inner[0].format.fontFamilies())
        self.assertEqual(self.formats_of(4), [])

    def test_shift_enter_after_heading_starts_plain_line(self):
        editor = self.window.editor
        editor.setPlainText("# naslov")
        editor.moveCursor(editor.textCursor().MoveOperation.End)
        for mods in (Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier):
            QTest.keyClick(editor, Qt.Key.Key_Return, mods)
        QTest.keyClicks(editor, "naslov")
        self.assertEqual(self.doc.blockCount(), 3)
        self.assertNotIn(" ", editor.document().toRawText())
        self.assertEqual(self.formats_of(2), [])

    def test_single_backtick_still_works(self):
        self.window.editor.setPlainText("a `x` b")
        families = [r.format.fontFamilies() for r in self.formats_of(0)]
        self.assertTrue(any(f and upnote.CODE_FONT in f for f in families))

    def test_heading_pixel_size_scales_with_zoom(self):
        self.window.editor.setPlainText("# Title")
        size = lambda: self.formats_of(0)[-1].format.property(QTextFormat.Property.FontPixelSize)
        self.assertEqual(size(), round(upnote.BASE_TEXT_PX * 2))
        self.window.set_zoom(200)
        self.assertEqual(size(), round(upnote.BASE_TEXT_PX * 2 * 2))

    def test_one_line_triple_backticks_stay_inline(self):
        self.window.editor.setPlainText("```x```\nafter")
        self.assertEqual(self.doc.findBlockByNumber(0).userState(), 0)
        self.assertTrue(any(upnote.CODE_FONT in (r.format.fontFamilies() or []) for r in self.formats_of(0)))
        self.assertEqual(self.formats_of(1), [])

    def test_code_block_is_one_full_width_box(self):
        editor = self.window.editor
        editor.setPlainText("```\na\n\nb\n```\nafter")
        app.processEvents()
        boxes = editor.code_block_rects()
        self.assertEqual(len(boxes), 1)
        self.assertEqual(boxes[0].width(), editor.viewport().width())
        layout = self.doc.documentLayout()
        for line in range(5):  # empty line and both fences included
            self.assertTrue(boxes[0].contains(layout.blockBoundingRect(self.doc.findBlockByNumber(line)).center()))
        self.assertFalse(boxes[0].contains(layout.blockBoundingRect(self.doc.findBlockByNumber(5)).center()))

    def test_fence_closes_only_with_same_char_and_length(self):
        for fence, inner in (("````", "```"), ("~~~", "```"), ("```", "~~~")):
            self.window.editor.setPlainText(f"{fence}\n{inner}\ncode\n{inner}\n{fence}\nafter")
            inside = [self.doc.findBlockByNumber(i).userState() > 0 for i in range(6)]
            self.assertEqual(inside, [True, True, True, True, False, False], fence)

    def test_adjacent_code_blocks_get_separate_boxes(self):
        self.window.editor.setPlainText("```\na\n```\n```\nb\n```")
        app.processEvents()
        self.assertEqual(len(self.window.editor.code_block_rects()), 2)


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.window = make_window()
        self.editor = self.window.editor

    def tearDown(self):
        self.editor.document().setModified(False)
        self.window.close()

    def urls(self, text):
        return [link[2] for link in upnote.find_links(text)]

    def test_find_links(self):
        self.assertEqual(self.urls("[a](https://x.si/a) and http://y.si."), ["https://x.si/a", "http://y.si"])
        self.assertEqual(self.urls("(see https://en.wikipedia.org/wiki/A_(b))"), ["https://en.wikipedia.org/wiki/A_(b)"])
        self.assertEqual(self.urls("<mailto:a@b.si> [m](mailto:c@d.si)"), ["mailto:a@b.si", "mailto:c@d.si"])
        self.assertEqual(self.urls("[x](file:///C:/a.exe) [y](notes.md) `http://in.code`"), [])

    def test_url_keeps_valid_trailing_characters(self):
        for url in ("https://youtu.be/abc_", "https://x.si/?sig=abc==", "https://x.si/~"):
            self.assertEqual(self.urls(f"my_var = {url}"), [url])
        for text in ("==see http://x.si==", "_http://x.si_.", "**_http://x.si_**", "~http://x.si~", "(^http://x.si^)"):
            self.assertEqual(self.urls(text), ["http://x.si"], text)

    def test_markers_opened_mid_line_are_trimmed(self):
        for text in ('"==see http://x.si=="', "==_http://x.si_==", "note:_http://x.si_", "{~http://x.si~}"):
            self.assertEqual(self.urls(text), ["http://x.si"], text)
        for url in ("https://youtu.be/abc_", "https://x.si/?sig=abc="):  # doubled marks open nothing
            self.assertEqual(self.urls(f"a==b my__var {url}"), [url])

    def test_already_closed_marker_does_not_trim_url(self):
        for before, url in (("_note_", "https://youtu.be/abc_"), ("==key==", "https://x.si/?sig=abc="),
                            ("==http://a.si==", "https://x.si/?sig=abc="), ("\U0001F600 _a_", "https://x.si/b_")):
            self.assertEqual(self.urls(f"{before} {url}")[-1], url, before)
        self.assertEqual(self.urls("==a== ==see http://x.si=="), ["http://x.si"])

    def test_underscore_word_earlier_in_line_does_not_trim_url(self):
        for before in ("set _private then", "`_init` docs:"):
            self.assertEqual(self.urls(f"{before} https://youtu.be/abc_"), ["https://youtu.be/abc_"], before)

    def test_many_links_on_one_line_stay_fast(self):
        start = time.perf_counter()
        self.assertEqual(len(self.urls("https://example.com/page " * 2000)), 2000)
        self.assertLess(time.perf_counter() - start, 1.0)  # quadratic work took 3 s

    def test_brackets_in_url(self):
        self.assertEqual(self.urls("http://x.si/?ids[]"), ["http://x.si/?ids[]"])
        self.assertEqual(self.urls("[see http://x.si/?ids[]]"), ["http://x.si/?ids[]"])

    def test_non_breaking_space_ends_url(self):
        self.assertEqual(self.urls("http://x.si\u00a0naprej"), ["http://x.si"])

    def test_superscript_link_label_stays_superscript(self):
        self.editor.setPlainText("^[1](http://x.si)^")
        app.processEvents()
        label = [r for r in self.editor.document().firstBlock().layout().formats() if r.format.fontUnderline()]
        self.assertEqual(label[0].format.verticalAlignment(),
                         QTextCharFormat.VerticalAlignment.AlignSuperScript)

    def test_hand_cursor_goes_away_when_ctrl_is_released(self):
        self.editor.setPlainText("http://x.si")
        app.processEvents()
        pos = QPointF(self.point_of(3))
        move = QMouseEvent(QEvent.Type.MouseMove, pos, self.editor.viewport().mapToGlobal(pos),
                           Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                           Qt.KeyboardModifier.ControlModifier)
        QApplication.sendEvent(self.editor.viewport(), move)
        self.assertEqual(self.editor.viewport().cursor().shape(), Qt.CursorShape.PointingHandCursor)
        QTest.keyRelease(self.editor, Qt.Key.Key_Control)
        self.assertEqual(self.editor.viewport().cursor().shape(), Qt.CursorShape.IBeamCursor)

    def test_scheme_without_target_is_not_a_link(self):
        self.assertEqual(self.urls("mailto:. http://. mailto:!?"), [])

    def test_link_keeps_highlight(self):
        self.editor.setPlainText("==see http://x.si==")
        app.processEvents()
        background = QColor(upnote.THEMES["light"]["text"])
        for r in self.editor.document().firstBlock().layout().formats():
            if r.format.fontUnderline():
                self.assertEqual(r.format.background().color(), background)
                self.assertEqual(r.format.foreground().color(), QColor(upnote.THEMES["light"]["bg"]))
                return
        self.fail("link not underlined")

    def point_of(self, position):
        cursor = self.editor.textCursor()
        cursor.setPosition(position)
        left = self.editor.cursorRect(cursor)
        return QPoint(left.x() + 3, left.center().y())

    def test_link_underlined_and_opens_only_with_ctrl_click(self):
        self.editor.setPlainText("\U0001F600 [ime](https://x.si) konec")
        app.processEvents()
        underlined = [r for r in self.editor.document().firstBlock().layout().formats() if r.format.fontUnderline()]
        self.assertEqual(underlined[0].start, 4)  # UTF-16 offset: the emoji counts twice
        on_link, past_end = self.point_of(5), QPoint(self.editor.viewport().width() - 5, self.point_of(5).y())
        self.assertEqual(self.editor.link_at(on_link), "https://x.si")
        self.assertIsNone(self.editor.link_at(past_end))
        with mock.patch.object(upnote.QDesktopServices, "openUrl") as open_url:
            QTest.mouseClick(self.editor.viewport(), Qt.MouseButton.LeftButton, pos=on_link)
            open_url.assert_not_called()
            QTest.mouseClick(self.editor.viewport(), Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.ControlModifier, on_link)
            open_url.assert_called_once()
            self.assertEqual(open_url.call_args[0][0].toString(), "https://x.si")

    def test_no_link_inside_code_block(self):
        self.editor.setPlainText("```\nhttps://x.si\n```")
        app.processEvents()
        self.assertIsNone(self.editor.link_at(self.point_of(6)))


class ZoomTests(unittest.TestCase):
    def test_clamp_and_reset(self):
        window = make_window()
        for _ in range(40):
            window.step_zoom(1)
        self.assertEqual(window.zoom, upnote.ZOOM_MAX)
        for _ in range(40):
            window.step_zoom(-1)
        self.assertEqual(window.zoom, upnote.ZOOM_MIN)
        window.step_zoom(0)
        self.assertEqual(window.zoom, 100)
        self.assertIn(f"font-size: {round(upnote.BASE_MENU_PX)}px", window.styleSheet())
        window.close()


class InvertTests(unittest.TestCase):
    def test_text_over_glyph_takes_theme_colour(self):
        window = make_window()
        bg = window.background
        rect = bg.mark_rect()
        # Probe a point inside the arrow stem (left glyph), and one in the gap between glyphs.
        stem = QPoint(int(rect.left() + rect.width() * 0.205), int(rect.top() + rect.height() * 0.75))
        gap = QPoint(int(rect.left() + rect.width() * 0.43), int(rect.top() + rect.height() * 0.5))
        glyphs = QImage(bg.size(), QImage.Format.Format_ARGB32_Premultiplied)
        glyphs.fill(0)
        p = QPainter(glyphs)
        bg.draw_glyphs(p)
        p.end()
        self.assertGreater(glyphs.pixelColor(stem).alpha(), 240)
        self.assertEqual(glyphs.pixelColor(gap).alpha(), 0)

        window.editor.setPlainText("\n".join(["█" * 400] * 80))
        app.processEvents()
        shot = window.background.grab().toImage()
        light = QColor(upnote.THEMES["light"]["bg"])
        text = QColor(upnote.THEMES["light"]["text"])
        # Scan the stem and gap columns: solid text lines cross both, so inside the
        # glyph we must find theme-coloured text and in the gap normal text colour.
        # Most of the stem must be theme-coloured (the rest is pink glyph in line gaps).
        def column(x):
            ys = range(int(rect.top()), int(rect.bottom()))
            return [(glyphs.pixelColor(x, y).alpha(), shot.pixelColor(x, y).rgb()) for y in ys]
        stem_px = column(stem.x())
        gap_px = column(gap.x())
        self.assertTrue(any(a == 255 and rgb == light.rgb() for a, rgb in stem_px))
        self.assertTrue(any(a == 0 and rgb == text.rgb() for a, rgb in gap_px))
        solid = [rgb for a, rgb in stem_px if a == 255]
        self.assertGreater(solid.count(light.rgb()) / len(solid), 0.6)
        window.editor.document().setModified(False)
        window.close()


class ThemeTests(unittest.TestCase):
    def test_only_light_and_dark_default_follows_system(self):
        window = make_window(theme=None)
        self.assertEqual(sorted(window.theme_actions), ["dark", "light"])
        expected = window.resolved_theme()
        self.assertIn(expected, ("light", "dark"))
        self.assertTrue(window.theme_actions[expected].isChecked())
        window.set_theme_mode("dark")
        self.assertTrue(window.theme_actions["dark"].isChecked())
        self.assertEqual(QSettings().value("theme"), "dark")
        window.close()


class LayoutTests(unittest.TestCase):
    def test_side_margin_matches_original_spacers(self):
        window = make_window()
        margins = window.editor.viewportMargins()
        width = window.editor.width()
        self.assertEqual(margins.left(), int(width * upnote.SIDE_FRACTION) + upnote.SIDE_PAD)
        self.assertEqual(margins.left(), margins.right())
        window.close()


class FileTests(unittest.TestCase):
    def test_bad_encoding_warns_instead_of_crashing(self):
        window = make_window()
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp, "bad.md")
            bad.write_bytes(b"\xff\xfe\xfa not utf8")
            with mock.patch.object(QMessageBox, "warning") as warning:
                self.assertFalse(window.load_path(bad))
            warning.assert_called_once()

    def test_save_roundtrip_and_title(self):
        window = make_window()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "note.md")
            window.editor.insertPlainText("hello")
            self.assertIn("•", window.windowTitle())
            self.assertTrue(window._write(path))
            self.assertEqual(path.read_text(encoding="utf-8"), "hello")
            self.assertEqual(window.windowTitle(), "note.md — UpNote")
            self.assertTrue(window.load_path(path))
            self.assertFalse(window.editor.document().isModified())
        window.close()


if __name__ == "__main__":
    unittest.main()

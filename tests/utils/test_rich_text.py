import unittest

from telegram import MessageEntity, User

from tests.support.telegram import make_message, text_link
from utils.rich_text import (
    command_argument_html, entities_to_html, message_html, sanitize_rich_text, strip_command, to_plain,
    truncate_html, visible_length,
)

FORM = "https://docs.google.com/forms/d/abc/viewform?usp=sf&x=1"
LINK = '<a href="https://docs.google.com/forms/d/abc/viewform?usp=sf&amp;x=1">modulo d\'iscrizione</a>'


class TestSanitize(unittest.TestCase):
    def test_keeps_http_https_and_tg_links(self):
        for value in (LINK, '<a href="http://x.it">x</a>', '<a href="tg://user?id=5">Mario</a>'):
            with self.subTest(value=value):
                self.assertEqual(sanitize_rich_text(value), value)
        self.assertEqual(sanitize_rich_text("<a href='https://x.it'>x</a>"), '<a href="https://x.it">x</a>')

    def test_refused_links_and_other_tags_show_literally(self):
        cases = {
            '<a href="javascript:alert(1)">x</a>': '&lt;a href="javascript:alert(1)"&gt;x&lt;/a&gt;',
            '<a href="data:text/html,x">x</a>': '&lt;a href="data:text/html,x"&gt;x&lt;/a&gt;',
            '<a href="www.x.it">x</a>': '&lt;a href="www.x.it"&gt;x&lt;/a&gt;',
            '<b>Grassetto</b>': '&lt;b&gt;Grassetto&lt;/b&gt;',
            '<a href="https://x.it">mai chiuso': '&lt;a href="https://x.it"&gt;mai chiuso',
            '<a href="https://x.it"></a>': '&lt;a href="https://x.it"&gt;&lt;/a&gt;',
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(sanitize_rich_text(value), expected)

    def test_nested_links_are_not_kept(self):
        value = '<a href="https://x.it">a <a href="https://y.it">b</a></a>'
        self.assertNotIn("<a ", sanitize_rich_text(value))
        self.assertEqual(to_plain(value), value)

    def test_old_plain_rows_and_escaped_text_give_the_same_form(self):
        self.assertEqual(sanitize_rich_text("Tom & Jerry <3 > tutti"), "Tom &amp; Jerry &lt;3 &gt; tutti")
        self.assertEqual(sanitize_rich_text("Tom &amp; Jerry &lt;3"), "Tom &amp; Jerry &lt;3")
        self.assertEqual(sanitize_rich_text(None), "")

    def test_idempotent(self):
        for value in (LINK + " & altro <3", '<b>x</b> <a href="javascript:x">y</a>', "a\nb & c"):
            once = sanitize_rich_text(value)
            self.assertEqual(sanitize_rich_text(once), once)

    def test_line_breaks_inside_a_link_become_spaces(self):
        self.assertEqual(sanitize_rich_text('<a href="https://x.it">due\nrighe</a>'), '<a href="https://x.it">due righe</a>')


class TestPlainText(unittest.TestCase):
    def test_links_become_their_text(self):
        self.assertEqual(to_plain(f"• Iscrizioni: {LINK} &amp; altro"), "• Iscrizioni: modulo d'iscrizione & altro")
        self.assertEqual(to_plain("Tom & Jerry"), "Tom & Jerry")


class TestLengthAndTruncation(unittest.TestCase):
    def test_visible_length_skips_tags_and_counts_utf16(self):
        self.assertEqual(visible_length('<b>ab</b> &amp; <a href="https://x.it">c</a>'), 6)
        self.assertEqual(visible_length("😀a"), 3)

    def test_short_text_is_untouched(self):
        self.assertEqual(truncate_html(LINK, 100), LINK)

    def test_cut_inside_a_link_closes_it(self):
        text = "Info: " + LINK + " fine"
        cut = truncate_html(text, 12)
        self.assertEqual(cut, 'Info: <a href="https://docs.google.com/forms/d/abc/viewform?usp=sf&amp;x=1">mod...</a>')
        self.assertEqual(visible_length(cut), 12)

    def test_cut_never_splits_an_entity_or_a_tag(self):
        text = "<b>Titolo</b> &amp;&amp;&amp; " + LINK
        for limit in range(4, 30):
            with self.subTest(limit=limit):
                cut = truncate_html(text, limit)
                self.assertLessEqual(visible_length(cut), limit)
                self.assertEqual(cut.count("<a "), cut.count("</a>"))
                self.assertEqual(cut.count("<b>"), cut.count("</b>"))
                self.assertNotRegex(cut, r"&[a-z]*\.\.\.")

    def test_a_link_just_before_the_cut_is_left_out_whole(self):
        cut = truncate_html("abcdef" + LINK, 9)
        self.assertEqual(cut, "abcdef...")

    def test_emoji_counts_two_units(self):
        self.assertEqual(truncate_html("😀😀😀😀", 7), "😀😀...")


class TestFromTelegram(unittest.TestCase):
    def test_text_links_and_mentions_become_links_and_bare_urls_stay(self):
        text = "Iscrizioni: modulo 😀 & <3 https://x.it Mario"
        entities = [
            text_link(text, "modulo", FORM),
            MessageEntity(MessageEntity.URL, text.index("https"), 12),
            MessageEntity(MessageEntity.BOLD, 0, 5),
            MessageEntity(MessageEntity.TEXT_MENTION, len(text.encode("utf-16-le")) // 2 - 5, 5, user=User(7, "M", False)),
        ]
        self.assertEqual(
            entities_to_html(text, entities),
            f'Iscrizioni: <a href="{FORM.replace("&", "&amp;")}">modulo</a> 😀 &amp; &lt;3 https://x.it '
            '<a href="tg://user?id=7">Mario</a>',
        )

    def test_offsets_after_an_emoji(self):
        text = "😀😀 qui il link"
        self.assertEqual(entities_to_html(text, [text_link(text, "link", "https://z.it")]),
                         '😀😀 qui il <a href="https://z.it">link</a>')

    def test_url_with_quotes_is_escaped(self):
        text = "vai qui"
        html_text = entities_to_html(text, [text_link(text, "qui", 'https://x.it/?q="a"&b=<c>')])
        self.assertEqual(html_text, 'vai <a href="https://x.it/?q=&quot;a&quot;&amp;b=&lt;c&gt;">qui</a>')
        self.assertEqual(sanitize_rich_text(html_text), html_text)

    def test_message_html_reads_text_then_caption(self):
        self.assertEqual(message_html(make_message(text="a & b")), "a &amp; b")
        caption = "Dettagli: form"
        msg = make_message(caption=caption, caption_entities=[text_link(caption, "form", "https://f.it")])
        self.assertEqual(message_html(msg), 'Dettagli: <a href="https://f.it">form</a>')
        self.assertEqual(message_html(make_message()), "")
        self.assertEqual(message_html(None), "")

    def test_command_prefix_is_removed_and_offsets_stay_right(self):
        text = "/event_edit_extra@GdG_bot 12 • Iscrizioni: modulo"
        msg = make_message(text=text, entities=[text_link(text, "modulo", "https://f.it")])
        self.assertEqual(command_argument_html(msg), '12 • Iscrizioni: <a href="https://f.it">modulo</a>')
        self.assertEqual(strip_command("/ep"), "")


if __name__ == "__main__":
    unittest.main()

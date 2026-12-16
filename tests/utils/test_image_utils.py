import io
import os
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from tests.support.db import reminder_event
from tests.support.images import image_bytes, image_file, make_image
from utils.image_utils import (
    MAX_PHOTO_DIMENSION_SUM,
    MAX_PHOTO_FILE_SIZE,
    MAX_PHOTO_SINGLE_DIMENSION,
    RECAP_COLLAGE_MAX_BYTES,
    RECAP_COLLAGE_MAX_DIM,
    build_horizontal_collage,
    compress_existing_image_file,
    compress_image_to_bytes,
    create_collage,
    create_collage_from_bytes,
    STORY_HEIGHT,
    STORY_IMAGE_BANDS,
    STORY_MARGIN,
    _fit_story_layout,
    _measure,
    _story_font,
    _story_text,
    _wrap_to_width,
    create_story_image,
    move_image_locally,
    pad_to_aspect,
    save_compressed_image,
)


class TempDirMixin:
    def setUp(self):
        super().setUp()
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.temp_dir = temp_dir.name


class TestImageCompression(TempDirMixin, unittest.TestCase):
    def test_compress_image_to_bytes_dimensions_enforcement(self):
        compressed_bytes = compress_image_to_bytes(make_image(6000, 5000))
        self.assertIsNotNone(compressed_bytes)

        res_img = Image.open(io.BytesIO(compressed_bytes))
        self.assertLessEqual(res_img.width + res_img.height, MAX_PHOTO_DIMENSION_SUM)
        self.assertLessEqual(max(res_img.width, res_img.height), MAX_PHOTO_SINGLE_DIMENSION)
        self.assertLessEqual(len(compressed_bytes), MAX_PHOTO_FILE_SIZE)

    def test_compress_image_to_bytes_target_size_enforcement(self):
        small_target = 50 * 1024
        compressed_bytes = compress_image_to_bytes(make_image(2000, 2000), target_max_bytes=small_target)
        self.assertIsNotNone(compressed_bytes)
        self.assertLessEqual(len(compressed_bytes), small_target)

    def test_save_compressed_image(self):
        out_path = os.path.join(self.temp_dir, "compressed.jpg")
        saved_path = save_compressed_image(make_image(5500, 4500), out_path)
        self.assertEqual(saved_path, out_path)
        self.assertTrue(os.path.exists(out_path))

        with Image.open(out_path) as im:
            self.assertLessEqual(im.width + im.height, MAX_PHOTO_DIMENSION_SUM)
            self.assertLessEqual(max(im.width, im.height), MAX_PHOTO_SINGLE_DIMENSION)
        self.assertLessEqual(os.path.getsize(out_path), MAX_PHOTO_FILE_SIZE)

    def test_compress_existing_image_file(self):
        img_path = image_file(self.temp_dir, "oversized.jpg", 6000, 5000)

        res_path = compress_existing_image_file(img_path, max_dim_sum=4000, max_single_dim=2500,
                                                target_max_bytes=100 * 1024)
        self.assertEqual(res_path, img_path)

        with Image.open(img_path) as im:
            self.assertLessEqual(im.width + im.height, 4000)
            self.assertLessEqual(max(im.width, im.height), 2500)
        self.assertLessEqual(os.path.getsize(img_path), 100 * 1024)

    def test_create_collage_compresses_and_enforces_dimensions(self):
        paths = [image_file(self.temp_dir, f"img_{i}.jpg", 3000, 2500, (i * 40, 50, 100)) for i in range(5)]
        collage_path = create_collage(paths, self.temp_dir, "07-10-2026")
        self.assertIsNotNone(collage_path)
        self.assertTrue(os.path.exists(collage_path))

        with Image.open(collage_path) as im:
            self.assertLessEqual(im.width + im.height, MAX_PHOTO_DIMENSION_SUM)
            self.assertLessEqual(max(im.width, im.height), MAX_PHOTO_SINGLE_DIMENSION)
        self.assertLessEqual(os.path.getsize(collage_path), MAX_PHOTO_FILE_SIZE)

    def test_create_collage_is_capped_for_a_light_upload(self):
        paths = [image_file(self.temp_dir, f"night_{i}.jpg", 1500, 2000, (i * 25, 80, 160)) for i in range(9)]
        collage_path = create_collage(paths, self.temp_dir, "06-11-2026")

        with Image.open(collage_path) as im:
            self.assertLessEqual(max(im.width, im.height), RECAP_COLLAGE_MAX_DIM)
            self.assertTrue(im.info.get("progressive") or im.info.get("progression"))
        self.assertLessEqual(os.path.getsize(collage_path), RECAP_COLLAGE_MAX_BYTES)

    def test_compress_picks_highest_quality_under_target(self):
        noisy = Image.effect_noise((1200, 900), 60).convert("RGB")
        target = 450_000  # this noise is ~340 KB at q40 and ~630 KB at q85
        data = compress_image_to_bytes(noisy, target_max_bytes=target)

        self.assertLessEqual(len(data), target)
        self.assertGreater(len(data), target * 0.6)  # not overshooting far below the target
        with Image.open(io.BytesIO(data)) as im:
            self.assertEqual(im.size, (1200, 900))
            self.assertTrue(im.info.get("progressive") or im.info.get("progression"))

    def test_create_collage_from_bytes_compresses(self):
        collage_bytes = create_collage_from_bytes([image_bytes(2500, 2000, (i * 50, 100, 150)) for i in range(4)])
        self.assertIsNotNone(collage_bytes)

        with Image.open(io.BytesIO(collage_bytes)) as im:
            self.assertLessEqual(im.width + im.height, MAX_PHOTO_DIMENSION_SUM)
            self.assertLessEqual(max(im.width, im.height), MAX_PHOTO_SINGLE_DIMENSION)
        self.assertLessEqual(len(collage_bytes), MAX_PHOTO_FILE_SIZE)


class TestCollage(unittest.TestCase):
    def test_build_horizontal_collage_proportions_and_dimensions(self):
        collage_bytes = create_collage_from_bytes([
            image_bytes(200, 300, (255, 0, 0)),  # aspect ratio 2/3
            image_bytes(400, 500, (0, 255, 0)),  # aspect ratio 4/5
            image_bytes(300, 400, (0, 0, 255)),  # aspect ratio 3/4
        ])
        self.assertIsNotNone(collage_bytes)

        collage_img = Image.open(io.BytesIO(collage_bytes))
        avg_height = int((300 + 500 + 400) / 3)  # 400
        self.assertEqual(collage_img.height, avg_height)

        expected_total_width = int(200 * (400 / 300)) + int(400 * (400 / 500)) + int(300 * (400 / 400))
        self.assertEqual(collage_img.width, expected_total_width)

    def test_build_collage_multi_row_wrap(self):
        images = [make_image(100, 100, color=(i * 20, i * 20, i * 20)) for i in range(5)]

        # Wrap at 2 per row -> 3 rows (2, 2, 1)
        collage = build_horizontal_collage(images, max_per_row=2)
        self.assertIsNotNone(collage)
        self.assertEqual(collage.height, 300)  # 3 rows of height 100
        self.assertEqual(collage.width, 200)  # widest row is 2 * 100

        # Wrap at 3 per row -> 2 rows (3, 2)
        collage = build_horizontal_collage(images, max_per_row=3)
        self.assertIsNotNone(collage)
        self.assertEqual(collage.height, 200)  # 2 rows of height 100
        self.assertEqual(collage.width, 300)  # widest row is 3 * 100

    def test_create_collage_from_bytes_single_and_empty(self):
        self.assertIsNone(create_collage_from_bytes([]))
        self.assertIsNone(create_collage_from_bytes(None))

        b1 = image_bytes(100, 100, (10, 20, 30))
        self.assertEqual(create_collage_from_bytes([b1]), b1)


class TestMoveImageLocally(TempDirMixin, unittest.TestCase):
    def test_move_image_locally(self):
        old_dir = os.path.join(self.temp_dir, "2026", "09", "08")
        os.makedirs(old_dir, exist_ok=True)
        img_path = os.path.join(old_dir, "test.jpg")
        with open(img_path, "w") as f:
            f.write("data")

        # Move to new date
        new_path = move_image_locally(img_path, self.temp_dir, "09-09-2026")
        expected_path = os.path.join(self.temp_dir, "2026", "09", "09", "test.jpg")
        self.assertEqual(new_path, expected_path)
        self.assertTrue(os.path.exists(expected_path))
        self.assertFalse(os.path.exists(img_path))
        # The old, now empty directory is cleaned up
        self.assertFalse(os.path.exists(old_dir))

        # Move same path -> noop
        self.assertEqual(move_image_locally(new_path, self.temp_dir, "09-09-2026"), expected_path)

        # Move non-existent file -> None
        self.assertIsNone(move_image_locally("/non/existent/file.jpg", self.temp_dir, "09-09-2026"))
        self.assertIsNone(move_image_locally(None, self.temp_dir, "09-09-2026"))


class TestPadToAspect(TempDirMixin, unittest.TestCase):
    def padded_size(self, width, height, **kwargs):
        source = image_file(self.temp_dir, f"src_{width}x{height}.jpg", width, height)
        result = pad_to_aspect(source, **kwargs)
        self.addCleanup(lambda: os.path.exists(result) and os.remove(result))
        self.assertTrue(result.endswith(".jpg"))
        self.assertNotEqual(result, source)
        with Image.open(result) as image:
            return image.size

    def test_result_is_exactly_two_to_one_and_at_least_min_size(self):
        for width, height in [(300, 600), (600, 300), (800, 800), (4000, 1000), (3001, 777), (100, 100)]:
            with self.subTest(size=(width, height)):
                w, h = self.padded_size(width, height)
                self.assertEqual(w, 2 * h)
                self.assertGreaterEqual(w, 2160)
                self.assertGreaterEqual(h, 1080)

    def test_large_images_keep_their_resolution(self):
        w, h = self.padded_size(5000, 4000)
        self.assertEqual((w, h), (8000, 4000))

    def test_custom_ratio(self):
        w, h = self.padded_size(500, 500, ratio=1.5, min_size=(300, 200))
        self.assertEqual((w, h), (750, 500))

    def test_source_is_untouched_and_foreground_is_centred(self):
        source = image_file(self.temp_dir, "tall.jpg", 300, 600, color=(255, 0, 0))
        result = pad_to_aspect(source)
        self.addCleanup(os.remove, result)
        with Image.open(result) as image:
            centre = image.getpixel((image.width // 2, image.height // 2))
        self.assertGreater(centre[0], 200)
        self.assertLess(centre[2], 60)
        with Image.open(source) as original:
            self.assertEqual(original.size, (300, 600))



class TestStoryImageName(TempDirMixin, unittest.TestCase):
    """The event id in the story file name lets a permanent deletion find the event's stories."""

    EVENT = {"title": "Titolo", "system": "D&D", "seats": "3/3", "normalized_date": "28-10-2026"}

    def test_name_carries_the_event_id(self):
        path = create_story_image({**self.EVENT, "id": 42}, None, self.temp_dir)
        self.assertTrue(os.path.basename(path).startswith("story_42_"))
        self.assertTrue(os.path.isfile(path))

    def test_name_without_an_id(self):
        path = create_story_image(dict(self.EVENT), None, self.temp_dir)
        self.assertRegex(os.path.basename(path), r"^story_[0-9a-f-]{36}\.jpg$")


# Event #354: long Dettagli (one line was a URL) and a portrait image left no room for the description
LONG_STORY_CONTENT = {
    "title": "The Five Stages of Christmas",
    "details": [("🗓️ Data:", "Venerdì 25-12-2026 20:45"), ("🎲 Sistema:", "Chamber larp"), ("🪑 Posti:", "10")],
    "extra": _story_text(
        "• Formato: chamber larp, nessuna preparazione richiesta\n• Partecipazione gratuita\n"
        "• Prenotazione solo su Eventbrite: https://www.eventbrite.it/e/the-five-stages-of-christmas-tickets-2006555809441\n"
        "• Dress code: maglione natalizio iconico o abito da gala\n"
        "• Cibo: se vuoi porta qualcosa da condividere e fai sapere al master eventuali allergeni"),
    "desc": ("Un Larp a Torino la sera di Natale? Certo che sì! 🎄\nImmaginate la classica commedia romantica delle "
             "feste: una cittadina americana, un gala di beneficenza, equivoci esilaranti, dichiarazioni d'amore sotto "
             "la neve e l'inevitabile lieto fine. 🎬❤️\nIn 10 metteremo in scena cinque versioni dello stesso film "
             "natalizio, ognuna con una coppia protagonista diversa. Di Anne Marchadier e Mo Holkar, nominato ai "
             "Belgian Larp Awards 2024 e 2025! 🏆"),
}
PORTRAIT = (940, 1254)


def _bottom(top, ops):
    return max(top + y + round(font.size * 1.25) for _, y, _, font, _ in ops)


def _drawn_text(ops):
    return "\n".join(text for _, _, text, _, _ in ops)


class TestStoryTextWrapping(unittest.TestCase):
    FONT = _story_font(False, 40)

    def test_no_line_is_wider_than_the_box(self):
        text = "Immaginate la classica commedia romantica delle feste: una cittadina americana, un gala 🎬❤️ " * 4
        lines = _wrap_to_width(text, self.FONT, 500)
        self.assertGreater(len(lines), 4)
        for line in lines:
            self.assertLessEqual(_measure(line, self.FONT), 500)

    def test_explicit_newlines_and_blank_lines_are_kept(self):
        self.assertEqual(_wrap_to_width("Uno\n\nDue", self.FONT, 900), ["Uno", None, "Due"])

    def test_a_word_wider_than_the_line_is_split(self):
        url = "https://www.eventbrite.it/e/the-five-stages-of-christmas-tickets-2006555809441"
        lines = _wrap_to_width(url, self.FONT, 300)
        self.assertGreater(len(lines), 1)
        self.assertEqual("".join(lines), url)
        for line in lines:
            self.assertLessEqual(_measure(line, self.FONT), 300)


class TestStoryText(unittest.TestCase):
    def test_urls_and_the_colon_before_them_are_dropped(self):
        self.assertEqual(_story_text("• Biglietti: https://example.com/x?a=1&amp;b=2\n• Gratis"),
                         "• Biglietti\n• Gratis")

    def test_a_line_that_was_only_a_url_disappears(self):
        self.assertEqual(_story_text("Prima\nhttps://example.com\nDopo"), "Prima\nDopo")

    def test_links_keep_their_text(self):
        self.assertEqual(_story_text('Vedi il <a href="https://example.com">topic</a>.'), "Vedi il topic.")


class TestStoryLayout(unittest.TestCase):
    def test_long_event_fits_with_its_description(self):
        image_height, top, ops = _fit_story_layout(LONG_STORY_CONTENT, PORTRAIT)
        self.assertLessEqual(_bottom(top, ops), STORY_HEIGHT - STORY_MARGIN)
        drawn = _drawn_text(ops)
        self.assertIn("Belgian Larp Awards", drawn)
        self.assertIn("allergeni", drawn)
        self.assertNotIn("http", drawn)
        self.assertNotIn("…", drawn)
        self.assertEqual(image_height, int(STORY_HEIGHT * STORY_IMAGE_BANDS[0]))

    def test_huge_description_shrinks_the_image_then_is_cut(self):
        content = {**LONG_STORY_CONTENT, "desc": "Una frase lunga per riempire la storia. " * 120}
        image_height, top, ops = _fit_story_layout(content, PORTRAIT)
        self.assertEqual(image_height, int(STORY_HEIGHT * STORY_IMAGE_BANDS[-1]))
        self.assertLessEqual(_bottom(top, ops), STORY_HEIGHT - STORY_MARGIN)
        self.assertTrue(ops[-1][2].endswith("…"))
        drawn = _drawn_text(ops)
        for text in ("The Five Stages of Christmas", "Chamber larp", "Dettagli", "allergeni"):
            self.assertIn(text, drawn)

    def test_labels_never_overlap_their_values(self):
        _, _, ops = _fit_story_layout(LONG_STORY_CONTENT, PORTRAIT)
        label = next(op for op in ops if op[2] == "🎲 Sistema:")
        value = next(op for op in ops if op[2] == "Chamber larp")
        self.assertLess(label[0] + _measure(label[2], label[3]), value[0])


class TestStoryImage(TempDirMixin, unittest.TestCase):
    def test_long_event_with_a_portrait_image(self):
        source = image_file(self.temp_dir, "portrait.jpg", *PORTRAIT)
        event = {"id": 354, "title": LONG_STORY_CONTENT["title"], "date": "Venerdì 25-12-2026 20:45",
                 "system": "Chamber larp", "max_seats": 10, "normalized_date": "25-12-2026",
                 "extra_info": "• Partecipazione gratuita\n• Eventbrite: https://example.com/e/1",
                 "description": LONG_STORY_CONTENT["desc"]}
        path = create_story_image(event, source, self.temp_dir)
        with Image.open(path) as image:
            self.assertEqual(image.size, (1080, STORY_HEIGHT))


class TestReminderStory(TempDirMixin, unittest.TestCase):
    def test_a_reminder_story_shows_only_its_dates(self):
        reminder = reminder_event(date="Sabato 12-12-2026", normalized_date="12-12-2026", end_date="Lunedì 14-12-2026",
                                  normalized_end_date="14-12-2026", id=7)
        with patch("utils.image_utils._fit_story_layout", wraps=_fit_story_layout) as layout:
            path = create_story_image(reminder, None, self.temp_dir)
        self.assertTrue(os.path.isfile(path))
        content = layout.call_args.args[0]
        self.assertEqual(content["title"], "📌 Promemoria: Natale in Gilda!")
        self.assertEqual(content["details"], [("🗓️ Quando:", "Dal Sabato 12-12-2026 al Lunedì 14-12-2026")])


if __name__ == "__main__":
    unittest.main()

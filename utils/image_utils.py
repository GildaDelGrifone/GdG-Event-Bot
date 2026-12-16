import os
import re
import shutil
import uuid
import io
from PIL import Image, ImageFilter, ImageOps, ImageFont
from pilmoji import Pilmoji
from pilmoji import getsize as pilmoji_getsize
import logging
import tempfile
import textwrap
from datetime import datetime
from functools import lru_cache
from utils.rich_text import to_plain
from core import config
from core.config import FONTS_DIR, MAX_EVENTS_PER_ROW
from utils.event_kinds import is_reminder
from utils.templates.common import ASSOCIATION_ADDRESS
from utils.templates.reminder import (
    REMINDER_STORY_DATE_LABEL, format_recap_story_reminder_line, format_reminder_dates, reminder_story_title,
)

logger = logging.getLogger(__name__)

# Telegram sendPhoto requirements:
# 1. Total width + height <= 10000 px (Bad Request: PHOTO_INVALID_DIMENSIONS).
# 2. Width <= 10000 px, Height <= 10000 px.
# 3. Ratio max(w, h) / min(w, h) <= 20.
# 4. Max file size: 10 MB.
# Safe operational limits for GdG recap collages:
MAX_PHOTO_DIMENSION_SUM = 8500
MAX_PHOTO_SINGLE_DIMENSION = 5000
MAX_PHOTO_FILE_SIZE = 1_800_000  # ~1.8 MB
# The recap collage only needs to look good in Telegram (shown at <= 2560 px), as the article cover (resized to
# 1600 px) and in the story (1080 px). Kept small so the upload stays light: a 1.7 MB 5000 px collage timed out.
RECAP_COLLAGE_MAX_DIM = 2048
RECAP_COLLAGE_MAX_BYTES = 350_000
RECAP_COLLAGE_QUALITY = 80
MIN_JPEG_QUALITY = 40

def get_daily_dir(base_dir, date_str=None):
    if date_str:
        try:
            # Expected format DD-MM-YYYY
            parts = date_str.split('-')
            if len(parts) == 3:
                d, m, y = parts
                target_date = datetime(int(y), int(m), int(d))
            else:
                target_date = datetime.now()
        except Exception:
            target_date = datetime.now()
    else:
        target_date = datetime.now()
        
    daily_dir = os.path.join(base_dir, target_date.strftime("%Y"), target_date.strftime("%m"), target_date.strftime("%d"))
    if not os.path.exists(daily_dir):
        os.makedirs(daily_dir)
    return daily_dir

def save_image_locally(image_bytes, data_dir, date_str=None):
    try:
        daily_dir = get_daily_dir(data_dir, date_str)
        filename = f"event_{uuid.uuid4()}.jpg"
        filepath = os.path.join(daily_dir, filename)
        with open(filepath, 'wb') as f:
            f.write(image_bytes)
        return filepath
    except Exception as e:
        logger.error(f"Error saving image: {e}")
        return None

def delete_local_image(filepath):
    try:
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
    except Exception as e:
        logger.error(f"Error deleting image {filepath}: {e}")

def move_image_locally(current_path, data_dir, date_str=None):
    if not current_path or not os.path.exists(current_path):
        logger.warning(f"Cannot move image: file does not exist at {current_path}")
        return None
    try:
        daily_dir = get_daily_dir(data_dir, date_str)
        filename = os.path.basename(current_path)
        new_filepath = os.path.join(daily_dir, filename)

        # If the destination path is the exact same path, nothing to move
        if os.path.abspath(current_path) == os.path.abspath(new_filepath):
            return new_filepath

        shutil.move(current_path, new_filepath)

        # Clean up old directory if empty
        old_dir = os.path.dirname(os.path.abspath(current_path))
        try:
            curr = old_dir
            base_abs = os.path.abspath(data_dir)
            while curr != base_abs and os.path.exists(curr) and not os.listdir(curr):
                parent = os.path.dirname(curr)
                os.rmdir(curr)
                curr = parent
        except OSError:
            pass

        return new_filepath
    except Exception as e:
        logger.error(f"Error moving image {current_path} to {daily_dir}: {e}")
        return None

def build_horizontal_collage(images, max_per_row=None):
    """
    Given a list of PIL Image objects, resizes them proportionally to their average height
    and stitches them into rows if the number of images exceeds max_per_row.
    """
    if not images:
        return None
    if len(images) == 1:
        im = images[0]
        if im.mode != 'RGB':
            im = im.convert('RGB')
        return im

    processed_images = []
    for im in images:
        try:
            im = ImageOps.exif_transpose(im)
        except Exception as e:
            logger.debug(f"Could not apply EXIF orientation: {e}")
        if im.mode != 'RGB':
            im = im.convert('RGB')
        processed_images.append(im)

    widths, heights = zip(*(i.size for i in processed_images))
    avg_height = max(1, int(sum(heights) / len(processed_images)))

    # Resize images so they all have the exact same height (the average height),
    # allowing their widths to adjust naturally.
    resized_images = []
    for im in processed_images:
        new_width = max(1, int(im.width * (avg_height / im.height)))
        resized_images.append(im.resize((new_width, avg_height), Image.Resampling.LANCZOS))

    if max_per_row is None:
        max_per_row = MAX_EVENTS_PER_ROW if MAX_EVENTS_PER_ROW > 0 else 4

    if not max_per_row or max_per_row <= 0:
        max_per_row = len(resized_images)

    rows = []
    for i in range(0, len(resized_images), max_per_row):
        rows.append(resized_images[i:i + max_per_row])

    row_widths = [sum(im.width for im in row) for row in rows]
    total_width = max(row_widths)
    total_height = len(rows) * avg_height

    collage = Image.new('RGB', (total_width, total_height))

    y_offset = 0
    for i, row in enumerate(rows):
        # Center row horizontally if shorter than max row
        x_offset = (total_width - row_widths[i]) // 2
        for im in row:
            collage.paste(im, (x_offset, y_offset))
            x_offset += im.width
        y_offset += avg_height

    return collage

def _encode_jpeg(image, quality):
    """Progressive, optimized JPEG with 4:2:0 chroma subsampling: ~5-7% smaller than baseline at the same quality."""
    buf = io.BytesIO()
    image.save(buf, format='JPEG', quality=quality, optimize=True, progressive=True, subsampling=2)
    return buf.getvalue()


def compress_image_to_bytes(
    image,
    max_dim_sum=MAX_PHOTO_DIMENSION_SUM,
    max_single_dim=MAX_PHOTO_SINGLE_DIMENSION,
    target_max_bytes=MAX_PHOTO_FILE_SIZE,
    initial_quality=85
):
    """
    Compresses and resizes a PIL Image so that:
    1. Sum of width + height does not exceed max_dim_sum (Telegram limit is 10,000 px).
    2. Neither width nor height exceeds max_single_dim.
    3. File size does not exceed target_max_bytes via progressive JPEG quality reduction
       and downscaling if necessary.
    Returns:
        bytes: Compressed JPEG bytes, or None on failure.
    """
    if not image:
        return None

    try:
        cur_img = image
        if cur_img.mode != 'RGB':
            cur_img = cur_img.convert('RGB')

        # 1. Enforce Telegram dimension limits
        w, h = cur_img.width, cur_img.height
        scale = 1.0
        if (w + h) > max_dim_sum:
            scale = min(scale, max_dim_sum / (w + h))
        if max(w, h) > max_single_dim:
            scale = min(scale, max_single_dim / max(w, h))

        if scale < 1.0:
            new_w = max(1, int(w * scale))
            new_h = max(1, int(h * scale))
            cur_img = cur_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            logger.info(f"Image resized from {w}x{h} to {new_w}x{new_h} (sum: {new_w + new_h}) to satisfy Telegram photo dimension constraints.")

        # 2. Highest quality that fits target_max_bytes (binary search), progressive 4:2:0 JPEG
        best_bytes = _encode_jpeg(cur_img, initial_quality)
        if len(best_bytes) <= target_max_bytes:
            return best_bytes
        low, high, fitting = MIN_JPEG_QUALITY, initial_quality - 1, None
        while low <= high:
            q = (low + high) // 2
            data = _encode_jpeg(cur_img, q)
            if len(data) <= target_max_bytes:
                fitting, low = (q, data), q + 1
            else:
                best_bytes, high = data, q - 1
        if fitting:
            logger.info(f"Image compressed at quality {fitting[0]} ({len(fitting[1])} bytes, target <= {target_max_bytes}).")
            return fitting[1]

        # 3. Still too big at the minimum quality: downscale iteratively
        while (cur_img.width > 600 and cur_img.height > 600) and len(best_bytes) > target_max_bytes:
            cur_img = cur_img.resize(
                (max(1, int(cur_img.width * 0.8)), max(1, int(cur_img.height * 0.8))),
                Image.Resampling.LANCZOS
            )
            for q in [65, 45, 30]:
                data = _encode_jpeg(cur_img, q)
                best_bytes = data
                if len(data) <= target_max_bytes:
                    logger.info(f"Image downscaled to {cur_img.width}x{cur_img.height} and compressed at quality {q} ({len(data)} bytes).")
                    return data

        return best_bytes

    except Exception as e:
        logger.error(f"Error compressing image: {e}")
        return None

def save_compressed_image(
    image,
    filepath,
    max_dim_sum=MAX_PHOTO_DIMENSION_SUM,
    max_single_dim=MAX_PHOTO_SINGLE_DIMENSION,
    target_max_bytes=MAX_PHOTO_FILE_SIZE,
    initial_quality=85
):
    """
    Compresses a PIL Image and saves it as JPEG to filepath.
    """
    try:
        data = compress_image_to_bytes(
            image,
            max_dim_sum=max_dim_sum,
            max_single_dim=max_single_dim,
            target_max_bytes=target_max_bytes,
            initial_quality=initial_quality
        )
        if not data:
            return None
        with open(filepath, 'wb') as f:
            f.write(data)
        return filepath
    except Exception as e:
        logger.error(f"Error saving compressed image to {filepath}: {e}")
        return None

def compress_existing_image_file(
    filepath,
    max_dim_sum=MAX_PHOTO_DIMENSION_SUM,
    max_single_dim=MAX_PHOTO_SINGLE_DIMENSION,
    target_max_bytes=MAX_PHOTO_FILE_SIZE
):
    """
    Compresses an existing image file on disk in-place.
    """
    if not filepath or not os.path.exists(filepath):
        return None
    try:
        with Image.open(filepath) as im:
            data = compress_image_to_bytes(
                im,
                max_dim_sum=max_dim_sum,
                max_single_dim=max_single_dim,
                target_max_bytes=target_max_bytes
            )
        if data:
            with open(filepath, 'wb') as f:
                f.write(data)
            return filepath
    except Exception as e:
        logger.error(f"Error compressing existing image file {filepath}: {e}")
    return None

def create_collage(image_paths, output_dir, date_str=None):
    if not image_paths:
        return None
    
    try:
        images = []
        for p in image_paths:
            if p and os.path.exists(p):
                images.append(Image.open(p))
        if not images:
            return None
            
        collage = build_horizontal_collage(images)
        if not collage:
            return None
            
        daily_dir = get_daily_dir(output_dir, date_str)
        filename = f"collage_{uuid.uuid4()}.jpg"
        filepath = os.path.join(daily_dir, filename)
        return save_compressed_image(
            collage, filepath, max_single_dim=RECAP_COLLAGE_MAX_DIM,
            target_max_bytes=RECAP_COLLAGE_MAX_BYTES, initial_quality=RECAP_COLLAGE_QUALITY,
        )
    except Exception as e:
        logger.error(f"Error creating collage: {e}")
        return None

def create_collage_from_bytes(images_bytes_list):
    """
    Given a list of image byte arrays, creates a single horizontal collage
    and returns the resulting JPEG image as bytes.
    """
    if not images_bytes_list:
        return None
    if len(images_bytes_list) == 1:
        return images_bytes_list[0]

    try:
        images = []
        for b in images_bytes_list:
            if b:
                images.append(Image.open(io.BytesIO(b)))
        if not images:
            return None

        collage = build_horizontal_collage(images)
        if not collage:
            return None

        return compress_image_to_bytes(collage, initial_quality=95)
    except Exception as e:
        logger.error(f"Error creating collage from bytes: {e}")
        return None

def pad_to_aspect(path, ratio=2.0, min_size=(2160, 1080)):
    """Writes a temporary JPEG of the image centred on a blurred, enlarged copy of itself so the result has exactly
    the given width:height ratio (and is at least min_size). Returns the temp file path; the caller deletes it."""
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")

    width, height = image.size
    if width / height >= ratio:
        canvas_w, canvas_h = width, width / ratio
    else:
        canvas_w, canvas_h = height * ratio, height
    scale = max(1.0, min_size[0] / canvas_w, min_size[1] / canvas_h)
    canvas_h = int(round(canvas_h * scale))
    canvas_w = int(round(canvas_h * ratio))  # derived from the height so the ratio stays exact

    canvas = ImageOps.fit(image, (canvas_w, canvas_h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(radius=30))
    fit = min(canvas_w / width, canvas_h / height)
    foreground = image.resize((max(1, int(round(width * fit))), max(1, int(round(height * fit)))), Image.LANCZOS)
    canvas.paste(foreground, ((canvas_w - foreground.width) // 2, (canvas_h - foreground.height) // 2))

    handle = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
    handle.close()
    canvas.save(handle.name, "JPEG", quality=90)
    return handle.name


STORY_WIDTH, STORY_HEIGHT = 1080, 1920
STORY_MARGIN = 60
# Font sizes at scale 1; every size shrinks together until the text fits under the image
STORY_BASE_SIZES = {"title": 56, "label": 40, "value": 40, "extra": 36, "desc": 34}
STORY_SCALES = tuple(round(1 - 0.05 * i, 2) for i in range(9))  # 1.0 ... 0.6
# Share of the canvas height the event image may take, tried in order when the text does not fit
STORY_IMAGE_BANDS = (0.55, 0.50, 0.45, 0.40)
STORY_ELLIPSIS = "…"
_STORY_URL_RE = re.compile(r"https?://\S+")


def _story_text(value):
    """Plain text for the story: links are not clickable in an image, so bare URLs are dropped."""
    lines = []
    for line in to_plain(value).split("\n"):
        cleaned = _STORY_URL_RE.sub("", line).rstrip()
        if cleaned != line.rstrip():
            cleaned = cleaned.rstrip(" :-–—")  # "Biglietti: https://..." -> "Biglietti"
            if not cleaned.strip(" •"):
                continue  # the line was only a URL
        lines.append(cleaned)
    return "\n".join(lines).strip()


@lru_cache(maxsize=8192)
def _measure(text, font):
    """Rendered width in pixels, emoji included (they are drawn as font.size wide squares).

    Cached: pilmoji's emoji parsing is slow, and the layout measures the same words at every scale it tries."""
    return pilmoji_getsize(text, font)[0]


def _split_long_word(word, font, max_width):
    """Chunks of a word wider than the line, each as long as fits (at least one character)."""
    chunks = []
    while word and _measure(word, font) > max_width:
        cut = 1
        while cut < len(word) and _measure(word[:cut + 1], font) <= max_width:
            cut += 1
        chunks.append(word[:cut])
        word = word[cut:]
    return chunks, word


def _wrap_to_width(text, font, max_width):
    """Wraps text by measured width, keeping explicit newlines; None marks a blank line.

    A line's width is the sum of its words' widths plus the spaces, so each word is measured once."""
    space = _measure(" ", font)
    lines = []
    for raw in (text or "").split("\n"):
        raw = raw.strip()
        if not raw:
            lines.append(None)
            continue
        current, current_width = "", 0
        for word in raw.split():
            word_width = _measure(word, font)
            if current and current_width + space + word_width <= max_width:
                current, current_width = f"{current} {word}", current_width + space + word_width
                continue
            if current:
                lines.append(current)
            if word_width > max_width:
                chunks, word = _split_long_word(word, font, max_width)
                lines.extend(chunks)
                word_width = _measure(word, font)
            current, current_width = word, word_width
        if current:
            lines.append(current)
    return lines


@lru_cache(maxsize=64)
def _story_font(bold, size):
    name = "Roboto-Bold.ttf" if bold else "Roboto-Regular.ttf"
    try:
        return ImageFont.truetype(os.path.join(FONTS_DIR, name), size)
    except Exception:
        logger.warning("Could not load custom fonts, using default.")
        return ImageFont.load_default(size)


def _with_ellipsis(line, font, max_width):
    while line and _measure(line + STORY_ELLIPSIS, font) > max_width:
        line = line[:-1]
    return line.rstrip(" ,;:.") + STORY_ELLIPSIS


def _layout_story_text(content, scale, width, max_height=None):
    """Draw operations (x, y, text, font, colour) relative to the text box, and the box height.

    With max_height the description is cut at the last line that fits (ending in "…"); the rest is never cut."""
    sizes = {key: max(12, round(base * scale)) for key, base in STORY_BASE_SIZES.items()}
    fonts = {
        "title": _story_font(True, sizes["title"]), "label": _story_font(True, sizes["label"]),
        "value": _story_font(False, sizes["value"]), "extra": _story_font(False, sizes["extra"]),
        "desc": _story_font(False, sizes["desc"]),
    }
    line_height = {key: round(size * 1.25) for key, size in sizes.items()}
    gap = lambda px: round(px * scale)
    ops, y = [], 0

    def add_lines(lines, key, x, colour, limit=None):
        nonlocal y
        drawn = None  # index in ops of the last line drawn by this call
        for line in lines:
            if line is None:
                y += sizes[key] // 2
                continue
            if limit is not None and y + line_height[key] > limit:
                if drawn is not None:  # mark the cut on the last line that fits
                    last = ops[drawn]
                    ops[drawn] = (last[0], last[1], _with_ellipsis(last[2], fonts[key], width - x), last[3], last[4])
                return True
            drawn = len(ops)
            ops.append((x, y, line, fonts[key], colour))
            y += line_height[key]
        return False

    add_lines(_wrap_to_width(f"📣 {content['title']}", fonts["title"], width), "title", 0, (255, 255, 255))
    y += gap(20)

    details = [(label, value) for label, value in content["details"] if value and value != "N/A"]
    if details:
        label_col = max(_measure(label, fonts["label"]) for label, _ in details) + gap(20)
        for label, value in details:
            row_top = y
            ops.append((0, y, label, fonts["label"], (200, 200, 200)))
            add_lines(_wrap_to_width(str(value), fonts["value"], width - label_col), "value", label_col,
                      (255, 255, 255))
            y = max(y, row_top + line_height["label"]) + gap(10)
        y += gap(10)

    if content["extra"]:
        ops.append((0, y, "🏷️ Dettagli:", fonts["label"], (200, 200, 200)))
        y += line_height["label"]
        add_lines(_wrap_to_width(content["extra"], fonts["extra"], width), "extra", 0, (240, 240, 240))
        y += gap(20)

    truncated = False
    if content["desc"]:
        truncated = add_lines(_wrap_to_width(f"📝 {content['desc']}", fonts["desc"], width), "desc", 0,
                              (220, 220, 220), limit=max_height)
    return ops, y, truncated


def _fit_story_layout(content, image_size):
    """Picks image band and text scale so that everything fits; cuts the description only as a last resort.

    Returns (image_height, text_top, ops)."""
    width = STORY_WIDTH - 2 * STORY_MARGIN
    if image_size:
        natural = int(image_size[1] * (STORY_WIDTH / image_size[0]))
        image_heights = list(dict.fromkeys(min(natural, int(STORY_HEIGHT * band)) for band in STORY_IMAGE_BANDS))
    else:
        image_heights = [None]

    for image_height in image_heights:
        top = image_height + 50 if image_height else 100
        available = STORY_HEIGHT - STORY_MARGIN - top
        for scale in STORY_SCALES:
            ops, height, _ = _layout_story_text(content, scale, width)
            if height <= available:
                return image_height, top, ops

    image_height = image_heights[-1]
    top = image_height + 50 if image_height else 100
    available = STORY_HEIGHT - STORY_MARGIN - top
    ops, height, _ = _layout_story_text(content, STORY_SCALES[-1], width, max_height=available)
    if height > available:
        logger.warning("Story text does not fit even with the description cut; the bottom will be clipped.")
    return image_height, top, ops


def create_story_image(event_data, original_image_path, output_dir):
    try:
        story_img = Image.new('RGB', (STORY_WIDTH, STORY_HEIGHT), color=(20, 20, 20))  # Dark background

        # Host left out for privacy; a reminder shows only its dates (no system, no seats)
        max_s = event_data.get('max_seats')
        if is_reminder(event_data):
            title = reminder_story_title(event_data)
            details = [(REMINDER_STORY_DATE_LABEL, format_reminder_dates(event_data, capitalize=True))]
        else:
            title = event_data.get('title', 'Evento')
            details = [
                ("🗓️ Data:", event_data.get('date', 'N/A')),
                ("🎲 Sistema:", event_data.get('system', 'N/A')),
                ("🪑 Posti:", "Nessun limite" if max_s is None else str(max_s)),
            ]
        content = {
            "title": title,
            "details": details,
            "extra": _story_text(event_data.get('extra_info')),
            "desc": _story_text(event_data.get('description')),
        }

        has_image = bool(original_image_path and os.path.exists(original_image_path))
        if has_image:
            with Image.open(original_image_path) as im:
                image_height, top, ops = _fit_story_layout(content, im.size)
                natural = int(im.height * (STORY_WIDTH / im.width))
                if natural > image_height:
                    # Taller than its band: crop to the band instead of covering the text
                    im_resized = ImageOps.fit(im, (STORY_WIDTH, image_height), Image.Resampling.LANCZOS)
                else:
                    im_resized = im.resize((STORY_WIDTH, natural), Image.Resampling.LANCZOS)
                story_img.paste(im_resized, (0, 0))
        else:
            _, top, ops = _fit_story_layout(content, None)

        with Pilmoji(story_img) as pilmoji:
            for x, y, text, font, colour in ops:
                pilmoji.text((STORY_MARGIN + x, top + y), text, font=font, fill=colour)

        # Save
        daily_dir = get_daily_dir(output_dir, event_data.get('normalized_date'))
        # The event id in the name lets a permanent deletion find the event's stories (utils.night_images.story_prefix)
        event_id = event_data.get('id')
        filename = f"story_{event_id}_{uuid.uuid4()}.jpg" if event_id else f"story_{uuid.uuid4()}.jpg"
        filepath = os.path.join(daily_dir, filename)
        story_img.save(filepath, quality=90)
        return filepath

    except Exception as e:
        logger.error(f"Error creating story image: {e}")
        return None


def create_recap_story_image(events, collage_path, date_str, output_dir):
    try:
        # Instagram Story dimensions
        STORY_WIDTH, STORY_HEIGHT = 1080, 1920
        story_img = Image.new('RGB', (STORY_WIDTH, STORY_HEIGHT), color=(20, 20, 20)) # Dark background
        
        # Process and paste the collage at the top
        if collage_path and os.path.exists(collage_path):
            with Image.open(collage_path) as im:
                # Resize image to fit width, maintaining aspect ratio
                new_height = int(im.height * (STORY_WIDTH / im.width))
                im_resized = im.resize((STORY_WIDTH, new_height), Image.Resampling.LANCZOS)
                
                # Prevent it from taking more than half the screen
                max_img_height = int(STORY_HEIGHT * 0.55)
                if new_height > max_img_height:
                    im_resized = ImageOps.fit(im, (STORY_WIDTH, max_img_height), Image.Resampling.LANCZOS)
                    new_height = max_img_height
                    
                story_img.paste(im_resized, (0, 0))
                y_text_start = new_height + 50
        else:
            y_text_start = 100
            
        # Draw Text
        with Pilmoji(story_img) as pilmoji:
            try:
                font_bold = ImageFont.truetype(os.path.join(FONTS_DIR, "Roboto-Bold.ttf"), 55)
                font_regular = ImageFont.truetype(os.path.join(FONTS_DIR, "Roboto-Regular.ttf"), 45)
                font_small = ImageFont.truetype(os.path.join(FONTS_DIR, "Roboto-Bold.ttf"), 38)
            except Exception:
                logger.warning("Could not load custom fonts, using default.")
                font_bold = ImageFont.load_default()
                font_regular = ImageFont.load_default()
                font_small = ImageFont.load_default()

            margin = 60
            y = y_text_start
            
            # Helper function to draw wrapped text
            def draw_wrapped_text(text, font, max_width_chars, y_pos, x_pos, color=(255, 255, 255)):
                if not text: return y_pos
                raw_lines = text.split('\n')
                for r_line in raw_lines:
                    r_line = r_line.strip()
                    if not r_line:
                        y_pos += int(font.size * 0.5)
                        continue
                    lines = textwrap.wrap(r_line, width=max_width_chars)
                    for line in lines:
                        pilmoji.text((x_pos, y_pos), line, font=font, fill=color)
                        y_pos += font.size + 15
                return y_pos

            # Draw Date
            date_title = f"Proposte del {date_str}"
            pilmoji.text((margin, y), date_title, font=font_bold, fill=(255, 255, 255))
            y += font_bold.size + 40
            
            # Draw Events (reminders after the tables, without seats)
            for ev in sorted(events, key=is_reminder):
                if is_reminder(ev):
                    text_line = format_recap_story_reminder_line(ev)
                    color = (255, 100, 100) if ev.get('status') == 'cancelled' else (220, 220, 220)
                    char_width_val = int((STORY_WIDTH - margin * 2) / (font_regular.size * 0.55))
                    y = draw_wrapped_text(text_line, font_regular, char_width_val, y, margin, color=color)
                    y += 20
                    continue
                sys_str = f" ({ev.get('system')})" if ev.get('system') else ""
                
                booked = int(ev.get('booked_seats', 0) or 0)
                max_s = ev.get('max_seats')
                
                if ev.get('status') == 'cancelled':
                    if max_s is None:
                        seats_display = "0 (Nessun limite)"
                    else:
                        seats_display = f"0/{max_s}"
                    text_line = f"❌ {ev.get('title')}{sys_str} : {seats_display} [ANNULLATO]"
                    color = (255, 100, 100)
                else:
                    if max_s is None:
                        seats_display = "Nessun limite" if booked == 0 else f"Nessun limite (Prenotati: {booked})"
                    else:
                        max_s = int(max_s)
                        avail = max_s - booked
                        if avail <= 0:
                            seats_display = f"0/{max_s} Completo"
                        else:
                            seats_display = f"{avail}/{max_s}"
                    text_line = f"• {ev.get('title')}{sys_str} : {seats_display}"
                    color = (220, 220, 220)
                
                char_width_val = int((STORY_WIDTH - margin * 2) / (font_regular.size * 0.55))
                y = draw_wrapped_text(text_line, font_regular, char_width_val, y, margin, color=color)
                y += 20
                    
            # Draw bottom footer
            footer = f"Ci vediamo alle {config.EVENT_START_TIME}, alla {ASSOCIATION_ADDRESS}!"
            char_width_footer = int((STORY_WIDTH - margin * 2) / (font_small.size * 0.55))
            
            # Always place footer near the bottom
            y_footer = STORY_HEIGHT - 200
            # If the events list is very long and pushes past the footer, let it override or just use the current y
            if y > y_footer - 50:
                y_footer = y + 50
                
            draw_wrapped_text(footer, font_small, char_width_footer, y_footer, margin, color=(255, 200, 100))

        # Save
        daily_dir = get_daily_dir(output_dir, date_str)
        filename = f"recap_story_{uuid.uuid4()}.jpg"
        filepath = os.path.join(daily_dir, filename)
        story_img.save(filepath, quality=90)
        return filepath
        
    except Exception as e:
        logger.error(f"Error creating recap story image: {e}")
        return None

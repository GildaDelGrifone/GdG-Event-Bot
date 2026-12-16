# GdG-Event-Bot

Automated social media and event management bot for **Gilda del Grifone**, a tabletop gaming association based in Turin, Italy.

This application monitors a Telegram channel, extracts event information using **Google Gemini AI**, generates standardized social media graphics (Instagram Stories, Collages), handles live seat bookings via interactive buttons, and publishes recap articles to the **Astro website** (or, optionally, **WordPress**).

---

## Table of Contents
- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration (`.env`)](#configuration-env)
- [Running the Application](#running-the-application)
- [Telegram Commands & Workflow](#telegram-commands--workflow)
  - [1. New Event Flow](#1-new-event-flow)
  - [2. Live Seat Booking & Same-Day Conflict Warnings](#2-live-seat-booking--same-day-conflict-warnings)
  - [3. Daily Recap Flow](#3-daily-recap-flow)
  - [4. Admin Event Editing (Reply Commands)](#4-admin-event-editing-reply-commands)
  - [5. Admin Subscriber Management](#5-admin-subscriber-management)
  - [6. Event Cancellation & Reactivation](#6-event-cancellation--reactivation)
  - [7. Event Overview & Bot Control Commands](#7-event-overview--bot-control-commands)
- [Storage & Folder Structure](#storage--folder-structure)
- [Maintenance & Diagnostic Scripts](#maintenance--diagnostic-scripts)
- [Development & Tests](#development--tests)

---

## Features

- **Automated Telegram Channel Interception:** Listens to the public announcement channel. When an admin posts a message, the bot parses the content with Gemini AI. If confirmed as a bookable event, the bot deletes the raw post and routes it to an admin review chat; non-event announcements, reminders, and notices are left untouched in the channel.
- **Interactive Live Booking System & Same-Day Conflict Warnings:** Published events feature inline `[➕ Prenota]`, `[👥 Lista]`, and `[➖ Annulla]` buttons across both the announcement channel and discussion group. Users can reserve or release seats directly in Telegram; message text updates live to reflect remaining availability, and reply notifications are posted automatically. The `[👥 Lista]` button deep-links to a private DM with the bot (`/start subs_{id}`), providing a full roster of participants without generating chat spam. If a user reserves a seat on multiple valid events on the same day, the bot automatically warns them in chat with links to all conflicting events so they can choose which to keep.
- **Personal Event Overview:** Anyone can ask the bot for the upcoming events (`/event_next`) or only the ones they are booked to (`/event_mine`), in a private chat, in the admin chat or in the discussion group.
- **Event Cancellation:** Admins can cancel any event at any time using a persistent `[Cancel]` button. Cancelled events update live in the channel and are flagged as `[ANNULLATO]` with zero seats in recaps and graphics.
- **Daily Recaps & Multi-Image Collages:** Automatically runs at 16:00 on every day that has events (silent on days without) or on-demand via `/recap_generate`. Stitches event artwork into clean collages (wrapped into multiple rows via `MAX_EVENTS_PER_ROW`) without cropping borders.
- **Instagram Story Generator:** Programmatically builds 1080x1920 Instagram Story cards for individual events and daily recaps using Pillow (handling top banner artwork, dynamic text wrapping, seat counters, and association location footers).
- **Eventbrite Integration (Optional):** Admins can also publish an event on Eventbrite (`[🚀 Publish + Eventbrite]`, `[🎟️ Solo Eventbrite]`, `[🎟️ Pubblica su Eventbrite]` or `/event_publish_eventbrite`). Telegram and Eventbrite share one seat pool: bookings on either side update the other, Eventbrite bookings are polled every few minutes and announced in the discussion group, and edits/cancellations made in Telegram are mirrored on Eventbrite. The bot behaves exactly as before when Eventbrite is not configured.
- **Article Publishing (Astro site or WordPress):** AI writes an Italian recap article embedding event details, Telegram message links, and individual event pictures. With the default `ARTICLE_BACKEND=astro` the article is a Markdown file committed to a draft branch of the website repo (images in Cloudflare R2) and publishing merges the branch; with `ARTICLE_BACKEND=wordpress` it is a WordPress draft with the collage as featured image. Either can be published directly from Telegram.

---

## Requirements

- **Python 3.10+**
- **SQLite 3**
- Telegram Bot token (from `@BotFather`) with admin rights on your public channel
- Google Gemini API key (Google AI Studio)
- For `ARTICLE_BACKEND=astro` (default): a GitHub fine-grained token (Contents read/write on the website repo only) and a Cloudflare R2 bucket with an API token (Object Read & Write)
- For `ARTICLE_BACKEND=wordpress`: a WordPress site with REST API and an Application Password enabled
- (Optional) Meta Developer Account with Instagram Graph API access

---

## Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com/GildaDelGrifone/GdG-Event-Bot.git
   cd GdG-Event-Bot
   ```

2. **Create and activate a virtual environment:**
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
   After pulling a new version, run `pip install -r requirements.txt` again inside the same virtual environment so new dependencies (e.g. `boto3`) are installed.

4. **Set up configuration:**
   ```bash
   cp .env.example .env
   # Edit .env with your tokens and credentials
   ```

---

## Configuration (`.env`)

Create or edit the `.env` file in the root directory:

```env
# Telegram Configuration
TELEGRAM_BOT_TOKEN=your_bot_token_here
PUBLIC_CHANNEL_ID=-100xxxxxxxxxx
ADMIN_CHAT_ID=your_admin_user_or_group_id
TELEGRAM_BOT_USERNAME=your_bot_username_here   # without @; used for the 👥 Lista deep links

# Google Gemini AI Configuration
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.1-flash-lite

# BoardGameGeek API (Optional)
# With a token /event_generate asks BoardGameGeek for the box covers first. Without it (or when BGG answers 401 / finds nothing)
# the BGG ID comes from Wikidata or Gemini's guess (checked against BGG's names), then Wikipedia,
# then a web image search whose results Gemini must confirm.
# BGG_API_TOKEN=your_bgg_api_token_here

# Article backend: astro (default) or wordpress
# ARTICLE_BACKEND=astro

# Astro site (ARTICLE_BACKEND=astro)
ASTRO_GITHUB_REPO=GildaDelGrifone/GdG-Website
ASTRO_GITHUB_BRANCH=main
ASTRO_GITHUB_TOKEN=github_pat_xxxx
ASTRO_CONTENT_DIR=src/content/serate
ASTRO_BASE_URL=https://www.gildadelgrifonetorino.it

# Cloudflare R2 (article images and Instagram stories)
R2_ACCOUNT_ID=your_cloudflare_account_id
R2_ACCESS_KEY_ID=your_r2_access_key_id
R2_SECRET_ACCESS_KEY=your_r2_secret_access_key
R2_BUCKET=gdg-media
R2_PUBLIC_URL=https://pub-xxxxxxxx.r2.dev
# Send photos to Telegram as a temporary R2 link instead of uploading them (default false).
# Workaround for Telegram photo uploads that time out; needs the R2 settings above.
# TELEGRAM_PHOTOS_VIA_R2=false

# WordPress REST API Configuration (ARTICLE_BACKEND=wordpress)
WP_URL=https://www.gildadelgrifonetorino.it
WP_USERNAME=your_wp_username
WP_APP_PASSWORD=xxxx xxxx xxxx xxxx
WP_POST_CATEGORY=


# Instagram Graph API (Optional / Meta Developer)
IG_ACCESS_TOKEN=EAAG...
IG_ACCOUNT_ID=178414...

# Eventbrite Integration (Optional): enabled only when token, organization ID and venue ID are all set
# EVENTBRITE_TOKEN=your_private_oauth_token
# EVENTBRITE_ORGANIZATION_ID=
# EVENTBRITE_VENUE_ID=                   # default venue, created once with scripts/eventbrite_setup.py
# EVENTBRITE_VENUE_ID_ALTERNATIVES=      # optional: more venues, comma-separated (choose with /bot_eventbrite_venue)
# EVENTBRITE_ORGANIZER_ID=               # optional
# EVENTBRITE_TIMEZONE=Europe/Rome
# EVENTBRITE_CURRENCY=EUR
# EVENTBRITE_LISTED=true                 # false = unlisted (useful for testing)
# EVENTBRITE_DEFAULT_START_TIME=20:45    # used when the event date has no time
# EVENTBRITE_EVENT_DURATION_HOURS=4
# EVENTBRITE_UNLIMITED_CAPACITY=50       # Eventbrite capacity for events with unlimited seats
# EVENTBRITE_POLL_MINUTES=2
# EVENTBRITE_DELETE_CANCELLED=true       # at 23:59 delete cancelled events dated today or earlier from Eventbrite (Telegram is unchanged)
# EVENTBRITE_CLEANUP_NOTIFICATIONS=false  # 23:59 "🧹 Eliminati da Eventbrite N eventi annullati" message (events it could not delete are always reported)
# EVENTBRITE_FULL_SYNC_MINUTES=30        # full order check this often even if quantity_sold is unchanged (0 = every poll)
# EVENTBRITE_CHURN_RELEASES=3            # this many Eventbrite cancellations by one person on one event...
# EVENTBRITE_CHURN_WINDOW_MINUTES=60     # ...within this window silence their announcements and alert the admins (0 releases = off)
# EVENTBRITE_ONLY_MODE=false           # start in Eventbrite-only mode (see /bot_eventbrite_only_toggle): no Telegram publish buttons, no Instagram story
# EVENTBRITE_COLLECTION_ROLEPLAY=         # Eventbrite collection id for roleplaying events (python3 scripts/eventbrite_setup.py --create-collection "Giochi di ruolo")
# EVENTBRITE_COLLECTION_BOARDGAMES=       # same, for the other events; both empty = events are not put in collections
# EVENTBRITE_BOOKING_NOTIFICATIONS=true  # notice for Eventbrite bookings/releases (discussion group; admin chat for Eventbrite-only events)

# Storage Configuration (Optional)
# DATA_DIR=/path/to/custom/data

# Logging (Optional): DEBUG, INFO (default), WARNING, ERROR or CRITICAL. DEBUG also shows the Eventbrite poller job lines.
# LOG_LEVEL=INFO

# Scheduled job times (Optional): 24h HH:MM, local time; an invalid value falls back to the default
# REPOSTS_TIME=09:00               # digest of the scheduled reposts due today
# RECAP_TIME=16:00                 # daily recap card (days with events)
# ARCHIVE_IMAGES_TIME=23:59        # image archiving + booking shutdown
# ARCHIVE_LOGS_TIME=00:05          # monthly log zip check
# EVENTBRITE_CLEANUP_TIME=23:59    # delete cancelled events from Eventbrite
# DB_BACKUP_TIME=04:00             # nightly database backup to DATA_DIR/backups
# DB_BACKUP_DAYS=7                 # daily DB backups kept (0 = no backups)
# DB_BACKUP_WEEKS=4                # extra weekly DB backups kept (oldest copy of each week)
# DB_BACKUP_R2_BUCKET=gdg-backups  # private R2 bucket for off-site backup copies (empty = off)
# REMINDER_TIME=12:00              # day-of reminder DM to booked users (REMINDER_ENABLED=false to turn off)
# OPEN_SEATS_REMINDER_TIME=16:00   # list of upcoming events with free seats in the discussion group on days without events; on days with events it follows the published recap (OPEN_SEATS_REMINDER_ENABLED=false to turn off)
# EVENT_DURATION_HOURS=4           # game night length in calendar links (default: EVENTBRITE_EVENT_DURATION_HOURS)
# DISCARDED_RETENTION_DAYS=7       # days a discarded event can still be restored before it is deleted

# Game night texts (Optional)
# EVENT_START_TIME=20:45                   # "Ci vediamo alle ..." in the recap and story; default Eventbrite start time
# RECAP_CONTACTS=@Destard,@steucestari,@ManueleAbi      # who to contact to propose an event (recap texts, article)

# Collage Configuration (Optional)
MAX_EVENTS_PER_ROW=4
```

> **Note on the Astro site:** `ASTRO_GITHUB_TOKEN` must be a fine-grained personal access token limited to the website repo with *Contents: Read and write*. The R2 token needs *Object Read & Write* on `R2_BUCKET`, and the bucket must have public access enabled (`R2_PUBLIC_URL`, no trailing slash). Without `ARTICLE_BACKEND` set the bot uses the Astro backend, so set `ARTICLE_BACKEND=wordpress` to keep publishing to WordPress.

> **Note on WordPress:** `WP_APP_PASSWORD` must be generated in WordPress Admin under **Users > Profile > Application Passwords**, not your primary login password. It must also have no spaces.
>
> **Note on Telegram Channel:** The bot **must be added as an Administrator** in the public channel with permissions to read, send, and delete messages.


---

## Running the Application

Start the continuous listener and scheduler:

```bash
python3 main.py
```

---

## Telegram Commands & Workflow

### 1. New Event Flow
- **Channel Ingestion:** Admins post an announcement text with a picture to the public channel (`PUBLIC_CHANNEL_ID`).
- **Hidden links are kept:** a word that links to a URL (a Telegram text link) in the details or the description stays a clickable link in the admin card, the published post, the edits (`/event_edit_extra`, `/event_edit_extra_add`, `/event_edit_description`, ✏️ Modifica), reposts and the Eventbrite description; the Instagram story shows only the link text. Bare URLs stay as typed.
- **Deferred Auto-Interception:** The bot parses the content via Gemini AI first. If confirmed as an event, it deletes the raw post from the public channel and routes it to admin review; if it is not an event, it is preserved in the channel.
- **Admin Review:** The parsed event is forwarded to `ADMIN_CHAT_ID` with buttons: `[Publish]`, `[Discard]`, `[Cancel]`. A discarded event is only hidden: its card gets `[↩️ Ripristina]`, which puts it back to pending, and it is deleted for good after `DISCARDED_RETENTION_DAYS` (default 7).
- **Publishing:** Clicking `[Publish]` posts the officially formatted message with `[➕ Prenota] [👥 Lista] [➖ Annulla]` to the public channel and generates the Instagram Story graphic locally.
- **Publishing on Eventbrite (optional):** If Eventbrite is configured, the pending card also has `[🚀 Publish + Eventbrite]` (publishes on Telegram, then on Eventbrite); in Eventbrite-only mode (`/bot_eventbrite_only_toggle`, `EVENTBRITE_ONLY_MODE`) the card shows only `[Discard]`, `[🚀 Telegram + EB]` and `[🎟️ Solo Eventbrite]` (approves the event without any channel post and publishes it on Eventbrite only) and no Instagram story is generated. An approved card has `[🎟️ Pubblica su Eventbrite]` (the button becomes a `[🎟️ Eventbrite]` dashboard link afterwards). `/event_publish_eventbrite [ID]` does the same as the button: reply to the event card or pass the event ID. Past dates are refused; events with no free seats (e.g. `0/0 Completo`) are published sold out (visible, nothing bookable until a seat frees up); unlimited events use `EVENTBRITE_UNLIMITED_CAPACITY` seats on Eventbrite.
- **Manual Trigger:** In `ADMIN_CHAT_ID`, reply to any forwarded text/photo message with `/event_process` (or shortcut `/ep`).
- **Reminders (not game tables):** for announcements such as *Natale in Gilda*, reply to the text/photo/album in `ADMIN_CHAT_ID` with `/reminder_process` (or write the text after it). The text is published as written under a `📌 Promemoria: Title` header with its date, without Sistema/Host/Posti lines and without booking buttons; Gemini only reads the title and the date. Dates can be typed: `/reminder_process 25-12-2026 20:45`, or start and end for a reminder that lasts several days (`/reminder_process 12-12-2026 14-12-2026`). The end can be changed later with `/reminder_edit_end_date [ID] <DD-MM-YYYY [HH:MM]|null>` or ✏️ Modifica → Fine. A reminder still gets the Instagram story and can be published on Eventbrite (free RSVPs, announced like bookings). It appears in italics in `/event_next`, in its own `📌 Promemoria` section of the open-seats list (until its last day), and on its first day in the recap (not in the website article).
- **Sign-ups on a reminder (optional):** to see how many people are coming, open its sign-ups with `/reminder_process adesioni …`, `/reminder_edit_interest [ID] <aperte|chiuse>` or ✏️ Modifica → `🙋 Adesioni`. The post then shows `🙋 Interessati: N · 🤔 Forse: M` with `[🙋 Ci sarò] [🤔 Forse]` / `[👥 Lista] [➖ Non vengo più]`. One answer per person, nothing is posted in the group, and there is no same-day conflict warning. `👥 Lista` shows both groups. Closing hides the buttons and keeps the answers. Both groups are tagged and DMed if the reminder is cancelled, reactivated or moved; only "Ci sarò" gets the day-of reminder DM.
- **AI Event Generation:** In `ADMIN_CHAT_ID`, send `/event_generate <istruzioni>` with informal instructions (e.g. `Catan e Wingspan, venerdì 10 ottobre 21:00, host Destard, 4 posti`). Gemini AI interprets the parameters, fetches the box images (from BoardGameGeek when `BGG_API_TOKEN` is set, otherwise still from BoardGameGeek when the BGG ID is found on Wikidata or guessed by Gemini and checked against BGG's names, then Wikipedia, then a web image search whose results Gemini confirms show that game), stitches a horizontal collage if multiple games are requested, generates a concise Italian description within Telegram's 1024-character caption limit, and sends the drafted event to admin review.

### 2. Live Seat Booking & Same-Day Conflict Warnings
- Users click `[➕ Prenota]` on a channel post or discussion group reply to reserve a seat (or `[⏳ Lista d'attesa]` if full).
- Clicks increment personal seat reservation count in SQLite.
- The post message dynamically updates (`Posti: X/Y` or `0/Y Completo`), and the bot sends a reply to the post announcing the reservation.
- Users click `[👥 Lista]` to open a private DM with the bot and view the full list of participants without spamming the group, or manually call `/event_subs <id>` (or `/subs <id>`, or `/event_subs_<id>`).
- **Same-Day Conflict Warning:** If a user reserves a seat on an event while already subscribed to another valid event (not cancelled or unsubscribed) scheduled for the same day, the bot processes the reservation normally and immediately posts a warning in the discussion chat. The warning tags the user, lists the conflicting event(s) with titles and direct message links, and reminds the user to release their seat from whichever event they decide not to attend.
- Users click `[➖ Annulla]` to release reserved seats.
- **Waitlist:** on a full event the button reads `[⏳ Lista d'attesa]`: pressing it queues the user (popup with the position) and the post shows `— ⏳ In attesa: N`. When a seat frees up (someone cancels, an admin removes a seat, an Eventbrite order is cancelled, or seats are added), the first in line is booked automatically, tagged in the discussion group, and gets a DM if they have ever opened the bot. `[➖ Annulla]` takes a queued user (without seats) off the list. Events published as `0/0 Completo` (private tables) have no waitlist: they keep `[🚫 Esauriti]`. Queues are cleared at 23:59 on the event day.
- **Eventbrite bookings:** for events published on Eventbrite, the discussion-group booking message also carries `🎟️ Prenota anche su Eventbrite: link` (the channel post is unchanged). Eventbrite bookings and releases are picked up every `EVENTBRITE_POLL_MINUTES`, update the seats and are announced in the discussion group, or in the admin chat (as a reply to the event card) for Eventbrite-only events (`/bot_eventbrite_notif_toggle`, initial state `EVENTBRITE_BOOKING_NOTIFICATIONS`, silences the announcement only). Attendees appear as first name plus initial (`Mario R.`); emails are never stored. Someone who cancels `EVENTBRITE_CHURN_RELEASES` times within `EVENTBRITE_CHURN_WINDOW_MINUTES` on one event is silenced on that event (seats still sync): the admins get one alert with a cancel link per order that person still holds and `[🔔 Riattiva annunci]`; the subscribers panel lists silenced names with the same button.

### 3. Daily Recap Flow
- Runs automatically at **16:00** on Mondays, Wednesdays, Fridays, Saturdays, and Sundays (silent if no events are scheduled).
- **Manual Trigger:** Send `/recap_generate` (or shortcut `/rg`) in `ADMIN_CHAT_ID` (or `/recap_generate DD-MM-YYYY` / `/rg DD-MM-YYYY` for any target date). If there are no scheduled events for today (or the target date), the bot notifies the admin directly in `ADMIN_CHAT_ID` (`Nessun evento in programma per oggi.`) without generating an empty recap.
- **Recap Card & Collage:** The bot generates a horizontal image collage of all scheduled games and compiles the formatted Italian recap text (using slim fallback if >1024 characters).
- **Review:** Admin reviews the collage and recap in Telegram with `[Publish Recap]` or `[Discard Recap]`.
- **Publishing:** Clicking `[Publish Recap]` sends the recap message to the public channel, renders the recap Instagram Story, uploads images (R2 or WordPress), and creates a draft article (a `serata/<slug>` branch of the website repo, or a WordPress draft).
- **One-Click Live:** The bot returns the draft link and a `[Pubblica sul sito]` (Astro: merges the branch, the page goes live at `<ASTRO_BASE_URL>/serate/<slug>/` after the Cloudflare deploy, ~1-2 min) or `[Pubblica su WordPress]` button.
- **Discard Article:** Next to the publish button, `[🗑️ Scarta articolo]` throws the draft away while it is not yet published (Astro: deletes the `serata/<slug>` branch; WordPress: moves the post to the trash). An already published article is never touched.
- **Article only:** `/recap_article_generate [DD-MM-YYYY]` reruns only the article for a date (collage, image uploads, AI text, new draft with publish/discard buttons) without rebuilding the recap card or the Instagram story. Without a date it uses today.
- **Open-seats list by hand:** `/recap_reminder_send` posts the open-seats list in the discussion group right away (even if it already went out today) and replies with the outcome. It then counts as the day's list, so the automatic one isn't repeated.

### 4. Admin Event Editing (Reply Commands)
The quickest way: press `[✏️ Modifica]` on the event card (pending or published), pick the field, and reply to the bot's prompt with the new value; `[🎲 Tipo]` switches roleplay/board game at once and `[↩️ Indietro]` puts the normal buttons back. The values are checked exactly like the commands below, and the channel post updates too. The image is changed with `/event_edit_image`.

In `ADMIN_CHAT_ID`, reply to any event announcement message (pending or already published) to update fields live in SQLite and edit the message in the channel. Without replying, put the event ID first: `/event_edit_title 12 Nuovo titolo` (the stored admin card is redrawn too):
- `/event_edit_title <Titolo>`
- `/reminder_edit_interest <aperte o chiuse>` (solo promemoria: apre/chiude i pulsanti 🙋 Ci sarò / 🤔 Forse; senza valore inverte)
- `/reminder_edit_end_date <DD-MM-YYYY [HH:MM] o null>` (solo promemoria: ultimo giorno di un promemoria di più giorni; `null` lo rende di un giorno)
- `/event_edit_date <DD-MM-YYYY [HH:MM] o DD/MM/YYYY [HH:MM]>` (calcola automaticamente il giorno della settimana in italiano e sincronizza sia `date` che `normalized_date`). Su un evento pubblicato lo spostamento viene annunciato: avviso nel gruppo discussione (in risposta al messaggio di prenotazione) con gli iscritti taggati, un messaggio privato a ciascun iscritto e, se il giorno cambia, il solito avviso di sovrapposizione per chi è già iscritto a un altro evento quel giorno
- `/event_edit_system <Sistema/Gioco>`
- `/event_edit_host <Master o Host>`
- `/event_edit_type <rpg o boardgame>` (cambia la tipologia dell'evento tra Gioco di Ruolo con 'Master' o Gioco da Tavolo con 'Host')
- `/event_edit_booking <admin o libere>` (iscrizioni solo tramite admin, es. eventi con quota: niente [➕ Prenota] / [➖ Annulla] pubblici; senza valore inverte)
- `/event_edit_seats <X/Y, numero intero, oppure null>` (`X/Y` imposta posti liberi/totali; un intero imposta il totale mantenendo le prenotazioni; `null`, `nessuno`, `illimitati`, `unlimited`, `none` o `0` rendono i posti illimitati, mostrati come `no limit`)
- `/event_edit_booked <numero intero>`
- `/event_edit_extra <Difficoltà, avvertenze, tag, oppure null per rimuovere>`
- `/event_edit_extra_add <Nuovo testo extra da aggiungere su nuova riga>`
- `/event_edit_description <Descrizione o sinossi>`
- `/event_edit_image` (allega una nuova foto o album in risposta alla scheda evento, oppure rispondi a una foto con `/event_edit_image <event_id>`)
- `/event_regenerate_story`: rigenera e invia in chat l'immagine della storia Instagram per l'evento risposto o per ID specificato
- `/event_publish_eventbrite [ID]`: pubblica l'evento approvato su Eventbrite (stesso effetto del pulsante `[🎟️ Pubblica su Eventbrite]`)
- `/event_discard [ID]`: scarta un evento in attesa di approvazione (come `[Discard]`, senza conferma), utile se la sua scheda è stata cancellata dalla chat admin; resta ripristinabile per `DISCARDED_RETENTION_DAYS` giorni dalla scheda, se esiste ancora
- `/event_cancel [ID]`: annulla un evento pubblicato (come `[❌ Annulla Evento]`); il bot risponde con `[✅ Sì, annulla]` / `[↩️ Indietro]` e non cambia nulla finché non confermi
- `/event_cancel_eventbrite [ID]`: annulla l'evento solo su Eventbrite, su Telegram resta attivo (come `[🚫 Annulla su Eventbrite]`, con conferma)
- `/event_delete [ID]`: elimina per sempre un evento annullato (come `[🗑️ Elimina evento]`, con conferma)

Per gli eventi pubblicati su Eventbrite, le modifiche a titolo, data, sistema, host, note, descrizione, tipo, posti e immagine vengono riportate anche su Eventbrite. `/event_edit_booked` e `/event_edit_seats X/Y` non possono scendere sotto i posti prenotati su Eventbrite.

*Nota sui controlli di validità della data:*
Durante l'acquisizione iniziale dell'evento da parte dell'AI, il bot esegue un controllo automatico di sanità della data: se la data rilevata è nel passato oppure c'è una discrepanza tra il giorno della settimana scritto e quello effettivo di calendario (es. "Sabato 04 Settembre 2026" quando il 4 settembre è venerdì), viene anteposto un avviso visibile (`🚨 ATTENZIONE ANOMALIE DATA`) nel messaggio di revisione admin. Correggendo la data con `/event_edit_date`, l'avviso viene automaticamente rimosso.

### 5. Admin Subscriber Management
In `ADMIN_CHAT_ID`, each event card includes a `[👥 Gestisci Iscritti]` button:
- View current subscribers and seat counts.
- `➕` and `➖` buttons per subscriber to adjust seats or remove bookings.
- `[➕ Aggiungi Iscritto]` button to register any Telegram user via username.
- Commands (send standalone or in reply to an event):
  - `/event_sub_add <event_id> @username [posti]`
  - `/event_sub_remove <event_id> @username [posti]`
- **Eventbrite bookings** are marked `🎟️` and have no `➕`/`➖`: each is a single URL button opening that order's page on Eventbrite, and admin seat changes on them are refused.
- **Public Group Notifications:** Whenever an event admin adds or removes subscribers or seats for a public event (via buttons, reply prompt, or commands), a notification is sent to the public discussion group (`DISCUSSION_GROUP_ID`) specifying that the modification was performed by an **event admin** (distinguishing event admins from group/server admins) and indicating the target user and seat count.

### 6. Event Cancellation & Reactivation
- **Cancellation (`[❌ Annulla Evento]`):** The button first asks for confirmation (`[✅ Sì, annulla]` / `[↩️ Indietro]`, so a misclick cannot cancel an event); after the confirmation it updates status to `cancelled`, removes booking buttons from channel and discussion group, and posts a notification in the public discussion group (`DISCUSSION_GROUP_ID`) tagging all subscribed users to inform them of the cancellation (or sends a general notice if there are no subscribers), and DMs each Telegram subscriber (users who never opened the bot cannot be reached). On Eventbrite the event is unpublished when it has no orders; with orders, sales are closed, the event is renamed `[ANNULLATO] …`, and the cancel API is tried. Eventbrite's API cannot cancel orders (and cannot refund free ones), so the admins get one button per order that opens its *Cancel order* page on the dashboard (Eventbrite emails each attendee). Once every order is cancelled the bot completes the Eventbrite cancellation by itself (or at once with `[🔁 Ho annullato tutto, completa]`). A cancelled Eventbrite event cannot be revived: reactivating offers `[🎟️ Ricrea su Eventbrite]`.
- **Eventbrite-only cancellation (`[🚫 Annulla su Eventbrite]`):** on the card of an event published on Eventbrite, the second row has `[🎟️ Eventbrite]` and `[🚫 Annulla su Eventbrite]`. After a confirmation it cancels only the Eventbrite event (same per-order link flow if there are orders); the Telegram event stays active and nothing is posted to the discussion group. The row then shows `[🔁 Completa annullamento]` while orders are pending and `[🎟️ Ricrea su Eventbrite]` once cancelled.
- **Eventbrite collections:** set `EVENTBRITE_COLLECTION_ROLEPLAY` / `EVENTBRITE_COLLECTION_BOARDGAMES` (ids; `scripts/eventbrite_setup.py --create-collection "Giochi di ruolo"` creates one) and published events are added to the collection of their type; changing the type with `/event_edit_type` moves them. Failures only warn the admins.
- **Nightly Eventbrite cleanup:** at 23:59 the bot deletes from Eventbrite the cancelled events dated today or earlier (set `EVENTBRITE_DELETE_CANCELLED=false` to turn it off), so they are gone after midnight. Telegram is not touched: events, bookings, channel posts and discussion messages stay as they are, and nothing is posted to the group. Events whose orders are still being cancelled, or that Eventbrite refuses to delete, are kept and listed in one summary message to the admins. The list of deleted events (`🧹 Eliminati da Eventbrite N eventi annullati`) is added to that message only with `EVENTBRITE_CLEANUP_NOTIFICATIONS=true` (off by default).
- **Reactivation (`[♻️ Riattiva Evento]`):** Under a cancelled event in `ADMIN_CHAT_ID`, admins can click `[♻️ Riattiva Evento]`. This restores status to `approved`, restores booking buttons in the public channel and discussion group, and posts a notification in the discussion group notifying the original subscribers that the event is reactivated; each Telegram subscriber also gets a DM with `[➖ Libera un posto]` and `[📅 Calendario]`.


### 7. Event Overview & Bot Control Commands
- `/event_next [date]`: Public command displaying today's and upcoming events in chronological order (or only the events of one day when given `gg-mm-aaaa`, `oggi`, `lunedì`, `mercoledì`, `venerdì`, `sabato` or `domenica`; a weekday means its next occurrence, today included), with quick links to message, discussion chat, direct participant list deep links, and free/total seats counter. Accessible by any user in 1-on-1 private chat with the bot, via deep link (`t.me/{bot_username}?start=event_next`), and in `ADMIN_CHAT_ID`. Like every command, it is ignored in the public channel, the discussion group and any other group.
- `/event_subs <id>` (or `/subs <id>` / `/event_subs_<id>`): Public command to check the participant list for an event by ID (private chat with the bot or `ADMIN_CHAT_ID` only).
- `/event_mine`: Public command listing only the events **you** are booked to, today and in the future, with the seats you hold and the same quick links as `/event_next`. It answers in the same places as `/event_next` (private chat and `ADMIN_CHAT_ID`) and has the deep link `t.me/{bot_username}?start=event_mine`. Matching is by Telegram user id, or by username for seats an admin added for you; bookings made on Eventbrite carry no Telegram identity and are not shown. In a private chat the list comes with one row of buttons per event: `[➖ <title>]` frees one seat (the list is redrawn, the discussion group gets the usual notice) and `[📅]` adds the event to Google Calendar.
- **Day-of reminders:** at `REMINDER_TIME` (default 12:00) every Telegram user booked to one of today's approved events gets a DM with `[➖ Libera un posto]` and `[📅 Calendario]`. Telegram only lets a bot write to users who have opened a private chat with it (e.g. through `/event_mine` or the `👥 Lista` link); the others are skipped silently. `REMINDER_ENABLED=false` turns this off.
- **Open-seats reminder:** once a day the bot posts in `DISCUSSION_GROUP_ID` a short list of the approved events dated **tomorrow or later** that still have free seats (unlimited-seat events included), grouped by day: `📅 Mercoledì 11-11` then one line per event with its title linked to the channel post, the system and the free seats (`2/5`, `no limit`). Full events, events without a channel post (Eventbrite-only) and undated ones are left out; with nothing to list nothing is sent. On a day with events (any weekday) it is posted right after the published recap and its links (if the recap is discarded and never published, there is no list that day); on the other days it goes out at `OPEN_SEATS_REMINDER_TIME` (default 16:00). `OPEN_SEATS_REMINDER_ENABLED=false` turns this off.

In `ADMIN_CHAT_ID` only:
- `/event_repost <DATE> <SEATS>`: Repost an event with updated date and seats in a single step (supports calendar dates, `oggi`, and next weekday shortcuts `LUN`, `MER`, `VEN`). `SEATS` uses the same syntax as `/event_edit_seats` (`X/Y`, an integer, or `null`/`illimitati` for unlimited).
- `/event_schedule [ID] [DATA HH:MM] [N]`: Set up recurring reposting schedule via opening days checkbox buttons (`Lunedì`, `Mercoledì`, `Venerdì`, `Sabato`, `Domenica`) or schedule a specific date. The optional `N` (0-30, default 0) is how many days **before** the event the 09:00 reminder arrives: `/event_schedule 5 2` or `/event_schedule 5 24-10-2026 21:00 2` (also settable with the `[➖] [⏳ Anticipo: N gg] [➕]` row on the card). The reminder lists the event with its real date, so its `/event_schedule_invoke` command prepares the event for that day.
- `/event_schedule_invoke <ID> [DATA] [POSTI]`: Prepares and sends the approval card for a scheduled event. Without a date it is dated today; with advance days `N > 0` it is dated the template's nearest occurrence on or after today (so on the event day itself it is today).
- `/event_schedule_update <ID>`: In response to a new event post, overwrites the stored template of the specified scheduled event.
- `/event_schedule_list`: Lists all events scheduled for reposting with their IDs and clickable `/event_schedule_invoke` commands.
- `/bot_pause`: Pauses public channel monitoring (bot becomes "blind" and will not intercept or delete events posted to the channel). The pause survives a restart until `/bot_resume`.
- `/bot_resume`: Resumes public channel monitoring.
- `/bot_status`: Checks whether the bot is currently active or paused, the Eventbrite-only mode and (with Eventbrite configured) whether Eventbrite bookings are announced.
- `/bot_eventbrite_venue`: With more than one venue configured (`EVENTBRITE_VENUE_ID` plus `EVENTBRITE_VENUE_ID_ALTERNATIVES`), shows them as buttons; the pick is the venue of every event published on Eventbrite from then on (each event keeps its own); `[❌ Chiudi]` removes the message. Saved in the database, so it survives a restart.
- `/bot_eventbrite_only_toggle`: Turns the Eventbrite-only mode on/off (initial state: `EVENTBRITE_ONLY_MODE`). While on, new pending cards hide the Telegram publish buttons (only `[Discard]`, `[🚀 Telegram + EB]`, `[🎟️ Solo Eventbrite]`) and no automatic Instagram story is generated. Saved in the database, so it survives a restart (the env value only applies until the command is used once).
- `/bot_eventbrite_notif_toggle`: Turns the announcements of Eventbrite bookings and releases on/off (initial state: `EVENTBRITE_BOOKING_NOTIFICATIONS`). Seats keep syncing either way; handy to cancel an Eventbrite order by hand without a notice in the group. Saved in the database, so it survives a restart.
- `/bot_settings_clear`: Deletes every saved switch (pause, Eventbrite-only mode, venue, Eventbrite announcements) so the bot goes back to the `.env` values, and shows the resulting status.

---

## Storage & Folder Structure

Images and database records are categorized by the **scheduled event date** (`YYYY/MM/DD`):

```text
data/
├── 2026/
│   └── 09/
│       └── 09/
│           ├── event_123.jpg       # Original uploaded image
│           ├── story_123.jpg       # Generated 1080x1920 Story
│           ├── recap_09-09-2026.jpg # Stitched collage
│           └── recap_story_09-09-2026.jpg # Recap Story
├── bot_database.db
├── Roboto-Bold.ttf
└── Roboto-Regular.ttf
```

---

## Maintenance & Diagnostic Scripts

All maintenance utilities are located in the `scripts/` directory:

- **Database Backup & Restore:** the bot backs the database up every night at `DB_BACKUP_TIME` (default 04:00) into `data/backups/bot_database_YYYY-MM-DD.db.gz`, keeping the last `DB_BACKUP_DAYS` days plus one copy per week for `DB_BACKUP_WEEKS` weeks (well under 1 MB in total). If a backup fails, the admin chat gets a warning.
  ```bash
  PYTHONPATH=. .venv/bin/python scripts/backup_db.py --now    # back up now (e.g. before a manual DB fix)
  PYTHONPATH=. .venv/bin/python scripts/backup_db.py --list   # list the stored copies (local + R2)
  PYTHONPATH=. .venv/bin/python scripts/backup_db.py --fetch YYYY-MM-DD   # download a copy from R2 first

  # Restore: stop the bot first
  kubectl scale deployment/event-bot --replicas=0
  gunzip -c data/backups/bot_database_YYYY-MM-DD.db.gz > data/bot_database.db
  rm -f data/bot_database.db-wal data/bot_database.db-shm
  kubectl scale deployment/event-bot --replicas=1
  ```
  To also survive a lost disk, set `DB_BACKUP_R2_BUCKET` to a **private** R2 bucket (create it in Cloudflare without public access and give the R2 token access to it): each backup is copied there under `backups/` with the same rotation. Never use the public media bucket: the database contains usernames.

- **Unzip Archived Images:**
  ```bash
  # Unzip all archives in a folder (year, month, or day):
  python3 scripts/unzip_images.py data/2026/09
  python3 scripts/unzip_images.py 2026/09

  # Unzip archives within a date range:
  python3 scripts/unzip_images.py --start 01-09-2026 --end 10-09-2026

  # Unzip for a specific date:
  python3 scripts/unzip_images.py --date 04-09-2026

  # Optionally delete the zip file after extraction:
  python3 scripts/unzip_images.py data/2026/09 --delete-zip
  ```

- **Manually Generate Instagram Story:**
  ```bash
  # Generate story image for event with ID 1:
  python3 scripts/generate_story.py 1

  # List all available events in the database:
  python3 scripts/generate_story.py --list

  # Generate story image and send it to the Telegram Admin Chat:
  python3 scripts/generate_story.py 1 --send-telegram

  # Generate story image with a custom output directory:
  python3 scripts/generate_story.py 1 --output-dir /path/to/custom_dir

  # Generate story image overriding the event photo:
  python3 scripts/generate_story.py 1 --image /path/to/image.jpg

  # Generate story image and publish directly to Instagram (the image is first uploaded to R2, or to WordPress
  # with ARTICLE_BACKEND=wordpress, to get a public URL):
  python3 scripts/generate_story.py 1 --publish-ig
  ```

- **Regenerate an Astro Article:**
  ```bash
  # Generate the article of a past night and save it to a file to read it (nothing is written to GitHub):
  python3 scripts/regenerate_article.py 28-10-2026 --dry-run --output /tmp/28-10.md

  # Create or update the draft branch serata/<slug> on the website repo:
  python3 scripts/regenerate_article.py 28-10-2026

  # Same, and publish it (merges the branch; the site deploys):
  python3 scripts/regenerate_article.py 28-10-2026 --publish

  # Use a specific cover instead of the one of the existing article:
  python3 scripts/regenerate_article.py 28-10-2026 --cover https://media.gildadelgrifonetorino.it/...
  ```
  Reads the night's events from the database, reuses the images already in R2 (their address comes from the event image file name, so the original files are not needed; unreachable ones are skipped) and asks Gemini for the article. The cover is `--cover`, else the cover of the article already on the site, else the newest collage of the night (loose or in `archive.zip`) when it is already in R2. It checks the layout (plain intro, one `###` section per event, `---` rule, event links as Markdown links) and asks again up to 3 times; if it still does not match, nothing is published. Needs the `ASTRO_GITHUB_*` and `R2_PUBLIC_URL` settings (`--dry-run` only needs `R2_PUBLIC_URL`). It never writes to the database.

- **Repair Missing Article Images (R2):**
  ```bash
  # See what is missing from R2 and where each file would come from (nothing is uploaded):
  python3 scripts/sync_images_to_r2.py 28-10-2026 --dry-run

  # Upload the missing images (same keys the article already points at):
  python3 scripts/sync_images_to_r2.py 28-10-2026

  # Upload again even the images that are already reachable:
  python3 scripts/sync_images_to_r2.py 28-10-2026 --force

  # Read the article from a local file instead of GitHub, or skip the article and take every event image and collage of the night:
  python3 scripts/sync_images_to_r2.py 28-10-2026 --article-file /tmp/article.md
  python3 scripts/sync_images_to_r2.py 28-10-2026 --all
  ```
  For an article that is already published with broken image links. It reads the article from the website repo, takes every image it hosts on `R2_PUBLIC_URL`, and uploads the missing ones from the `data/` folder of that night, loose or inside `archive.zip` (nothing is extracted into `data/`). Images are resized like a normal upload and each URL is checked afterwards: one that is uploaded but still unreachable points at the bucket's public access or `R2_PUBLIC_URL`. The article and the database are never modified. If an article went live with no images at all, run this with `--all` and then `regenerate_article.py` (the repo skill `.claude/skills/restore-article-images` walks through the diagnosis and both steps). Needs the `R2_*` settings and `ASTRO_GITHUB_*` (not for `--all` / `--article-file`; `--dry-run` only needs `R2_PUBLIC_URL`).

- **Fix / Synchronize Inline Keyboards:**
  ```bash
  # Synchronize keyboards across approved event messages (Channel, Discussion, Admin):
  python3 scripts/fix_event_keyboards.py

  # Synchronize all statuses (including cancelled and pending):
  python3 scripts/fix_event_keyboards.py --status all

  # Fix keyboards for a single event by ID:
  python3 scripts/fix_event_keyboards.py --event-id 42

  # Fix events from a specific ID onwards:
  python3 scripts/fix_event_keyboards.py --since-id 30

  # Simulate without modifying messages (dry-run):
  python3 scripts/fix_event_keyboards.py --dry-run
  ```
  Synchronizes inline callback buttons (`book_{id}`, `unbook_{id}`, `start=subs_{id}`, `manage_subs_{id}`) across Telegram channel posts, discussion replies, and admin messages to match their current database IDs (processes approved events by default).


- **Reset Database & Clean Images:**
  ```bash
  python3 scripts/clean_db.py
  ```
  Safely truncates `events` and `reservations` tables, resets autoincrement counters, and removes generated `.jpg` files across all date folders while preserving fonts.

- **Eventbrite Setup:**
  ```bash
  # Validate the token and list the organization IDs:
  python3 scripts/eventbrite_setup.py --check --orgs

  # List existing venues / create the venue once and print EVENTBRITE_VENUE_ID:
  python3 scripts/eventbrite_setup.py --venues
  python3 scripts/eventbrite_setup.py --create-venue --name "Gilda del Grifone" \
      --address "Via Ada Negri 8/A" --city Torino --postal-code 10135 --country IT

  # Edit an existing venue (omitted fields keep their value; the API cannot delete venues):
  python3 scripts/eventbrite_setup.py --update-venue <id> --name "TO PLAY TORINO" --address "Via Borgaro, 2" \
      --postal-code 10149 --region TO

  # Optional: create the two collections and print their ids
  python3 scripts/eventbrite_setup.py --create-collection "Giochi di ruolo"
  python3 scripts/eventbrite_setup.py --create-collection "Giochi da tavolo"
  ```
  Setup order:
  1. Put `EVENTBRITE_TOKEN` in `.env`, then run `--check --orgs` and set `EVENTBRITE_ORGANIZATION_ID`.
  2. Run `--create-venue` (or `--venues` to find an existing one) and set `EVENTBRITE_VENUE_ID` (the default venue). These three values enable the integration. More places can be listed in `EVENTBRITE_VENUE_ID_ALTERNATIVES`; the repo skill `.claude/skills/eventbrite-venues` walks through creating/editing venues.
  3. Optional, for collections: run `--create-collection` once per collection and set `EVENTBRITE_COLLECTION_ROLEPLAY` / `EVENTBRITE_COLLECTION_BOARDGAMES` to the printed ids. For collections already made in the dashboard, the id is the number at the end of their URL (`/cc/name-<id>`).
  4. The API creates collections as **drafts** and cannot publish them: publish each one from the Eventbrite dashboard.
  5. Restart the bot.

  Eventbrite has no sandbox: use `EVENTBRITE_LISTED=false` while testing.

- **Inspect an Eventbrite Event (read-only):**
  ```bash
  # Ticket quantities (quantity_sold) versus orders and attendees; the ID is in the dashboard URL
  python3 scripts/eventbrite_inspect.py 2003659307927

  # Keep watching, printing only when something changes (every 20 seconds, minimum 15)
  python3 scripts/eventbrite_inspect.py 2003659307927 --watch 20
  ```
  Shows the event status, each ticket class (`quantity_total`, `quantity_sold`, `quantity_pending`), every order with its cancelled/refunded/active attendees, whether `quantity_sold` matches the active attendees, and the Eventbrite seats the bot has stored. Only ids and counts are printed, never names or emails.

- **Check Meta Instagram Token:**
  ```bash
  python3 scripts/test_ig.py
  ```
  Tests connectivity and permissions of `IG_ACCESS_TOKEN` against Meta Graph API.

---

## Development & Tests

- **Code layout:** the `bot/` code is split into packages:
  - `bot/handlers/`: one module per command family (`control`, `public`, `ingestion`, `albums`, `extraction`, `edit`, `subscribers`, `recap`, `repost`, `repost_schedule`, `story`, `eventbrite`).
  - `bot/callbacks/`: inline-button handlers, dispatched by the `CALLBACK_ROUTES` prefix table in `router.py`.
  - `bot/service/`: shared Telegram side effects (post sync, booking, notices, Eventbrite publish/sync/poll).
  - `bot/event_generator/`: the `/event_generate` feature.
  - `bot/common/`: shared helpers (`@admin_only`, seat parsing, media downloads, HTML/reply fallbacks, admin preview cards).
  - Runtime state lives in `bot/state.py`.
- **Non-blocking buttons and public commands:** the inline buttons and `/start`, `/event_next`, `/event_mine`, `/event_subs` run as separate tasks (`block=False`), so someone spamming them, or a Telegram flood-control wait while their post is edited, never holds back the rest of the bot. Refreshes of the same event's posts run one at a time and always show the latest counts.
  - `core/` holds the services:
    - `core/db/`: SQLite data access, imported as `from core.db import ...`.
    - `core/scheduler/`: the APScheduler jobs (recap, archiving, repost digest) plus `runner.py`.
    - `core/wordpress/`: the WordPress REST client, imported as `from core.wordpress import ...`.
    - `core/astro/`: the Astro site publisher (R2 uploads, GitHub draft branch/merge, front matter), imported as `from core.astro import ...`.
    - `core/eventbrite/`: the Eventbrite REST client and payload builders, imported as `from core.eventbrite import ...`.
    - `ai_parser.py` (Gemini), `instagram.py`, `log_utils.py` and `config.py`.
  - Modules read settings at call time via `core.config`. Tests patch `core.config.*` for settings (including `DB_PATH` for a temporary database) and the *using* module for functions (e.g. `bot.handlers.extraction.parse_event_message`).
  - See `AGENTS.md` §3.1 (`bot/`) and §3.2 (`core/`) for details.
- **Test layout:** `tests/` mirrors the source tree, with one test file per module under test (e.g. `bot/handlers/edit.py` → `tests/bot/handlers/test_edit.py`, `core/db/seats.py` → `tests/core/db/test_seats.py`, `scripts/generate_story.py` → `tests/scripts/test_generate_story.py`). Put a new test next to the module it exercises. Shared helpers live in `tests/support/`:
  - `db.py`: `TempDBMixin` (fresh SQLite file per test via `core.config.DB_PATH`, plus `self.temp_dir`), `create_event(...)` and the shared event fixtures.
  - `telegram.py`: factories for fake updates, messages, users, callback queries and bots (`admin_update`, `callback_update`, `make_context`, `admin_card`, `telegram_photo`, ...).
  - `config.py`: `patched_config(...)`, `as_admin_chat()`, `wordpress_credentials()`, `eventbrite_credentials(...)`.
  - `images.py`: in-memory and on-disk test images.
- **Running the test suite:**
  ```bash
  pip install -r requirements.txt -r requirements-dev.txt
  python3 -m pytest tests                      # or: python3 -m unittest discover -s tests -t .
  python3 -m pyflakes bot core utils scripts tests main.py
  ```
  The suite needs no real tokens or network access. GitHub Actions (`.github/workflows/ci.yml`) runs both commands on every push and pull request. Tests never touch the real database or `data/` folder.

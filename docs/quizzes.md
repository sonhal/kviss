# Managing quizzes

A quiz is a JSON document (format below). The first time the app starts with an empty database, it imports
`quiz.json` (or the file `KVISS_CONFIG` points at) and `quiz-example.json`, a full 5-player quiz (Politikk,
Sport, Musikk, Underholdning, Godt og Blandet). After that, the database is the only source. Editing
`quiz.json` does nothing until you upload it again.

Each quiz has a **slug**, a short name like `fredagskviss`. It is made from the title (`"Fredagskviss på Bærum"`
→ `fredagskviss-pa-baerum`), or you can set it yourself with a `"slug"` field. **Uploading a quiz with a slug that
already exists replaces it.** That is how you fix a typo. To keep both, give the new one another title or slug.

## Building a quiz in the browser

Open **Lag kviss** (`/kviss`). **＋ Ny kviss** starts an empty quiz with one category and one empty row (100 points);
the list under it opens a stored quiz for editing. The form covers everything in [the quiz format](#the-quiz-format):
the title, categories and questions with their pictures and music, and the final question.

- **One category at a time.** The list of categories (a row to swipe through on a phone) shows each one's name, how
  many of its questions are filled in (`4/5`), ♪ when it has music, 🖼 when it has pictures and 📍 when it has a map; pick one to edit it.
  **Finale** is last in the list: tick **Med finale** there to add a final question. The page remembers the place
  (`#utkast/<id>/k/2`, `#utkast/<id>/finale`), so a reload comes back to it.
- **Write straight in the rows.** Each question is a row with its points, question and answer, and there is nothing
  to open first. The dashed row at the bottom becomes a new question when you write in it, with 100 points more
  than the one above. Enter goes to the next field (and on to the next question), Shift+Enter makes a new line. A
  field with something missing has a gold edge and says what ("Mangler svar").
- **Pictures and music open in a popup** from the row: **＋ Bilde** beside the question and beside the answer, and
  **＋ Musikk**. When there is one, the button shows a thumbnail or the song. What you choose is kept in the draft as
  you go; **Ferdig**, ✕ or Escape closes the popup.
- **＋ Kart** makes it a [location question](#location-questions). Tap the map where the right place is (or paste its
  coordinates, as map services copy them), and set **Riktig innen (km)**; the circle on the map shows how far that is.
  For a question within a city, zoom to the city and tap **Start med utsnittet på kartet**: the players' map then starts
  there (the dashed frame), and a tap on a zoomed map suggests a smaller radius.
  **Fjern stedet** makes it an ordinary question again.
- **Move, copy and delete.** **Slett** at the end of a row deletes the question, and **⋯** beside it has ↑ ↓ and
  **Lag en kopi** (to just under it). The category has the same beside its name. The limits (12 categories, 20 questions in each) turn
  the buttons off. **Angre** in the message that comes up (or Ctrl/⌘+Z outside a text field) undoes these, up to 20
  steps back, while the draft is open.
- **🔍 in an empty row opens Spørsmålsbanken**: every question in the stored quizzes, the final ones too. Search the
  questions, answers, categories and quiz titles (each word must be found somewhere), and pick one with a tap, or
  with ↓ ↑ and Enter. **Musikk** and **Bilde** under the search show only questions with (**Med**) or without
  (**Uten**) them, and can be combined; they stay as set until the page is reloaded. Picking one fills the row with the question, answer, pictures and music (with Start and Slutt), and the
  row keeps its own points. The same question in several quizzes is listed once. The button goes away when something
  is written in the row, so nothing is replaced, and **Angre** takes the question out again. Like the ones below,
  it is an independent copy.
- **📥 Hent kategori** copies a whole category from a stored quiz into the draft, after the ones it has. Search all the
  stored quizzes (not drafts) by category, quiz title or what is in the questions, look through the questions, and
  tap **Legg til**. The points, pictures and music come along (the YouTube video, or the file's name; the file itself
  is not copied). Questions the draft already has are pointed out. The copy is independent: editing it doesn't change
  the quiz it came from, and the other way around. **Angre** takes it out again.
- **The bar at the top** stays in view: "18 av 25 spørsmål utfylt", whether the draft is stored, **📺 Se brettet**,
  **⋯ Mer** and **Lagre kvissen**. A question counts as filled in when it has points, a question and an answer, and its
  video or audio file if it has music. That is not the full check: the server also checks e.g. that the audio file
  exists.
- **Drafts are kept in the browser**, in `localStorage`, saved a moment after every keystroke. Closing the tab or
  reloading the phone keeps them, and the page lists them under **Utkast**. They are only in that browser: another
  device or a private window doesn't see them, and clearing site data deletes them. If the browser blocks storage
  (some private modes), the page says so, and the quiz is lost if the page is closed before it is saved.
- **Lagre kvissen** first checks what is missing, in Norwegian ("«Geografi», 300: Skriv svaret."), without sending
  anything. Then the server (`POST /api/quizzes?mode=editor`) checks the quiz exactly like an upload; its messages are in English. The
  problems are listed, the field each one is about is outlined (and the category, in the list), and a tap on a
  problem goes to its category (and opens the popup, if it is about music or a picture) and puts the cursor there. A saved quiz links straight
  to starting a game, and its draft is deleted, since the server has it now. The form stays editable while it is
  being saved: anything typed meanwhile is kept as a draft of the quiz that was just saved, and saving again
  replaces that quiz.
- **Editing a stored quiz** (`/kviss/rediger/<slug>`) makes a draft from it that keeps its slug, so saving replaces it. Coming
  back later continues that draft, with a button to throw it away and start again from the stored version.
- **⧉ Kopi** next to a stored quiz makes a new draft from it instead, titled "… (kopi)" and with no slug, so saving
  it adds a new quiz and leaves the original as it is. The list has one line per quiz, like the one on
  **Nytt spill**: search by title and category names, filter, and sort by the headings. The last one changed is first.
- **📺 Se brettet** shows the draft as the TV board will look (16:9), with a note about empty squares, many
  categories or long words in category names. Squares with something missing have a red edge; tap one to go to that
  question.
- **A new quiz never replaces another one by accident.** If its title gives a slug that is already taken, the page
  asks before replacing that quiz.
- **▶ Test** in the **Musikk** popup plays the clip as the question screen will: from Start, stopping by itself at Slutt
  (or at the end of the song), with the time shown while it plays. **■ Stopp** stops it, and only one clip plays at a
  time. A YouTube clip plays in the same invisible player as in the game, so a video whose owner blocks playing it
  outside YouTube says so here, before game night.
- **Lydfil** in the **Musikk** popup lists the audio files already on the server. Type part of a name to
  filter it (case and accents don't matter, and `ø` matches `o`), then pick one with ↓ ↑ and Enter or a tap. Each
  file shows its size and the stored quizzes that already use it. A name can still be typed by hand, and the server
  checks that the file exists when the quiz is saved.
- **📁 Last opp lydfil** uploads a song from the phone or computer to the server's media folder and fills in its file
  name. See [Upload an audio file](#upload-an-audio-file-in-the-builder).
- **The Bilder popup** shows what the TV will show with the question and with the answer (one at a time on a phone).
  Each has its own picture: **📁 Last opp** uploads one (a photo straight from the phone is fine), **Velg lagret**
  shows the pictures already on the server, with a search field, and **Fjern** takes it off. Without a picture of its
  own, the answer keeps the question's. See [Picture questions](#picture-questions).
- **⋯ Mer → Last ned som fil** downloads the draft as quiz JSON, for a backup or for **Last opp kviss** on another server.
- The builder needs JavaScript; without it, the page points to **Last opp kviss**.

## Uploading from the browser

Open **Last opp kviss** (`/kviss/importer`), pick one or more `.json` files and tap **Last opp**. The checks, the
1 MB limit (for all the files together) and the replace-by-slug rule are the same as for the API below. Audio files
the quiz names must already be on the server: upload them in the builder (or `POST /api/media/lyd`, below), or copy them
there.

## The API

To let Claude write and edit quizzes for you instead, see [claude.md](claude.md).

All endpoints use the same password as the rest of the app (any username). Examples with `curl`:

```bash
PW='your password from .env'
URL=https://kviss.example.com

# Add a quiz, or replace the one with the same slug. 201 = added, 200 = replaced, 400 = what's wrong.
curl -u ":$PW" -H 'Content-Type: application/json' --data-binary @fredagskviss.json "$URL/api/quizzes"

curl -u ":$PW" "$URL/api/quizzes"                         # list: slug, title, size, times played
curl -u ":$PW" "$URL/api/quizzes/fredagskviss" > f.json   # download, edit, upload again
curl -u ":$PW" "$URL/api/questions"                       # every question in every quiz, with where it is
curl -u ":$PW" -X DELETE "$URL/api/quizzes/fredagskviss"  # 204; old games keep their copy
```

A rejected upload changes nothing and lists every problem at once, for example
`{"error": "...", "problems": ["category 'Sport', question #3, 'answer' is required", "category 'Sport', question #4, 'value' must be a whole number"]}`
(`error` is the same list as one string, one problem per line). Uploads over 1 MB get `413`.

You can also import files from a shell on the server, into the running container:

```bash
docker compose exec -T kviss python app.py import /dev/stdin < fredagskviss.json   # locally: .venv/bin/python app.py import x.json
```

## The quiz format

```json
{
  "title": "Fredagskviss",
  "categories": [
    {
      "name": "Geografi",
      "questions": [
        { "value": 100, "question": "Dette er hovedstaden i Norge.", "answer": "Oslo" },
        { "value": 200, "question": "...", "answer": "..." }
      ]
    }
  ]
}
```

Rules: a `title`, at least 1 category, and every question needs a positive integer `value`, a `question` and an
`answer`. Who plays is not part of the quiz: you type the names when you start a game (those from the last game are
pre-filled), or the players join on their own devices. Files from older versions may have a `players` list; it is
accepted and ignored. `slug` is optional (see above). A question can also play a song (see
[Music questions](#music-questions)) and show pictures (see [Picture questions](#picture-questions)), or be answered
on a map (see [Location questions](#location-questions)). `final` is
optional: a Final Jeopardy question with a `category`, a `question` and an `answer`, and optionally pictures,
played after the board (see **Finale** above), e.g.
`"final": { "category": "Norsk historie", "question": "I dette året ble unionen med Sverige oppløst.", "answer": "1905" }`. Categories can have different numbers of questions. Missing slots show
as blank tiles. Up to about 6 categories × 5 questions reads well on a TV.

The app checks the quiz when you upload it and rejects it with a clear message if something is wrong, for
example `category 'Science', question #3, 'answer' is required`. The checks are strict, to catch mistakes early:

- Values need the right JSON type: `"value": 100`, not `"value": "100"`, and `"start": 30`, not `"start": "30"`.
- Unknown fields are rejected, so a typo like `"anwser"` is reported instead of silently ignored.
- Spaces around text are trimmed, and text can't be empty.
- Limits: at most 12 categories, 20 questions per category; titles and category names up to 100 characters,
  questions and answers up to 1000.

The rules are in `schemas.py` (Pydantic models).

## Location questions

"Hvor er dette?": every player gets a map on their own device, and puts a pin on it. The first pin close enough to the
right place wins the question's points, and one too far away loses them. See
[Location questions](playing.md#location-questions) for how it plays.

```json
{ "value": 400, "question": "Hvor er dette?", "answer": "Preikestolen", "image": "utsikt.jpg",
  "location": { "lat": 58.9864, "lng": 6.1904, "radius_km": 50 } }
```

- `lat` and `lng` are the place in degrees (south and west are negative), and `radius_km` is how far from it still counts
  as right: over 0, at most 5000. All three are required.
- **Within a city or a country**, e.g. "Hvor i Oslo er dette?": add an `area` to the `location`, the part of the map
  the players (and the TV) start with instead of the world. They can still move and zoom. Use a small radius with it:

  ```json
  "location": { "lat": 59.9270, "lng": 10.7009, "radius_km": 0.5,
                "area": { "south": 59.88, "west": 10.62, "north": 59.97, "east": 10.86 } }
  ```

  The place must be inside the area, but not in the middle of it: that gives it away. An area can't cross the date line.
- `answer` is the name of the place, shown on the map with the answer.
- With an `image`, such as a photo of a street, the TV shows the picture, and the map comes with the answer. Without
  one, the TV shows the same map as the players have. Music works too.
- The map has place names on it. Ask for something a player has to recognise, not only find.
- The final question can't be a location question.

## Music questions

A music question plays a song clip, and the players answer a question about it (title, artist, year …).
One clip is one question, and the host judges it like any other. The song comes either from **YouTube**
(only the sound is played, the video is never shown) or from an **audio file** such as an MP3.

### Upload an audio file in the builder

The easiest way to use your own songs. In **Lag kviss**, tap **＋ Musikk** on a question, choose **Lydfil** and
tap **📁 Last opp lydfil**. Pick the song; the page shows the progress, and the stored file name is filled in.
Tap **▶ Test** to hear it, and set **Start** and **Slutt**.

- **Formats:** MP3, MPEG-4 audio (`.m4a`, or an `.mp4` with an AAC sound track), raw AAC (`.aac`) and WAV, up to
  **25 MB** per file. These play in Safari and Chrome on phones and computers. Files are stored as they are, not
  converted.
- **The contents decide, not the name.** The server reads the start of the file to see what it really is, and stores
  it with the matching extension: an `.mp4` becomes `.m4a`, and an MP3 someone named `.m4a` is stored as `.mp3`.
  Anything else is refused with a message, including FLAC, Ogg, Opus, Apple Lossless (ALAC) and copy-protected
  iTunes files (`.m4p`). Convert those to AAC or MP3 first, e.g. `ffmpeg -i song.flac -b:a 192k song.m4a`.
- **Names:** `Take On Me (Live).mp3` is stored as `take-on-me-live.mp3`. Uploading the same file again reuses it.
  A *different* file with a name that is taken gets `-2`, `-3` … added, so an upload never replaces a file a quiz
  already uses.
- **Nothing is deleted automatically.** A file stays in the media folder when the question or quiz that used it is
  removed. Rename and delete files on the **Mediefiler** page (below).

The same upload works from a script: `curl -u ":$PW" -F "file=@take-on-me.mp3" "$URL/api/media/lyd"` answers
`{"file": "take-on-me.mp3", "format": "MP3", "reused": false}` (`201`; `200` with `reused: true` for a file
that was already there), or `400`/`413` with an `error`. `curl -u ":$PW" "$URL/api/media/lyd"` lists the files, as the
builder's **Lydfil** list does: `[{"name", "size", "modified", "quizzes": [titles]}]`, sorted by name.

### Add a YouTube song

1. Find the song on YouTube and copy the link, e.g. `https://www.youtube.com/watch?v=dQw4w9WgXcQ`.
2. Take the **video ID**: the 11 characters after `v=` (here `dQw4w9WgXcQ`). In a share link like
   `https://youtu.be/dQw4w9WgXcQ?si=…` it is the part after `youtu.be/` and before `?`.
   Paste only the ID, not the whole link.
3. Pick the part of the song to play. Find the start time in the YouTube player, e.g. 1:15 = 75 seconds.
4. Add the question to a category in `quiz.json`:

   ```json
   { "value": 300, "question": "Hva heter låta?", "answer": "Never Gonna Give You Up",
     "youtube": "dQw4w9WgXcQ", "start": 75, "end": 90 }
   ```

5. Upload the quiz again ([The API](#the-api)), start a game with it, open **⚙ Admin → Musikk** and tap the
   question to check that the clip plays. Some videos can't be played outside YouTube (see below). If so,
   use another upload of the same song.

### Managing audio files and pictures (Mediefiler)

**⚙ Admin → ♪ Mediefiler** (`/media`) lists every audio file and picture in the
media folder, sub-folders included, whether it was uploaded or copied there by hand. Each file shows its size and
date, a player to listen to it or a small picture, and the stored quizzes that use it, in a question or in the final
(tap one to open it in the builder). **I spill som pågår** marks a file a game in progress uses.

- **Last opp** takes several files at once, songs and pictures mixed. They are uploaded one at a time, with progress
  for each, by the same rules as in the builder. (Without JavaScript, the files in one upload can add up to 25 MB.)
- **Gi nytt navn** renames a file. The name is cleaned like an upload's (`A-ha – Take On Me` →
  `a-ha-take-on-me.mp3`); the folder and extension stay. **Every stored quiz that uses the file is updated** in the
  same step. Not changed: games that are over (if one is opened again, that question plays without sound), and
  builder drafts in a browser, whose old name is then reported when the draft is saved.
- **Slett** deletes a file no stored quiz uses. A file a quiz uses can't be deleted: remove it from the questions
  in **Lag kviss** first (the button is greyed out, and a hand-made request gets `409`).
- **Slett ubrukte filer** deletes every file no stored quiz uses, after a page that lists them. A file that a quiz
  starts using before you confirm is kept.
- **A game in progress keeps its files.** It plays its own copy of the quiz, so a file it uses can't be renamed or
  deleted, even if no stored quiz uses it any more, until the game is finished or ended.
- The page shows how much space the files take and how much is free on the disk. To cap it, set
  `KVISS_MEDIA_MAX_MB` (e.g. `2000`): uploads that would go past it are refused with
  "Mediemappen er full …". Audio and pictures share the limit. Files copied in by hand count too, but are never
  refused. No limit is set by default.

### Add an MP3 (or other audio file) by hand

Without the builder, for example to add many files at once:

1. Put the file in the `media` folder next to `app.py` (or the folder `KVISS_MEDIA` points at).
   Locally: `kviss/media/take-on-me.mp3`. On the server: `/data/media/take-on-me.mp3` inside the container.
   Sub-folders are fine. Formats: `.mp3`, `.m4a`, `.aac`, `.wav`.
2. Add the question, with the file name relative to `media/`:

   ```json
   { "value": 400, "question": "Hvem er artisten?", "answer": "a-ha",
     "audio": "take-on-me.mp3", "start": 0, "end": 20 }
   ```

3. Copy the files to the server **before you upload the quiz**: the upload is rejected if a file it names is
   missing. `media/` is in `.gitignore`, so `git pull` does not bring the songs:

   ```bash
   scp media/*.mp3 you@your-vps:/tmp/                    # from your own machine
   docker compose cp /tmp/take-on-me.mp3 kviss:/data/media/   # on the server, next to compose.yaml
   ```

   With the data in a folder on the host, copy them there and give them to the container's user instead:
   `sudo cp /tmp/*.mp3 /srv/kviss/media/ && sudo chown 1000:1000 /srv/kviss/media/*.mp3`
   ([deploy.md](deploy.md#keeping-the-data-in-a-folder-on-the-host)).

4. Upload the quiz, start a game with it, and test the clip from **⚙ Admin → Musikk**.

### Fields

- `youtube`: an 11-character YouTube **video ID**. A whole link is rejected.
- `audio`: a file name inside `media/`, e.g. `"take-on-me.mp3"` or `"80s/take-on-me.mp3"`: the name the builder
  filled in after an upload, or the path of a file you copied there.
- Use **either** `youtube` **or** `audio` in a question, not both.
- `start` / `end` (optional): seconds into the song. Playback begins at `start` (default 0) and stops at
  `end` (default: the end of the song). **Spill av** after the clip has ended, or **Fra start**, plays it again
  from `start`. Decimals like `42.5` are allowed.
- `question`, `answer` and `value` work as for any other question.

The upload checks music questions like the rest of the quiz. A missing audio file, a link instead of an ID, or
`end` before `start` is rejected with a clear message, e.g.
`category 'Musikk', question #3: audio file not found: /data/media/take-on-me.mp3`. The host view (`/vert`)
shows which clip is playing, but never plays sound itself.

Things to know about YouTube:

- Some videos, often official label/VEVO uploads, **can't be played outside YouTube**. The question screen
  then says so ("Eieren tillater ikke …"). Test every clip from the list on the admin page before the game,
  and pick another upload (e.g. a "lyrics" or "topic" video) if one fails.
- Monetised videos can play an **ad** before the song, which the room will hear. Being logged in to
  YouTube Premium in that browser avoids it. Local files have no ads and are the most reliable option.
- YouTube's API terms do not allow an invisible player. That is the trade-off for never showing the title.
- Music needs JavaScript. Without it, an audio file falls back to the browser's own player (starting at
  `start`), and a YouTube question shows an "Åpne på YouTube" link that *does* show the video.

## Picture questions

A question can show a picture under the question text ("Denne fuglen kalles ofte «flygende rotter»" with a photo of
a seagull), and another one when the answer is shown (the painting, once the answer "Edvard Munch" is out). The answer's
picture takes the question's picture's place on the TV. Either can be left out, and a question can have music too.

```json
{ "value": 200, "question": "Denne fuglen kalles ofte «flygende rotter».", "answer": "Måke",
  "image": "maake.jpg", "answer_image": "maake-pa-taket.jpg" }
```

- `image` / `answer_image` (optional): a file name inside `media/`, like `audio`. The upload is refused if the file
  isn't there, or isn't `.jpg`, `.jpeg`, `.png`, `.webp` or `.gif`. SVG is never accepted: it is a document that
  can run scripts, not a picture.
- **The final** takes the same two fields: `"final": { "category": …, "question": …, "answer": …, "image": "flagg.jpg" }`.
  Its pictures are shown **on the TV only**: the players' phones in a game with buzzers show the final question's
  text, never its pictures (and `/files/games/` needs the host password, which the phones don't have). If the final has
  only a question picture, it stays on the TV under the answer.
- **The host view** (`/vert`) shows both pictures, small, with the question and the answer.

### Upload a picture in the builder

In **Lag kviss**, tap **＋ Bilde** on a question (or go to **Finale**) and tap **📁 Last opp**. The server
doesn't store the file as it came. It **decodes the picture and saves it again** (`images.py`, with
[Pillow](https://python-pillow.org)):

- **Turned the right way up.** Phones often store a photo sideways with a note saying which way is up; that note
  is applied, so the picture is never sideways on the TV.
- **Without metadata.** EXIF (camera, time and often the **GPS position** where the photo was taken), XMP and
  comments are left behind. Only the colour profile is kept, so the colours stay right.
- **Scaled down** to fit 1920 × 1920 pixels, plenty for a 1080p TV. A 6 MB phone photo becomes about 300 kB.
- **Saved as JPEG**, or as PNG if it has transparent parts. An animated GIF keeps its first frame.
- **Formats in:** JPEG, PNG, WebP and GIF, up to **20 MB** and 60 megapixels. The contents decide, not the name.
  Anything else is refused, including SVG, BMP, TIFF and HEIC (iPhones convert to JPEG when sharing or uploading
  in Safari; otherwise choose **Most Compatible** under Settings → Camera → Formats).
- **Names** follow the same rules as audio: `Måke på taket.JPG` becomes `make-pa-taket.jpg`, the same picture
  uploaded again is reused, and a different one gets `-2`, `-3` … added.

From a script: `curl -u ":$PW" -F "file=@maake.jpg" "$URL/api/media/bilde"` answers
`{"file": "maake.jpg", "format": "JPEG, 1920 × 1440", "reused": false}`, and `curl -u ":$PW" "$URL/api/media/bilde"`
lists the pictures like `/api/media/lyd` lists the songs.

### Add a picture by hand

Copy it into `media/` (sub-folders are fine) and name it in `image` or `answer_image`, as for
[audio files](#add-an-mp3-or-other-audio-file-by-hand). A picture copied in by hand is used **as it is**: it is not
turned, scaled or stripped of its metadata. Upload it through the builder or **Mediefiler** instead, unless you
have done that yourself.

## Prompt for generating questions with an AI

> Create a Jeopardy-style quiz as JSON with exactly this structure:
> `{"title": str, "categories": [{"name": str, "questions": [{"value": int, "question": str, "answer": str}]}], "final": {"category": str, "question": str, "answer": str}}`.
> Make 5 categories about **<TOPICS>**, each with 5 questions valued 100, 200, 300, 400, 500, increasing in difficulty.
> `final` is one extra, hard Final Jeopardy question in its own category.
> Write each question as a clue, and keep the answer short (1–5 words).
> Language: **Norwegian (bokmål)**. Output only the JSON, with no commentary.

An AI often makes up YouTube IDs that don't exist, so add music questions yourself (see
[Music questions](#music-questions)) and test them on the admin page.

To check a file locally without uploading it:

```bash
.venv/bin/python -c "from app import load_quiz; load_quiz('my-quiz.json'); print('OK')"
```

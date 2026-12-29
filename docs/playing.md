# Playing a game

How each screen behaves, in detail. The screens are in Norwegian; their names are given as they appear.

## Playing with buzzers

1. On **Nytt spill**, choose a quiz and tick **Dynamiske deltakere med svarknapp**. Select **Åpne påmelding**.
   The lobby replaces the manual list for this game. Use a server address everyone can reach, such as a
   shared Wi-Fi address or your public HTTPS domain. A QR code for localhost only works on the host device.
2. Each player or team scans the QR code or opens the invitation link on a phone or computer, enters a unique
   name and taps **Bli med**. Keep the tab open. If it closes, open the link again in the same browser to
   get back in: a cookie remembers the player for 30 days, also after the browser itself has been closed. Another
   browser, a private window that was closed or cleared site data can't get back in on its own: see
   [A player who can't get back in](#a-player-who-cant-get-back-in) below.
   JavaScript is needed for live updates. The host sees the names as people join.
3. With 1–30 players registered, choose **Start spillet** to close registration and show the board.
   On a regular question, **Svar** lights up on eligible devices. The first valid tap the server receives
   wins the turn. The TV and **Vertsvisning** show who should answer out loud.
4. Tap ✓ to award points or ✗ to deduct them and let the other players buzz again.
   Use **Vis svar** after everyone has had their chance. It stops new buzzes while still letting you judge
   the current player. **Ingen** closes the question. Daily Doubles still go to the player who picked the tile.

Returning to the board cancels the live turn. Reloading a question keeps the turn. After a server restart,
players keep their places and scores, but the host needs to reopen the question for a fresh buzz.

### Location questions

On a [location question](quizzes.md#location-questions) (**Hvor er dette?**) the buzzer is replaced by a map, and it is a
race: the first player to place a pin inside the correct area wins. Tap the map to place the pin, tap again to move it,
and **Lås svaret** to answer; after that it can't be moved. Each pin is judged the moment it is locked:

- **Inside the circle** around the right place: the player gets the question's points, chooses the next question, and the
  question is over. The TV shows the place, the circle and every pin by itself.
- **Outside it**: the player loses the points and is out of this question, as after a wrong answer on the buzzer. The
  others go on. The TV and **Vertsvisning** show who missed, but not where.
- A player who hasn't locked a pin when the question ends neither gets nor loses points.

The question also ends when everyone has missed. **Vis svar** ends it earlier, with no winner, if nobody finds the place.
Going back to the board keeps the misses: a player who is out stays out if the question is opened again.

Each device shows how far away its own pin was until the host goes back to the board. **Angre** takes back the whole
question, misses included, unless the host did something else in between. On a Daily Double only the player who bet
answers, and loses the bet with a miss, or if the host taps **Vis svar** first.

In a game without players' devices, the TV shows the map or the picture, players answer out loud, and the host judges with
✓ and ✗ as usual. The map needs internet access on every device, see [The map](deploy.md#the-map).

### A player who can't get back in

A player who opens the link in another browser or app, on another phone, or after clearing site data gets
*Påmeldingen er stengt* once the game has started. Open **Admin** (⚙), find **Spillernes enheter** and choose
**Ny enhet** next to the player. The new device scans the QR code (or opens the link) and taps **Fortsett som …**.
The link works once, for 10 minutes, and only for that player. The player keeps their name and score, and the
device they had before stops working. The link is shown only on that page: make a new one if you need it again.

### Final Jeopardy on player devices

With **Med finale** enabled, the buzzer becomes a private wager form when the board is empty. Everyone
above zero can wager from zero to their full score with **Lås innsats**. The TV and **Vertsvisning** mark
each submission **Levert** without showing the amount. Once all wagers are locked, the host selects
**Vis spørsmålet** to start the countdown. Players enter up to 300 characters and tap **Lever svar**. A picture
in the final question is shown on the TV only, so everyone looks up at the same screen.
The server uses the original deadline even after a reload.

If a device disconnects, open **Vertsvisning** (`/vert`) on a second device and choose **Lever manuelt**
next to the player. Check the entry on your screen and tap **Lever**. The TV shows only the submission
status until the reveal. You can also use **Lever manuelt** on the TV, where typing is masked.
The host can fill in a missing wager or answer but cannot replace a submission. Enter zero for a player who wants to wager
nothing. The host can still record a missing answer after time runs out, up to the first reveal.

Once everyone has answered or time is up, **Vis første svar** reveals the lowest-scoring player's answer
in large type, with the correct answer above it. Mark it ✓ or ✗ to show their wager while their score counts up or
down, then reveal the next player's answer. Wagers stay hidden on the TV, host view and results page until each ruling. Missing answers can
only be marked wrong. Ties follow registration order. **Se sluttresultat** opens the podium after all
players are judged. The results page includes the revealed answers and wagers.

## Screens and rules

Every game has a four-letter **code** (such as `ATGH`, no `I`, `O`, `0` or `1`), and all its pages carry it:
`/rom/ATGH/brett` is its board, `/rom/ATGH/vert` its host view, `/rom/ATGH/admin` its admin page, `/rom/ATGH/resultat` its
results and `/spill/ATGH` the invitation for players' devices (`/spill/K7XQ2M-ATGH` with a
[join key](deploy.md#behind-authelia-players-join-by-link)). `/brett`, `/vert` and `/admin` without a code
open the newest game. Any game can be opened again from its results page and played on, finished or not.

If a newer game is started (from a phone, say) while the laptop on the TV still shows an older one, the old
game's board, questions, host view and admin page get a yellow **Nytt spill startet** banner with a link to the
new game. They don't switch by themselves, so a question on the screen isn't pulled away.

- **Landing page** (`/`, where the home-screen icon opens): the games in progress (usually one), each with its
  standings, a **Fortsett** button back to its board and **Vertsvisning**, which opens the host view in a new tab, a **Nytt spill** button, and **Tidligere spill**, the last 50 games that
  are over, with their date, winner and how far they got (search by game, quiz or player, show only some of them, or sort by any column). A game is over once its winner is announced (every
  question played, and the final's podium if it has one), or when it was ended early with **Avslutt spill** on
  the admin page. A game you leave halfway stays in progress until then. **Angre** or **Nullstill spill** on a finished game makes it a game in
  progress again. Pages that need a game send you here when there is no such game.
- **Nytt spill** (`/nytt`): pick a stored quiz (search by title or category, show only some of them, or sort by any column), then name the game and type the teams or players, one per line,
  or open registration as described above.
  The name is pre-filled as "quiz title · date" and shows on the TV, the host view, the landing page and the
  results. Leave it empty to name the game after the quiz. The list shows how
  many times each quiz has been played and when. Starting a game leaves the others as they are, so several can
  be played at the same time. Remove one started by mistake with **Slett spill** on its admin page. When the podium is showing, the top bar gets a **Nytt spill** button.
- **Lag kviss** (`/kviss`, linked from the landing page, **Nytt spill**, upload and admin): write a quiz in the
  browser, or open a stored one to change it. See [Building a quiz in the browser](quizzes.md#building-a-quiz-in-the-browser).
- **Last opp kviss** (`/kviss/importer`, linked from the landing page, **Nytt spill** and admin): upload one or more quiz
  JSON files from the browser. The page explains the format in Norwegian, with a downloadable template
  (`static/kviss-mal.json`) and a prompt for making questions with an AI. Each file is checked like an API upload:
  a valid one is saved (or replaces the quiz with the same slug) and links straight to starting a game, a broken
  one is listed with every problem and changes nothing.
- **Board** (`/rom/<code>/brett`): categories, point values, and live scores. Questions that have been played go dark.
  The player who chooses the next question has a highlighted gold border and the word **Velger** by their score: the last one
  to answer right, or to find a Daily Double (whether they answered it right or wrong). When nobody gets a question,
  the choice stays where it was. Nobody is marked until the first right answer, unless you tick **Trekk hvem som starter** on **Nytt spill**: then
  the game draws a random player to choose first, when the game starts (with buzzers, when you close the lobby) and
  again after **Nullstill spill**.
- **Question** (`/rom/<code>/sporsmal/<cat>/<row>`): the question in big text. Tap **Vis svar** to reveal the answer to the room.
  Use **← Brett** to close the live turn. Reloading a page or using the browser’s Back button leaves the turn open.
  After a server restart, choose the tile again to open a fresh turn.
  Each player has ✓ / ✗ buttons in manual games. With buzzers, only the first player to buzz gets these controls:
  - ✓ adds the question's value and sends you back to the board.
  - ✗ subtracts the value. That player is locked out of the question and the others can still try.
  - **Nobody** closes the question with no change to any score.
- **Dagens dobbel** (Daily Double, optional): tick **Med Dagens dobbel** on **Nytt spill** and choose how many
  (1–10). When the game starts, the app hides them behind random tiles, in different categories as on the TV show.
  Nobody knows where they are, not even the host: the board, the host view and the admin page look the same as
  in any other game. Opening one shows **DAGENS DOBBEL!** instead of the question. The host taps the team that
  picked the tile and types its bet: at least 100 (less on a board with smaller values), and at most the team's
  whole score, or the board's highest value if the score is lower than that. Then the question appears, and only
  that team answers: ✓ adds the bet,
  ✗ subtracts it and ends the question. **Angre** takes back the answer, and then the bet. Results pages mark the
  Daily Doubles that were found, and every one once the game has ended. **Nullstill spill** hides them on new
  tiles. The music check on the admin page (`?test=1`) never shows a Daily Double and can't score.
- **Finale** (Final Jeopardy, for quizzes with a [`final`](quizzes.md#the-quiz-format) question): tick **Med finale** on
  **Nytt spill** and set the countdown (30 seconds by default; the next game suggests the time you used last).
  For a quiz without a final question the box is greyed out, and the quiz list marks the quizzes that have one. When the board is empty, the TV shows the final's category instead of the podium, and which teams
  play: everyone above 0 points. With buzzers, see [Final Jeopardy on player devices](#final-jeopardy-on-player-devices).
  In manual games, teams write their bet (0 up to their whole score) and their answer on paper.
  **Vis spørsmålet** shows the question with the countdown, and teams write their answer and turn the paper face
  down. **Skriv inn innsatsene** then lets the host type in every team's bet (checked against its score), and only
  then does **Vis svaret** show the correct answer, so nobody can change their paper after seeing it. Each team
  turns its paper and the host taps ✓ (adds the bet) or ✗ (subtracts it), in any order; the teams are listed
  lowest score first, so the leader comes last. The team just judged is shown large in green or red, with its bet
  while its score counts up or down. Every result stays on the TV until **Se sluttresultat** goes on to
  the podium. If nobody is above 0, the final is skipped. The countdown carries on if the page is reloaded, the host
  view shows the answer and the bets, **Angre** steps back one step at a time, and the results page lists each
  team's bet.
- **Utmerkelser**: **Med utmerkelser** on **Nytt spill** (on unless you untick it) ends the game with up to six awards.
  Once the winner is revealed, the podium gets a **Vis utmerkelser** button. It opens **Spillets utmerkelser**, where
  you reveal one award per tap (or Space, Enter or →), the best one last. With players' devices, a player's phone
  shows their own awards just after the TV has. The awards are spread on as many players as possible, but not everyone
  is sure to get one. An award is left out when nobody qualifies, or when three or more (or all) players share it:

  | Award | Goes to |
  |---|---|
  | 🚀 Tidenes comeback | the biggest climb from below 0 to a score above 0 |
  | 👑 Lengst i ledelsen | led alone after the most questions, at least 3 |
  | 🎲 Gambleren | the biggest bet, on a Daily Double or in the final |
  | 🧊 Iskald i finalen | right in the final with the biggest share of their points at stake |
  | 🔥 På hugget | the most right answers without a miss between them, at least 3 |
  | ⚡ Kjappest på knappen | the lowest average time to buzz, at least 3 times (players' devices only) |
  | 🎯 Skarpskytter | the best hit rate, at least 5 answers |
  | 🐢 Sterk avslutning | the most points in the last third of the board |
  | 🦅 Redningsmannen | the most right answers after someone else was wrong, at least 2 |
  | 💎 Storviltjeger | the most right answers among the most expensive questions, at least 2 |
  | 🧠 Kategorikonge | the most points in one category, with at least 2 right answers |
  | 💥 Dyreste bom | the most points lost on one answer |
  | 🌍 Allrounder | right answers in the most categories, at least 3 |
  | 🙈 Modigste forsøk | the most wrong answers, at least 3 |

  Buzz times run from when the question shows until the server gets the tap, so a slow network counts against a player.
  Only the first buzz on each question counts. Scores changed by hand on the admin page don't count towards the comeback
  and the lead. Changing a score or using **Angre** starts the reveal again.
- **Resultat** (`/rom/<code>/resultat`): one game's final ranking, when it started and when it was finished (or
  ended early), and a grid of every
  question showing who answered it right (✓), wrong (✗), nobody, or that it was never played. Opened from the
  landing page or the admin history. **Fortsett** opens the game's board again.
- **Statistikk** (`/statistikk`, opened from its card on the landing page): fun stats across every game that is over
  (finished, or ended early), to show the players on the TV. Tick one or more players at the top to compare
  them; with none ticked, it shows everyone. A player is a name: the same name in another game is the same
  player, whatever its letter case or spacing, so `Ola`, `ola` and `OLA` count as one. The page shows:
  - totals for the players picked: games, points, right answers and hit rate;
  - **Tabellen**, the leaderboard: games, wins and podiums (only games played to the end have a winner),
    points in total, on average and in the best game, right and wrong answers, hit rate, Daily Doubles and
    finals won, and the form (placings in the last five games; dashed = ended early);
  - **Utmerkelser**, awards such as *Kvissmester* (most wins), *Skarpskytter* (best hit rate, at least 5
    answers), *Gambleren* (biggest bet), *Dyreste bom* (most points lost on one answer) and *Erkerivaler*
    (the pair with the most games together);
  - **Utvikling**, two charts: points in total after each game, and points in each game. Hover over them (or
    focus one and use the arrow keys) to read every player's number at a game; **Vis som tabell** shows the same
    numbers as a table. They chart at most eight players, each in their own colour;
  - **Beste kategorier** per player (net points won in a category, with their weakest one), **Hvem eier
    kategorien?** for the categories played most, and **Hvem slår hvem?**, how often each player finished ahead
    of each other in the games they played together.

  A game only keeps the order of its last few actions (for **Angre**), so trends go game by game, not question
  by question. Manual score changes from the admin page count in the scores but not in any category.
- **Regler** (`/rom/<code>/regler`): a one-screen summary of the rules in Norwegian for the contestants, linked from the top bar.
- **Vertsvisning** (`/rom/<code>/vert`): open this on a **second device** to see the answer while you host. It follows the TV
  live, updating about a second after you open a question. It shows the question, the answer in large text, their
  pictures (small), who
  has answered wrong and the scores. Its only game controls are for [missing wagers and answers](#final-jeopardy-on-player-devices) in a dynamic final.
  Log in with the same password. **Vertsvisning** in the top bar of the board and the lobby shows a QR code to scan with
  that device (not on a narrow screen; without a password, anyone who scans it sees the answers). Each game under
  **Pågående spill** on the landing page has a **Vertsvisning** button, and the link is also on the admin page.
- **Music questions**: the question screen gets **▶ Spill av** / **❚❚ Pause** and **↺ Fra start** buttons
  (the space bar also plays and pauses) and plays a clip from a YouTube video or a local audio file. The YouTube
  video is never shown, only heard: the player is invisible because its title is often the answer.
  With buzzers, the clip stops when a player buzzes. It carries on from where it stopped when you tap ✗ or
  **Vis svar**, also when you paused it yourself, but not if you never played it or it had reached its end.
  See [Music questions](quizzes.md#music-questions).
- **Background music** (optional): paste the link to a YouTube playlist, or to one long video such as a two-hour mix,
  under **Bakgrunnsmusikk** on **Nytt spill**. It must be public or unlisted. A playlist is shuffled unless you untick
  **Tilfeldig rekkefølge**; a video starts over when it ends. The next game suggests the same music. The game then opens at `/rom/<code>/musikk`, with the music playing from the lobby on. It turns itself down
  during a question, pauses for music questions and the final, and carries on when you are back on the board. The top bar has
  **❚❚ Musikk** / **▶ Musikk**, **⏭** (for a playlist) and a volume slider (not on a narrow screen). If the browser blocks the sound at first, tap **▶ Musikk**. A board opened
  without the music has a **🎵 Start musikk** button. Videos in a playlist that can't be played outside YouTube are skipped, and
  leaving the game (**⌂**) stops the music. It is made for a laptop: an iPhone may not let the music resume by itself,
  or its volume be changed. The [notes about YouTube](quizzes.md#add-a-youtube-song) apply here too: ads, and the
  invisible player its API terms don't allow.
- **Picture questions**: a picture is shown under the question, as big as fits above the buttons. A picture for the
  answer appears with the answer, in the question picture's place. In the final, pictures are shown on the TV only,
  never on the players' phones. See [Picture questions](quizzes.md#picture-questions).
- **Admin** (`⚙`, `/rom/<code>/admin`): start a new game, adjust scores by hand, undo, reset the game, and
  **Avslutt spill** to end a game in progress without starting a new one (it moves to the history).
  **Slett spill** deletes a game for good, in progress or over: it leaves the history and the statistics, and can't be
  brought back. The quiz it was started from stays. The same button is at the bottom of the
  game's results page, which **Tidligere spill** links to. The admin page also lists
  every music question, so you can test that each clip plays before the game. **Historikk** lists the last 20
  games with their quiz, date and final standings, each linking to its results page.
- **Undo** reverts the last scoring action (up to 50 steps), for when you mis-tap.
- When every question has been played, the board switches to a **Kahoot-style podium**. **You control the
  reveal:** tap the screen (or the pulsing **Avslør …** button) to raise 3rd place, tap again for 2nd, and once
  more for the winner and confetti. Places 4+ appear under the podium at the end.
  **Tied teams** share a place and rise together on one tap, however many they are. On a tie for 1st the victory is
  shared: every winner gets the gold step and the celebration, and the heading turns into
  **Uavgjort – delt seier!** The button doesn't give that away beforehand. The next place is skipped, so after two
  winners comes 3rd place.
  Reload the page to replay the reveal, and use **Angre** if the last question was judged wrong.
  (Without JavaScript, the podium plays the same reveal automatically.)

## Polish (JavaScript and modern CSS, all optional)

- The tapped tile zooms into the question screen. This uses cross-document View Transitions, available in
  Chrome 126+ and Safari 18.2+; other browsers just navigate normally.
- **Vis svar** reveals the answer in place, without a page reload.
- Scores count up or down to their new value and flash green or red on the board.
- The phone screen is kept awake while the page is open (Wake Lock API, which needs HTTPS). iPhones only allow
  it after a tap, so the host view shows **Hold skjermen på** until the screen is kept on. If the button stays
  after a tap, the phone refuses; low power mode can cause that.
- Judge buttons ignore double taps and vibrate briefly on Android.
- *Reduce motion* in the phone's accessibility settings turns the animations off.

Game progress is saved in the database after every action. That means a reloaded phone browser or a
restarted server continues the same game. Each game keeps its own copy of the quiz as it was when the game
started. Replacing or deleting a quiz therefore never changes a running game or old results. Start a new game to
play the new version.

## Game-night tips

- Hold the phone in **landscape**. The layout is sized for a 16:9 TV.
- Turn off auto-lock and auto-rotate. Screen-mirroring (AirPlay/Chromecast) mirrors your whole phone,
  so silence notifications (Do Not Disturb).
- **Sound on the TV:** AirPlay mirroring from an **iPhone** sends the sound to the TV automatically. From a
  **Mac** (AirPlay or HDMI), check that the TV is selected as the sound output (Control Center → Sound) and
  that its volume is up. Play a clip from the admin list before the guests arrive.
- **Add to Home Screen** and open Kviss from that icon. It then runs full screen in landscape, with no address bar on the TV.

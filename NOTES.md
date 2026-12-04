# Ikemen Reader — detailed design notes and history

Moved out of CLAUDE.md on 2026-10-21 (it had grown past the size Claude Code loads well). Everything here is still
in force unless a later section says otherwise. Sections are in the order they were written; grep for a feature name
before changing it.

## Hardening (stress test, 2026-10-13)
- `save_folder_problem()` (sync_engine) refuses: blank/relative paths, files, whole drives, broad folders
  (home, Documents, Desktop, AppData, ProgramData, Program Files, OneDrive root, ...), and anything that is,
  contains, or sits inside the cloud folder. Enforced in the engine, play(), game settings, detection dialog.
  Game settings also warns when another game uses the same/nested save folder on This Device.
- Copies retry ~3 s on PermissionError (games holding files briefly), clear read-only flags; sync errors
  become "sync.failed" (playtime still recorded; startup upload retries). Closing is blocked while syncing.
- Library tolerates damaged/half-synced files: one bad game JSON is skipped, wrong-typed fields fall back to
  defaults, duplicate game ids (sync-app copies) are ignored; devices.json/folders.json/settings validated.
- Game ids: reserved Windows names prefixed with "_", max 80 chars, "game" if empty.
- Launch: processes followed through parent ids (launcher that starts the game from a sibling folder and
  exits), fast polling for the first 3 s, sleep/hibernate gaps not counted as playtime, "already running"
  detection with a "Wait for It to Close" mode (was "Watch It") (no pre-sync; syncs after it closes). psutil is slow on its first look at
  all processes (~4 s here) → `warm_up()` runs in the background when the window opens.
- UI: drop onto itself / vanished games ignored; window min height 520; message dialogs wrap (no QMessageBox).

## Full audit (2026-10-14) — what was hardened, keep it that way
- sync_engine: state file atomic + validated (`_load_state`), remembers synced file names (`files`) so a game's own
  "save (1).dat" / "x-COMPUTER.sav" is never taken for a sync-app duplicate (was a delete loop); only folders our
  deletions emptied are removed; content hashes cached by (path, size, mtime_ns); backups ordered by
  `_backup_order` (time, then number; "-10" sorted before "-2" and the newest got pruned); same-second backups
  numbered in creation order; registry export validated BEFORE any file/registry change; per-game RLock shared by
  all engines (`_LOCKS`, keyed by cloud folder + game) so startup upload / Play / restore never overlap.
- regsync: every non-text value round-trips (hex -> bytes for all kinds but SZ/EXPAND_SZ); `_valid()` before import.
- launcher: instant-exit games (psutil.Process may fail) handled; sync errors incl. ValueError -> "sync.failed";
  after a session each step (sync / playtime / title) fails independently.
- Admin games: Popen error 740 -> launcher._start_elevated() (ShellExecuteExW "runas" = Windows' permission
  prompt), then tracked by pid + game folder as usual; No -> ElevationDeclined -> "play.admin_declined".
  Mocked in tests; the real prompt is untested (needs the owner to click it).
- lnk: unterminated paths can't loop forever. luna: unknown game-list shapes -> "not found".
- library: `_atomic_write` retries ~3 s on PermissionError; artwork must be a plain file name (no ../); folders /
  devices files of any shape; NaN/inf in settings or games clamped; `_free_id` leaves room for " (n)" (long titles
  looped forever).
- devsync: shared names must be plain file names; colours validated; one publish at a time; unique temp names.
- app: `report_failure` / `@guarded` on every action that writes (message instead of silently doing nothing);
  `install_error_net()` logs anything uncaught to %APPDATA%\IkemenReader\error.log + one message; single instance
  (QLocalServer "IkemenReader-<user>": a second launch raises the first window); background tasks are parentless
  (`_LIVE_TASKS`) and drop results for closed windows (closing never freezes / aborts); exit waits <= 3 s;
  missing background picture not retried every frame; damaged cover images rejected.
- Round 2 (2026-10-14): close detection ~2 s (watch the game's own pids, rescan 4x/s, grace 2 s; was ~5 s) and the
  last stretch before exit now counts as playtime; "Synced" group balanced (+9 px after the text); message()
  is plain text unless rich=True and titles in <b>{title}</b> are html-escaped; titles shown as plain text;
  stuck-drag watchdog (_check_drag_button); adding an .exe the other device already added offers
  "Set Up on This Device" (_added_on_other_device: same exe file name or title) instead of a duplicate.
- VNDB (2026-10-14): vndb._request keeps HTTPS connections open (pool per host), fetch()/search()/covers()
  remembered per session, thumbnails (image.thumbnail / images.thumbnail) for previews, covers() asks VN +
  releases in parallel; VndbDialog prefetches the selected result's covers and searches as you type (300 ms
  pause, >= 2 letters or 1 Japanese character; `_gen` drops late answers). Playtime: launcher._ExactClock
  (GetProcessTimes + QueryUnbiasedInterruptTime(Precise)), stored to the millisecond (float seconds).
- Grid layout: covers start top-left (viewport margins 14/8/10/8: left edge = 29 px = the gap between covers);
  the owner prefers it to a centred grid.
- Hide/Show Statistics button (top bar, right of the status filter; LocalSettings.show_stats, default True, shared by
  Ikemen Sync, kept by Settings Save): hides playtime + last played on covers and the bottom bar (status stays).
  The sort/filter drop-downs are sized from Qt's own edit-field width (SC_ComboBoxEditField) + longest item + 6. Settings button: "Custom Library Background".
- One unexplained test error on 2026-10-14 (not reproduced in 4 further runs; likely a timing-sensitive
  process test in test_launcher). If it recurs, run `py -m unittest -v` to see which one.
- Live refresh (done): MainWindow._live_poll every 4 s runs Library.change_signature() in the background
  (games/, artwork/, saves/ (deep) and folders.json: names, sizes, mtimes); a change not made here refreshes
  the library (waits while dragging, playing/syncing, or a menu / modal window is open) with a short note.
  refresh() stores the signature after our own changes; _rebuild keeps scroll position + selection.
- Tests: 101 (13 sync attacks, registry/damaged-file/long-title/shortcut attacks). Random UI stress test (700-800
  actions incl. 162 drags, odd search text, theme/language switches) ran clean.

## Luna fix (2026-10-14)
- In the packaged .exe, Luna quit at once (exit code 1) and the app sat in "playing" for 90 s with no way out.
  Cause: PyInstaller's SetDllDirectory(_internal) is inherited by child programs, so Luna loaded our
  python314.dll. `outside.popen()` / `outside.normal_dll_search()` reset it for the moment of starting (then put
  it back) and drop _PYI*/QT_PLUGIN_PATH/QML2_IMPORT_PATH/_MEIPASS-in-PATH. Running from source is unaffected,
  so only a packaged test shows this. Verified with a packaged probe: Luna --Exec starts 大穢 again.
- Phase "starting" until the game appears (bottom line "Starting the Game..."), then "playing" ("Now Reading..." /
  読書中…). Luna exiting non-zero before the game appears -> play.luna_failed at once (offers Read Without Luna).
- Stop button (owner's request): while starting/playing the Read button says Stop (JA 終了). Before the game
  appears = stop waiting (play.cancelled, no dialog). Once running = WM_CLOSE to the game's visible windows
  (launcher._ask_to_close, like its X; the game may ask "Quit?"); still open after STOP_PATIENCE_MS (6 s) ->
  "Force Close / Keep Open" (launcher._force_close = kill; Keep Open re-enables Stop). Saves sync as usual after.
  Verified on 大穢: closes on the first request.
- Bottom bar while a game runs (MainWindow.bar_game / _bar_shows_running): nothing or the running game selected
  -> running game (Now Reading, Stop); another game selected -> that game (Read greyed, "Another game is running");
  bar buttons act on bar_game(). test_features.BottomBarWhilePlaying.
- Save folder suggestions (2026-10-14, owner's request): detect.suggest_save_folder() - the other device's save
  folder translated (inside its game folder -> this game folder; C:\Users\<other>\... -> this profile; else the
  same path), existing or not (a game never run here gets the folder created by its first sync); otherwise an
  existing save-named folder in the game folder, or a folder named after the game (title, exe stem, folder name;
  _GENERIC names like Start/BGI ignored) in the usual roots, going down single-child chains (Maker\Game\1.10),
  newest first. app.suggest_save() filters with save_folder_problem and skips cloud/app data/Luna/LE. GameDialog
  fills the empty box + hint (game.saves_from_other / game.saves_found); Read with no save folder ->
  _offer_save_folder() asks (Use This Folder / Find It While Reading / Cancel). Matches every hand-set folder.
- Silent sync (2026-10-14; owner chose silent over a Sync Now/Later pop-up): StatusChecker syncs on every check via
  SyncEngine.sync_if_safe (push when only this side changed, pull when only the cloud did; backups as usual); never
  the game being read (skip), never pulls into a game open outside us (launcher.already_running -> stays "pull").
  Checks: refresh / live change / after play, plus quiet re-checks from _live_poll (every poll while a "pull" waits,
  else every RECHECK_POLLS=15 polls, ~1 min; _quiet_check keeps the top bar from flashing Syncing). Status line:
  status.startup_uploaded / status.auto_downloaded. Conflicts: _offer_conflicts() pop-up (Choose Now / Later) when
  idle; games asked about go into _conflicts_snoozed until _live_poll sees a new remote change. SyncWorker runs
  before_launch with ConflictDialog (Choose Now, and right-click "Sync Now" for push/pull/conflict); Read and
  closing wait for it.
- Tests: 121.
- Wording (owner, 2026-10-14): the interface never names one cloud service; it says "a cloud service of your
  choice" / "your cloud service's app" (guide lists Google Drive, Dropbox, OneDrive only as examples). Code that
  handles OneDrive specifically (duplicate names, refused folders, save search) stays. Guide now also covers: what
  to pick after a blank-save-folder first session, games that make files on install, game waits for the choice,
  closing only uploads.

## Version 1.0.1 plan (agreed 2026-10-15; work through in this order, owner tests each step)
1. Quick fixes: right-click menu: "Restore an Earlier Save" below Open Save Folder + Open Game Folder; remove
   "..." from menu items / buttons (done); progress + status texts KEEP theirs ("Searching...", "Now Reading...",
   "Search..." placeholder) - owner's call. Button order: Cancel
   always far left, main action far right (ask() helper + multi-choice pop-ups put Cancel last today). Read /
   Stop button: slow slight rhythmic pulse on hover (~3%, ~1.6 s), nothing when greyed. Library scrollbar
   fades sooner (~0.6 s). Edit window scrolls like Settings. VNDB "not connected" on first try: retry once
   on a fresh connection. Drop-down flicker (laptop only): owner thinks it was a one-off glitch;
   keep Qt's own style + the sliding-open animation (owner likes it). Forcing windowsvista + no animation was
   tried and reverted. Applied: QComboBoxPrivateContainer gets the input colour (no pale frame while
   sliding open); the bottom-bar status drop-down isn't touched by refreshes while its list is open.
2. Grid: Steam-style covers - today's size = minimum, covers stretch to fill each row, a new column when
   one more fits at minimum, equal gaps left/right, crops unchanged. Drag auto-scroll near top/bottom edge,
   faster the further you push (DRAG_SCROLL_*; not over trash / "‹ Library"). DONE: MainWindow._fit_grid (Qt's
   grid always reserves PM_ScrollBarExtent + 1 px, taken from the right edge; viewport margins top/bottom 0 so covers
   slide under the bars). First row was 12 px below the top bar (hover + selection outline touched/crossed it);
   now first row and last row sit ROW_GAP (36 px = the gap between rows) from the bars: Qt ignores spacing with a
   grid size, so LibraryGrid overrides visualRect/indexAt (+GRID_TOP_SHIFT 24), updateGeometries (scroll range
   + GRID_END_EXTRA), scrollTo + scrollToItem (Qt's scrollToItem bypasses the virtual scrollTo).
   Opening size: width 1200, height fitted on first show (MainWindow._fit_start_height) to START_ROWS = 2 rows with
   ROW_GAP above/between/below (1200x833 on the PC; at 800 the 2nd row sat 3 px above the bottom bar), capped
   to the screen. Background picture: KEEP as before (pinned-crop trial rejected: laggy,
   disorienting). Cover-size slider: not now (future idea).
3. Titles: hover titles - English breaks only between words; Japanese shrinks one font size when it
   overflows by 1-2 characters, else wraps (kinsoku: no line starts with 。、ー」 etc.). Added-game title:
   ignore engine names (AdvGame Module, codeX RScript, TVP(KIRIKIRI)..., Stuff スクリプトエンジン, AVGEngineV2,
   words engine/エンジン/module/script/platform/core), then best of folder/exe name (prefer Japanese,
   prefer the fuller one: Reli vs Relirium), strip edition tags and 『』 around the whole title. DONE (app.wrap_title / fit_title,
   titles.guess_title / is_engine_name; tests AddedGameTitles, HoverTitles).
4. Lights + bookmarks: new LAVENDER light (~#A98BD9) = synced, set up on this device, not yet on the other
   (top bar still "Synced"; Custom Theme + guide). Folder light = pie with EQUAL slices, one per colour
   present (max 6), most important first from 12 o'clock clockwise; whole pie breathes at the normal calm
   pace (no busy/steady per slice); each slice's glow in its own colour. Bookmarks: ribbon in the shape of
   assets/Bookmark.png, solid colour, no outline, top-right corner starting exactly at the cover's top edge
   (not above: clashes with the selection outline); no reading status = no bookmark; also on covers inside
   folders and in the folder mosaic. Colours (Custom Theme): Finished muted gold, Reading muted silver,
   Plan to Read muted bronze, Dropped muted rose. Toggle: bare icon button (Bookmark.png recoloured) between
   Edit and the trash can, like show_stats (setting at END of LocalSettings); hover: off = one nudge,
   on = steady rocking (TrashButton motions). In the guide. DONE: bookmark = cached pixmap (_bookmark_pixmap; drawing the
   shape per frame tanked the 60 fps light redraws), flat fill + chunky border (~1/7 of its width, colour role
   mark_border, default #1C1C1C), rounded outer tips, SHARP notch point, width 12.5% of the grid cover width.
   Edit | bookmark | trash are a sub-layout (2026-10-17): the bookmark ICON sits exactly midway with 36 px clear
   space each side (measured in pixels; spacing 18 / 2 between the boxes), the trash can unmoved. Status changes (_set_status) repaint
   at once and record the signature (_own_change) so the live poll doesn't reload.
5. Detection: save-folder suggestion must match the WHOLE title / full exe name / game folder name (not one
   word: "black" matched Documents\BLACKcyc\SaDisticBlooD_savefiles for Black Sheep Town), folder must hold
   save-like files, more than one candidate or any doubt -> suggest nothing. Other-device translation stays.
   Registry: key clearly named after the game/maker/exe -> filled in automatically, not asked; obvious noise
   ignored; unsure -> the pop-up gets separate "Save Folder" and "Registry" sections (unsure keys unticked).
   DONE: detect._whole_names/_same_game/_looks_like_saves/_save_subfolder (engine clutter -> the one save-named
   folder below), 2+ candidates -> nothing (PC check: 12/14 exact, 2 ambiguous empty, 0 wrong).
   detect.registry_confidence: "sure" (key named after the whole game) -> stored, shown as a note;
   "maybe" -> unticked checkbox (ticked when no folder changed at all); our own / Luna / LE keys ignored.
6. Folder sorting: in the sort drop-down under a divider: Folders First / Mixed / Folders Last (independent of
   the sort; folders sorted by the same rule: latest game / total hours / name). Custom order inside folders:
   drag to rearrange (drop marker), synced, new games go last, "Custom" in the sort drop-down inside a folder
   (starts from the order being viewed); mosaic shows the first four.
   DONE + extended (owner): Custom is also a LIBRARY sort (SORTS gains "custom"); drag between covers anywhere
   (gap / outer 20% of a cover = move, middle = folder as before; folders draggable to rearrange); doing it in
   another sort switches to Custom from the visible order (status.now_custom). Storage (cloud, shared):
   order.json {"library": [ids, "folder:<id>"]}, folders.json per folder "sort" ("" = Same as Library) + "order".
   Folder placement LocalSettings.folder_place (END field, Ikemen Sync shared), greyed while Custom; sort drop-down
   items via _sort_choices/_fill_sort (tick icon); in a folder: Same as Library + 4 sorts. Library.set_folder takes a
   game out of the list it leaves (so it lands at the end of the new one). Search/filter: no rearranging.
   FINAL owner decision (2026-10-15, after several rounds): menu = Title / Most Played / Recently Played |
   Folders First / Folders Last / Folders Mixed | My Arrangement (three groups, visible lines); NO ticks; nothing
   highlighted when a drop-down opens; folder options greyed when there are no
   folders. Folder options = a remembered setting (folder_place, saved, Ikemen Sync) for the three automatic sorts
   (folders mixed in / grouped front / back, always in that sort's order; folders placed by name / total hours /
   latest game - their inner order never matters). They never switch to My Arrangement. MY ARRANGEMENT (sort
   "custom", 自分の並び): hand-made order, kept when you switch away, restored when picked; dragging anything
   switches to it from what's on screen. In My Arrangement the folder options re-place the folders by
   LocalSettings.last_sort (the automatic sort used last, default hours; set when picking a sort, dragging away
   from one, or picking My Arrangement), games keep your order: First/Last group them, Mixed puts them in the
   exact slots that sort would give them (_place_folders). Inside a folder: 3 sorts | Same as Library / My Arrangement. Sort/placement picks go
   through activated -> choose_sort (deferred) and glide (_positions/_slide_from); no refresh/save check.
   Drop-downs are ThemedCombo (layered popup + own mask slide: no white first frame). Top-bar status label has
   a fixed width (longest of Synced/Syncing/Error) so the bar never shifts.
   ThemedCombo's layered popup keeps showing its LAST picture: it repaints every slide frame (the repaint at
   show time doesn't reach the screen). Sort picks only move marks (_mark_sort; list rebuilt only for folder
   in/out + language); the tick moves on view.pressed (Qt blinks + closes before activated), without moving
   the highlight (Qt picks the highlighted row on release). Diagnostics: IKEMEN_DEBUG_STALLS=1 writes freezes
   > 0.5 s (all threads' stacks) to %APPDATA%\IkemenReader\stalls.log.

- Folder open/close (2026-10-16, owner chose cohesion over the old zoom): the SAME fade as search. open_folder /
  close_folder -> _apply_filter(select, after_rebuild): library fades out, then the folder's games fade in (and
  back); closing brings the folder's own tile in first (selected). FolderTransition / _covers_snapshot / _tile_rect
  removed. Leaving pictures carry a shift (the "‹ Library" bar moves the grid) so they stay put on screen.
  Read button: only the bevel scales, the label stays.

- Auto-updater (owner's request, 2026-10-15; updater.py): checks GitHub's latest release on every start (packaged
  program only; IKEMEN_UPDATE_CHECK=1 shows the question from source). Settings "Install Updates Automatically"
  (LocalSettings.auto_update, default off, per device, under Launch Program on Startup). Off: "Later | Update Now" with
  release notes -> UpdateDialog (progress, Cancel) -> restart. On: downloads in the background, "Later | Restart
  Now"; Later = installed when Ikemen Reader closes. Download verified against GitHub's asset SHA-256 digest;
  unpacked into <program folder>\update\new (build.py creates update\; falls back to %APPDATA%\IkemenReader\update
  if not writable). install-update.ps1 (UTF-8 BOM, hidden PowerShell) waits for our pid, moves each item of the
  release (exe, _internal) into place, old ones to update\previous, rolls back on failure, logs update\update.log,
  restarts. Only the release's own items are replaced (owner's Google Drive.lnk etc. stay). Never while a game
  runs / saves sync. last_version.txt -> "Updated to X" note. Release zips must keep the layout
  "Ikemen Reader/Ikemen Reader.exe" and be named *Ikemen*.zip; tag = version ("1.0.1").
  1.0.0 has no updater: 1.0.1 is installed by hand; 1.0.1 -> 1.0.2 is the first automatic update.

## Sweep before 1.0.1 (2026-10-15)
- Guide: title guessing, VNDB suggestions, edge-scrolling drags, a folder's own My Arrangement, search showing games
  inside folders, Backspace; "Making It Yours" follows the Settings order. Still nothing about the easter egg / Anki.
- Text: tooltips that are sentences end with a full stop (EN + JA); JA fixes: フォルダーを先頭に / 末尾に / 混ぜる
  (混在 can't take を), no まだ+未 doubling, admin hint says right-click the icon, 後で everywhere, 元にするテーマ.
- Animations: see "Animation pass" above. Fixes found while stress testing: Edit window's Cancel/Save touched
  (BUTTON_GAP = 8 on every button row, pop-ups were 16, others 6-11); status drop-down shows No Status with
  nothing selected. Random UI stress (21 action kinds incl. drags, other-device changes, language/theme switches,
  300 games + background, no delays): ~13,000 actions, 0 errors. Packaged 1.0.1 built and run; the real updater
  swap rehearsed on the 134 MB build (updated, previous kept, extra files kept, restarted). Tests: 161 (162 after the tweaks).

## Tweaks after 1.0.1 (2026-10-15)
- Ikemen Sync folders are `<cloud>/device_settings/Device 1|Device 2` (devsync.FOLDER_NAMES; old PC/Laptop folders
  renamed on publish). A computer that switched numbers swaps the two folders (devsync._tidy_folders, by the
  "computer" in each settings.json) so nothing is overwritten.
- Mixed versions (other device on 1.0.1): saves sync as before (sync_engine unchanged). 1.0.1 still shares into
  device_settings/PC|Laptop: _tidy_folders keeps whichever copy has the newer shared_at. 1.0.1 drops Game.names /
  names_for whenever it saves a game (unknown fields); the new version just fetches them again. 1.0.1 can't read
  the new Device 1/2 folders, so its "Copy Settings From Device N" finds nothing until it's updated.
- Hover text drawn with Qt.TextDontClip (Hiragino's descenders touch the bottom of the line box: the g of Reading).
- FitsScreen._top_up: after laying out, grows the window by whatever the scroll bar still has (estimate was 1-16 px
  short: a scroll bar with nothing to scroll). Scrolls only when the screen really is too short.
- Menu / drop-down dividers: crisp_line() snaps to screen pixels; right-click menus drawn by the MenuLines app event
  filter (style sheet separator transparent). At 125 % / 150 % scaling the two dividers were 1 vs 2 px.
- Save-location pop-up: Ask Me Next Time far left, Somewhere Else | Use This Folder right.
- SmartScreen ("Windows protected your PC") on a fresh download stays: owner won't pay for code signing. Updates
  via the updater don't trigger it (no Mark of the Web); manual install: zip Properties -> Unblock.
- Grid evenness checked at 100/125/150/175/200 % scaling (red-cover pixel probe): gaps between covers identical,
  outer edges +1 screen px (leftover of whole-pixel covers), rows top/between/bottom within 1 screen px. No change.
- Search pass 2 (2026-10-15, owner: "abuse the search"): bench = scratch searchbench.py (owner's library copy +
  look, keystrokes from a precise timer, every grid paint timed), filmstrips, random fuzz (3,900 actions, 0 errors).
  * Main cause of search stutter: launcher.warm_up / _related_processes asked psutil for each process's ppid =
    psutil rebuilds the whole ppid table per process (~10 ms GIL each, 3.5 s for ~340 programs). Now _parents() =
    ONE psutil._pswindows.cext.ppid_map() call (fallback: per process) via _scan(); warm_up no longer asks ppid.
    First scan 5.3 -> 2.4 s. hold_warm_up(hold, who) = set of holders (egg + "grid": slides/springs/drags).
  * Late frames (>20 ms) per run: ~100 -> ~25 (rest = idle light-pulse paints); on 1 core at 150 %: 149 -> 31.
  * title_sort_key lru_cached (34k calls per run at 220 games). Main anim QTimer now PreciseTimer.
  * SEARCH MOTION (owner, final 2026-10-16: "no more sliding"): nothing slides in search. A cover whose place
    changes fades out there and back in at its new place; covers keeping their place stay still. OUT (LEAVE_S 0.16,
    shrink 0.12) then IN (ARRIVE_WAIT 0.1 later; APPEAR_S 0.36 fade + grow + rise, stagger 25 ms, max 0.15 s).
    Grid changes once typing pauses (SEARCH_PAUSE_MS 120, MainWindow._search_pause; status/sort changes at once;
    tests use search_now()). Leaving pictures = list of groups (MAX_LEAVING_GROUPS 4): a new change never cuts an
    earlier fade short (was ~27 pops/run); snapshots include arriving covers (bare paint draws them), so a cover
    taken away mid-arrival fades from how it looked. Arrivals drawn beneath (under_pass), held while a leaving
    picture still shows in their place (_hold_blocked_arrivals). Rejected on the way: spring glides, row-change
    swaps + gliding mix ("sliding on some things and not on others is awful"). Drag-and-drop slides unchanged. SORT changes fade the same way
    (choose_sort -> _apply_filter; measured: no late frames during the fade, slides had 34-54). View choices are
    saved VIEW_SAVE_DELAY_MS 900 later (_save_view_choice; closeEvent flushes) so saving never competes with a fade.
    Checks: overlap.py 0 blended frames, pops.py 0, searchfuzz 0 errors.
  * "No Results Found" / 見つかりませんでした (grid.no_results): drawn faint in LibraryGrid.paintEvent, fades
    (no_results 0..1, NO_RESULTS_S) when searching/filtering and nothing matches. 2.7x the UI font; centred on
    the grid widget's own rect (NOT the viewport: its margins change with the scroll bar / re-centring).
  * "No Results Found" only once the last cover has gone (_no_results_target), vanishes in the frame covers return,
    sits at NO_RESULTS_Y 0.44 (optical centre), rises NO_RESULTS_RISE 8 px as it fades in (0.3 s).
  * Search arrivals never decode covers mid-frame: an arriving tile whose cover isn't in memory
    (MainWindow.cover_ready / CoverCache.ready) stays hidden, its delay sliding on, while want_cover ->
    _load_wanted_covers decodes it in the background (accept(urgent=True): kept past the budget until drawn);
    unreadable ones -> _cover_given_up (drawn the usual way). Cold reveal of 22 covers: 100-120 ms freeze -> none.
  * Matching (owner's rules): kanji in query -> substring anywhere; kana -> title starts with it; Latin/numbers ->
    start of a word (_words: Latin/number runs; one query word may run on across words: "sakuranotoki"; several
    = each starts a later word, in order, gaps allowed: "girls 1", "sakura toki"); numbers = that whole number anywhere ("1" = volume 1, not "11月"; in multi-word queries
    a number word must match exactly); ONE letter = names that begin with it only (owner: "a" found Bunny's via "Rent-a-Mom Agency").
    Over title + VNDB names (library.matches_names; folders too: a folder whose name matches shows as its tile
    in search results, placed by folder_place / its My Arrangement spot; with a status filter only if it holds one). Fold: NFKC, casefold, katakana->hiragana, apostrophes dropped.
- Search by other names: Game.names / names_for (VNDB title, alttitle, every titles[].title/latin, aliases; max 40)
  fetched by MainWindow._fetch_names after refresh (only with Settings VNDB on; one batched vndb.names() request;
  written into the cloud game file so both devices have them; failures retried next start). library.matches_search
  + search_key (NFKC, casefold, katakana -> hiragana, no spaces/punctuation). In the guide.

- Folder light checked: one equal slice per COLOUR present (99 lavender + 1 green = halves, verified). A "2/3 lavender"
  sighting was blue (playing/pull) + lavender + green: blue #6FA8DC and lavender #A98BD9 look alike at dot size.
  Owner REJECTED (2026-10-15) a redesign preview: shadow instead of the ring, slice gaps, lavender #BE7FD8,
  borderless slimmer bookmarks, slide/swell animations. Keep lights + bookmarks as they are; don't re-propose.

## Sweep after the search / fade work (2026-10-16)
- Fixed: i18n key "conflict.later" was defined twice (the Choose Now / Later pop-up showed "Decide Later (Don't
  Change Anything)"): the pop-up now uses "conflict.ask_later". Unused imports removed (pyflakes clean on the
  touched modules), dead _settle_grid removed, lazily-created MainWindow state (_names_busy/_names_tried/_view_save)
  now set up in __init__. Guide's search paragraph rewritten (it had grown into one run-on sentence).
- Checks: 169 tests; random stress 3,200 actions (0 app errors; the 220-game copy shares save folders between
  duplicates, so its conflict pop-up is expected); overlap 0 blended frames; all-pairs 840 changes clean.
- ConflictDialog(other_set_up=...): when the game isn't set up on the other device, the cloud copy can only have come
  from this device (sync record lost / files moved): conflict.body_solo + conflict.cloud_solo ("Uploaded From This
  Device Earlier") instead of "(Other Device)". The date shown = newest mtime in the cloud copy (copy2 keeps mtimes).
  Same rule everywhere (owner: "not changing it would just be wrong"): MainWindow.only_here(g) / solo_key(key, g)
  pick "<key>_solo" wording for the status line + tip, Sync Now's "nothing was changed", Read refused
  (play.not_launched_conflict_solo); lists of games (Choose Now / Later pop-up, top-bar Error tooltip) use the
  "_mixed" wording when any game in them is set up only here. Guide: one added point (EN + JA).
- Pop-up text pass (2026-10-16, EN + JA, every dialog / message box): natural overall; fixed conflict.body_solo
  ("It" -> "The game"; JA double の, この->その), sync.tip.conflict_solo (split the bracketed aside), update.ready JA
  (〜するか、〜されます mismatch -> two sentences). Owner-chosen wording untouched.
- Lights (owner, 2026-10-16): "Not Set Up on This Device Yet" got its own YELLOW (#E6D95A pale lemon, kept clear of
  the golden amber; preview checked at real size), steady, second in LIGHT_ORDER (after red: it needs you). Grey now
  = no saves yet / save at least once / checking. Theme role light_yellow; guide updated (EN + JA). Folder slices:
  colours are pixel-identical in a split light (owner's "purple looks different" = simultaneous contrast, no change).
- First sync on a device (the mirror of _solo): SyncEngine.has_synced(gid); MainWindow.first_sync(g) = set up on both
  but never synced HERE -> a mismatch means this device already had files (often made by the game on install).
  solo_key() picks "_solo" first, else "_first": conflict.body_first, sync.state/tip.conflict_first ("First Sync:
  Choose Which Saves to Keep"), sync.conflict_unresolved_first, play.not_launched_conflict_first; lists use "_mixed".
- Added-game titles + "already added on the other device" (1.0.3, owner's report "recognised as another game"):
  BGI's exe calls itself "Ethornell - BURIKO General Interpreter" - not caught as an engine name, so two different
  BGI games guessed the SAME title, and both are "BGI.exe" -> _added_on_other_device matched them. Fixed: _ENGINE
  knows interpreter/ethornell/buriko/advhd/malie; _added_on_other_device ignores generic exe names
  (titles.is_generic_name: Start/BGI/SiglusEngine/...) and engine-name guesses; guess_title strips leading
  [date] [circle] tags (strip_leading_tags) and "HD" (stand-alone, or attached right after Japanese); _JA now
  includes 々〆〇 (素晴らしき日々 ends in 々).
- Test libraries are copies of the real games: their PC save folders are REAL. Syncing in a temp cloud only uploads
  into the temp copy, but keep it that way (never point a test at G:).

## Fewer guesses (2026-10-16; planned on the laptop, built on the PC; owner: "no guesses unless almost entirely certain")
- Girls Book Maker got Documents\Books from the loose after-play detection (owner confirmed). Already corrected by
  hand in the library.
- After-play detection (detect.find_folders) uses the whole-name rule (_same_game) like suggestions: one shared word
  ("Book" in "Books") no longer counts as "named after the game". Candidate.sure for folders = a save-named folder
  inside the game folder, or one named after the whole game with save-like files. DetectDialog ticks a folder only
  when exactly one is sure; otherwise nothing is ticked and "Use This" stays greyed until the owner picks.
- Browse (owner's rule): a filled-in box opens there (a file preselected; a path that doesn't exist yet -> nearest
  existing parent). Empty box: SAVE-FOLDER pickers (GameDialog._pick_save, DetectDialog "Somewhere Else") open the
  game's folder (owner's original request); every other picker opens THIS PC (app.THIS_PC clsid: URL, verified on
  the PC: Windows' dialog opens on This PC). All pickers go through app.pick_folder / pick_file / pick_files
  (browse_start(path, fallback)).
- Save folder set by hand (Edit with a changed save folder / registry key, a new game, "Set Up on This Device",
  or filled in automatically): MainWindow._ask_now -> if the next check finds a mismatch (both sides have DIFFERENT
  saves; an empty side = silent sync as before), _offer_conflicts skips Choose Now / Later and goes straight to
  "which saves to keep" (sync_now), even if Later was said before.
- Other device's save folder fills in this one (owner wanted it in real time): MainWindow._fill_save_folders runs
  after every refresh (start, live change from the other device within one 4 s poll, own edits) -> app.certain_saves
  (background) -> detect.certain_from_other_device: (a) inside the other device's game folder -> same place in this
  game folder (exe must be set here; folder needn't exist); (b) under C:\Users\<other>\ -> this profile, only if the
  folder exists here with save-like files. Never replaces a set folder, never a folder another game here uses, never
  the game being read. Status line status.save_filled; then the usual check (empty here -> silent download).
- Settings window opens no taller than the main window (SettingsDialog._height_cap via FitsScreen); the rest scrolls.
- Guide (EN + JA): detection ticking, "asked straight away", automatic fill-in, Browse.
- Not done (explained to the owner): "fresh game -> keep the launching device's saves without asking" (could
  overwrite real progress on the second device). Signing / SmartScreen: owner said ignore for now (Microsoft Store
  free for individuals since Sept 2025 but MSIX breaks our updater; Azure Artifact Signing is monthly).
- Tests: test_features.FewerGuesses (9).

## Statistics restyle (2026-10-17, owner picked from mockups)
- Wording follows the Read button: Time Read / Last Read (JA 読書時間 / 最後に読んだ日), never played = Not Started
  (未読). Sort names (Most Played / Recently Played) unchanged (owner's earlier final decision).
- Bottom bar (owner's FINAL pick of four mocked-up layouts, 2026-10-17, after a centred TIME READ / LAST READ block
  with dividers was tried and dropped: hard to space well): StatsLine on the sync line, right after the sync status
  (LEAD 16 px): "[clock] 12h 05m   [calendar] 3 Days Ago", same look as the cover hover (numbers bright, units
  small muted, icons in the text colour, level with the sync text). Groups that don't fit the width are left off
  the end (date first); d_sync keeps its full width (policy Maximum). Tooltips: time -> per device (This Device /
  Other Device; both always listed, 0 = Never Played, also over "Not Started"), date -> last read per device (owner, 2026-10-17): Game.last_played_by {device: time} (END field,
  set by record_session; 1.0.4 and older drop it when they save a game) + Game.last_played_on(m): a time / 0 = Never
  Played / None = Not Recorded (both devices read it before per-device dates: the shared last_played can't be told
  apart; one device only -> it's that device's). Folders: latest per device.
  After a session the time ROLLS UP (owner, 2026-10-17: counting showed nothing after a short session - minutes
  only): StatsLine._roll - changed numbers slide up / fade out, new ones rise in, the clock stays (hand sweeps), a
  shape change (45m -> 1h 10m, Not Started -> 5m) rolls the whole time and the space glides between widths.
  SmoothTip follows the mouse on a VsyncClock (thread waiting on DwmFlush = once per real screen refresh; the PC's
  screen is 143 Hz, where 16 ms timers = 62.5 steps/s landing 2 or 3 refreshes apart = judder). The rest of the app's
  animation still runs on 16 ms timers (could move to VsyncClock too if the owner notices judder elsewhere).
  Hover pop-up wait TIP_WAKE_MS 200 (350 felt slow; later ones are instant for 1.5 s anyway - Qt's fall-asleep delay).
  The roll starts only after the bar's cross-fade + COUNT_UP_SETTLE_S 0.25 (count_up(delay); the old total sits still
  meanwhile): starting with the fade, a short session's roll was mostly over before it could be seen (owner).
  Count-up after a session waits (COUNT_UP_WAIT_S 15) until the bar's total is the new one: the bar updates the
  moment the game closes, the new playtime arrives with the background re-read (it used to start on the old total and
  drop itself). Folders: total time + latest read. Bar title = ElidedLabel ("..." + tooltip).
- Cover hover (owner's pick): one level line "[clock] 12h 05m   [calendar] 3 Days Ago", icons + date in the number
  style (white, medium), units smaller/softer; icons centred on the digits (digit_middle). Reading status left out
  (the bookmark shows it); with Hide Statistics the status text shows as before. Narrow covers drop the date first.
  Folder hover: "4 Games  [clock] 31h 20m". Runs drawn by draw_runs / runs_width; icons stat_icon (cached).
- Relative dates: Today, Yesterday, N Days Ago (2-13), N Weeks Ago (14-31 days), then "Sep 12" this year, full
  date before; future times (other device's clock) = Today. Capitalised like the rest of the UI.
- Motion (owner chose 1+2+4+5 of the offered ideas; NOT a count-up on every selection): bar values change
  with the bar's one cross-fade (see "The bottom bar's ONE cross-fade") when another game/folder is shown; after a reading
  session Time Read counts up from the old total (COUNT_S 0.8, ease-out; MainWindow._count_up set in
  _play_finished) while the clock's long hand sweeps once (stat_icon sweep, not cached). Cover hover stagger (stats
  line 60 ms after the title) was tried and REMOVED by the owner: the line fades with the title. Title on hover sits
  STAT_TITLE_LIFT 3 px higher above a stats line (not with stats hidden). Bar title = ElidedLabel ("..." + tooltip).
- The refresh after a session briefly hides the line: _count_up waits up to 3 s for its game.
- Tests: test_features.Statistics (5).

## Rename from the bottom bar (2026-10-17, owner's request)
- Click the game / folder name in the bottom bar (ElidedLabel.clicked, I-beam cursor when renameable) -> d_title_edit,
  a normal text box (owner rejected an underline; padding 2/1 px, none at the sides: 5 px overlapped the stats line) that FLOATS over the
  name (child of the bar, not in the layout: the bar keeps its height, the text stays exactly where the name was;
  the label is blanked meanwhile). Its width follows what's typed (_place_title_edit), never past the drop-down.
  Enter, focus loss or a click ANYWHERE else (ClickAway app filter, also on empty background) saves: game ->
  library.update(title, title_locked=True, manual_title) like a title typed in Edit; folder -> rename_folder.
  Esc cancels; empty / unchanged = nothing; taken title -> report_failure. The window's Enter / Backspace / Esc
  shortcuts are held off while typing (eventFilter ShortcutOverride). Guide (EN + JA). Tests: RenameFromBar.
  Gotchas fixed: ClickAway must ignore the press passing through the window object first (it closed + reopened the
  box on every click inside it, re-selecting all); the label spans the whole bar, so the text cursor and the click
  only count over the name itself (ElidedLabel._over_text).
  Enter used to save AND start the game (the key went on after the box closed): the filter now consumes it, and
  focus goes back to the grid (not the Read button). The box is offset so its text sits exactly on the name
  (measured pixel-identical, EN + JA): pad_x 11 (Qt adds 2 px inside), box bottom = name bottom + 4.
- Owner's spacing fix for the box (three rounds): name and stats line 9 px apart (info spacing, was 2); box padding
  2 above / 1 below (box bottom = name bottom + 3, text still pixel-identical); the name + stats block raised 2 px
  (bar top margin 23, info bottom margin 3: everything else unmoved) so it's centred on the dark band (bar + status line);
  rename box: no side padding (3 px beside the text = the space above / below); title text is flush with the sync light.
  Start-up height (_fit_start_height) is 1 px short of the full gap below row 2: exactly flush let the third row's
  top edge show as a 1 px line on the owner's screen. Read button
  scaled with it and its text a little more than the scale (17.5pt, padding 6px 32px, radius 10: 36 -> 43 px
  visible; margin 4/3/2/3 so it's exactly centred on the dark band, 31 px above and below); bar 81 px. Edges (measured in pixels): Read button 25 px from the left, trash ICON 25 px from the right
  (bar right margin 12: the trash box has room round the icon for its wiggle). JA folder count: {n}ゲーム (was {n}本).

## Status line fades (2026-10-17, owner's idea)
- FadingStatusBar (MainWindow.setStatusBar): bottom status messages fade in (0.2 s), fade out when cleared or timed
  out (0.3 s); a new message replaces an old one out-then-in (old out in 0.15 s), never both. Drawn by us (text
  position measured identical to Qt's own); showMessage / currentMessage unchanged. Tests: FadingStatus.

## Empty library message (2026-10-17, owner's request)
- No games yet: "No Games Yet" / ゲームがまだありません (owner's wording; was a long drag-or-click sentence) drawn on the
  grid exactly like "No Results Found" (same size, faint colour, fade + rise; MainWindow.no_results_key remembers
  which message so it doesn't change words while fading out). Adding the first game: it fades out, then the cover
  fades in (refresh -> _slide_from({}, appear=True)). The self.empty label is now only for a missing cloud folder.
  The fade step is capped at two frames (the window's slow first frame jumped it to the end).

## Smoother Read button / lights / status time (2026-10-17, owner)
- PulseButton is drawn by us now (not the style): colour eases (greyed / ready / hover, COLOUR_RATE); label + size
  change at once under the bar's one cross-fade (the per-label fade + width glide were removed). Same size and place as before (margins 3/4/3/2, radius 10, measured).
- The button said "Now Reading" during the save sync just before / after a session: now just Read (see "Session look").
- Lights cross-fade on a PULSE change too (starting = blue busy -> playing = blue calm jumped mid-breath):
  CardDelegate._light_fx keys on (colour, pulse).
- Status line: a playtime in a message (status.played_for, now "Read for {time}" / 読書時間：{time}) has bright
  numbers and small units (FadingStatusBar._runs). 
- The words beside the bar's sync light (d_sync = SyncStatus, was a rich-text QLabel): change at once under
  the bar's one cross-fade (its own out / resize / in + dot easing were removed). Tests: SmoothReadButton.
- Drop-down arrows point the way the list will open (ThemedCombo._opens_up: no room for the list below on the screen
  -> property opens_up -> ICONS["chevron_up"] via the style sheet), updated when the window moves / resizes, and
  corrected to the real way on opening. Mostly the bottom bar's status drop-down with the window low on screen.

## Changing window titles (2026-10-17, owner)
- Window title -> game title: titles are counted while the game runs (votes per look). titles.session_title: one
  title held >= 80 % of the session -> it; titles that kept changing (chapter / scene in the title) -> the longest
  piece all lasting ones share (split at " - ", |, ：, brackets...; a title shown < 5 % e.g. "Goodbye!" ignored),
  nothing shared -> no rename. launcher: a session title that differs from the last one (Game.auto_title) keeps
  only what both share (shared_part); nothing shared = a real new name, taken. Locked titles never change.
  Tests: ChangingWindowTitles.

## Smooth hover popups + Read button centre (2026-10-17, owner)
- All hover popups are ours (install_smooth_tips in main: TipTiming proxy style = wake-up 350 ms, TipManager app
  filter -> SmoothTip): fade in 0.12 s / out 0.1 s, follow the mouse at 60 fps (eased) while it stays on the thing,
  vanish when it leaves; placed below-right of the pointer, above it when there's no room below, kept inside the
  window. A widget can narrow its spot with tip_at(pos) -> (text, zone): StatsLine (exactly the time / day),
  SyncStatus (light + words), ElidedLabel (the shortened name only - the label spans the bar). Nothing else uses
  QToolTip any more.
- Read button grows / shrinks on BOTH sides around a fixed centre (see "The bottom bar's ONE cross-fade": fixed slot;
  PulseButton.on_width re-measures the bar margin on label / font changes) (measured: +-1 px for every label, EN + JA; Read itself still
  25 px from the edge). Tests: SmoothHoverPopups.

## Session look: Syncing mirrors the real sync (2026-10-17, owner's rule)
- The BUTTON only ever says Read or Stop (owner, final: a Syncing label / greyed moment was a blink of noise):
  Stop while the game starts / runs, Read otherwise; never greyed around a session (presses are ignored while a
  worker runs). The light + words show syncing only while the saves really sync AND only once that has taken
  SYNC_SHOW_AFTER_S (0.3 s, from the sync's own start): a quick sync is never shown. MainWindow._session_look ->
  (label, light). (Tried first: a fixed 0.8 s minimum, then a Syncing label - both dropped.)
- On close the bar updates at once (_play_finished -> _update_details); the new playtime / count-up follow when the
  background re-read lands (it used to wait for Google Drive: the "pause").
- After a session the library is re-read in the background (refresh_soon: _load_library in a task, _apply_library
  on the main thread): Google Drive is busy with the fresh upload and stalled the window (the "stutter").

## Launch / close frame drops (2026-10-17, owner: "frame drop on both sync light changes")
- Measured: during a launch's first seconds (watch polls every 0.1 s) and at close, a frame ran ~30 ms every ~1/8 s:
  launcher._scan held Python ~14 ms each time (psutil ppid_map 7 ms + process_iter 7 ms). Now _snapshot() reads the
  Toolhelp snapshot through ctypes (lets go of Python while Windows works) and each program's exe / start time is
  asked once and remembered (_DETAILS; a pid whose parent changed was reused: asked again; warm_up fills it gently at
  start). A 60 fps loop beside nonstop scanning: old 53/151 frames > 25 ms (worst 35), new 0 (worst 19). Full launch +
  close bench (30-game library): 25 slow frames -> 0. Same answers as psutil (330/330 programs).

## Close while a game runs (2026-10-17)
- The "Game Still Running" pop-up passed its own title as the confirm button's label: now Cancel | Continue
  (close.continue "Continue" / 続ける; Cancel far left, closing the pop-up = Cancel).
- Diagnostics: IKEMEN_DEBUG_FRAMES=1 writes every frame > 30 ms to %APPDATA%\IkemenReaderrames.log (what the bar
  showed + faulthandler stacks of every thread when held up > 35 ms). For measuring the owner's real launch / close.

## Session changes as ONE step (2026-10-17; superseded by "The bottom bar's ONE cross-fade" below)
- Still true: a "Starting" step under SYNC_SHOW_AFTER_S is skipped (launch = Read/Synced -> Stop/Now Reading once);
  a press during that moment does nothing. The status drop-down hides in place while a game runs
  (MainWindow._show_status: an opacity effect at 0, attached only then - text under one renders softer).

## Real-PC hitch hunt (2026-10-17, frames.log on the owner's PC)
- Launch: already_running's scan asked psutil for every program started since warm-up (holds Python) ->
  launcher._details_win: OpenProcess + QueryFullProcessImageName + GetProcessTimes via ctypes (lets go of Python;
  protected system programs -> (None, 0) at once). Identical answers to psutil (165/165).
- Close: the after-session re-read cleared the cover-file memory -> the next paint re-asked Google Drive about every
  cover (25 ms): refresh_soon(keep_files=True) there.
- Focus changes redrew the WHOLE window (57 widgets had Active != Inactive palettes, Windows fills unset roles):
  apply_palette copies every Active brush to Inactive -> 0. (Selected text keeps its focused colour unfocused.)
- The breathing lights made the grid redraw every cover 60x a second (Qt merges the light squares into one paint
  whose box is the whole grid; ~6 ms here, ~9 ms on the owner's PC). Now lights-only frames (MainWindow._tick sets
  grid.light_frame) copy the covers from LibraryGrid._still (the grid rendered with delegate._skip_light) and draw
  only the lights: pixel-identical, 2.6 vs 6.1 ms. Any other paint drops the picture; it's remade when next needed.
  The picture is made / patched in _tick (LibraryGrid.prepare_still) BEFORE the lights-only frame is asked for, never
  inside paintEvent: render() there lost the frame (lights froze; under the easter egg's dark cover each lost frame
  darkened their squares until they were black - fixed 2026-10-17). Its size check uses _still_size (Qt-style
  rounding; Python's round(802.5) = 802 remade it every frame at 125 %).
  (Tried and dropped: painting each light square separately - identical but slower, 8.2 ms.)
- Deselecting: the light's words cleared at once with the rest of the bar (SyncStatus.set_status).
- Next log: the grid still redrew FULLY at launch / close (20-33 ms each; and each one dropped the still picture, so the
  next frame rebuilt it). Sources: _sync_checked / _sync_wait_over / _play_finished asked viewport().update() though
  only light colours changed -> MainWindow._lights_changed (nothing while pulsing: lights redraw every frame); and the
  re-read after a session rebuilt the grid -> _rebuild keeps the grid when nothing visible changed (_entry_look:
  ids, titles, covers, crops, statuses, folder mosaics), only for that re-read (_quiet_rebuild). Bench with the
  owner's look: 0 full redraws at launch and close.
- Still jitter ("vibration"): (1) any normal grid paint dropped the whole still picture, so the next lights frame rebuilt
  it in full - 20-40 ms while a game starts / closes (CPU shared with the game). Now only the changed part is marked
  (_still_dirty) and patched (_patch_still: viewport.render of just those rects, lights left out); a change over most
  of the grid still remakes it. Pixel-identical. (2) The Read button's width and the bar's margin landed in different
  frames (edges wobbled 1 px): now width via sizeHint (policy Fixed, fixed slot) + margin in the same layout pass.

## Quicker changes (2026-10-17, owner: "slow... like 15 fps")
- frames.log showed frames mostly on time (late ones = the game loading the CPU as it starts / closes); the 0.45 s
  out-swap-in read as slow and steppy. LIGHT_FADE_S = 0.22 (was 0.45; every cover light's colour cross-fade).
  The out-swap-in itself was then replaced by the bar's one cross-fade (below); its code is gone.

## The bottom bar's ONE cross-fade (2026-10-17, owner chose cross-fade over instant)
- The out-swap-in "blink" read as a flash; separate timers per piece read as choppy. Now every change of what the bar
  shows goes through MainWindow._update_details: a picture of the bar just before (details.grab, ~1 ms) lies on top in
  BarFader and fades away over BAR_XFADE_S 0.2 on the window's own animation clock (_tick), the new look already
  underneath - old and new blend as one image. Underneath everything changes at once: the Read button's label + size,
  SyncStatus words / dot, StatsLine (set_shown / switching), the status drop-down (hidden in place). The pieces'
  own older fades were removed from the code (2026-10-17 sweep), so nothing animates underneath the cross-fade. Not while the
  window is being resized or a name is being renamed. (Count-up after a session and the cover lights' own colour
  fade stay as they are.)
- The Read button keeps a FIXED space for its longest label (slot_labels Read / Stop / Open, re-measured on language /
  font changes) and the visible button FILLS it (owner, 2026-10-17: Read vs Stop differing by a few px was noise):
  one size for every label, bigger only if a label needs more room. Visible left edge 25 px from the window.

## Bar fades + pop-ups to the front (2026-10-17, owner; replaces "The bottom bar's ONE cross-fade" above)
- ONLY the Read button cross-fades (BAR_XFADE_S 0.2). Every other bar piece (MainWindow._bar_pieces: name, sync
  light + words, stats, status drop-down, Open Save Folder, Edit, bookmark, trash) whose CONTENT changed (a signature
  per piece, not pixels: breathing / wiggles never trigger) fades out (BAR_OUT_S 0.15) into the bare bar, then in
  (BAR_IN_S 0.2). BarFader keeps one _PieceFade per piece with its own clock; a piece changed again mid-fade keeps
  its clock while fading out / < half in (restarting everything on each of the several updates as a session ends
  was the flicker). Status drop-down: the box never fades - only its words (text rect; "bare" = the bar grabbed with
  ThemedCombo.blank on = the empty box itself; a colour sampled from one pixel picked up the custom theme's border:
  an orange square). It keeps showing the status while reading (no fade around sessions; owner). Switching games:
  its words change PLAINLY, no fade (owner, later). ONE pace for the whole bar, BAR_OUT_S / BAR_IN_S (0.15 / 0.2): a
  quicker one for the name (0.09 / 0.12, tried) felt "fast and flashy" - owner. Buttons that only grey / ungrey (trash at launch)
  cross-fade instead of out-then-in (that read as a flicker); when other pieces fade out + in in the same update (a
  game closing) that blend waits BAR_OUT_S and runs BAR_IN_S (_PieceFade.delay) so trash, light, stats and the
  status line come back together (replay: all at the same frame). The Read button with other pieces changing (a
  game starting / closing): its WORD fades out and in with them, the button box stays (PulseButton.blank; "bare" =
  _bar_without_button_label) - owner tried and chose this over a cross-fade (two words overlapping mid-way; a
  leading cross-fade, BUTTON_LEAD, came before it) and over a roll (the time's roll comes later: two rolls at
  different moments). Button alone: cross-fade, at once. Cross-fades use ease_cross (smootherstep: quicker through the half-and-half middle). After the
  game closes, while the light still says Now Reading (quick sync not shown), the button stays Stop
  (_session_look) so both change in ONE update (it used to flip ~0.1 s early and couldn't fade with the light).
- _patch_still extends each patched piece GRID_TOP_SHIFT upward: QListView picks covers to draw by ITS item rects
  (GRID_TOP_SHIFT higher than ours), so a thin strip at a cover's foot rendered as bare backdrop - dark rectangles
  under every light while a FOLDER was hovered (its region split the light squares into strips). Same trap for
  any small render/update region near covers' bottoms.
- Bar flicker after sessions (found 2026-10-17): a FULL reload (_rebuild clearing + refilling the grid, e.g. the live
  poll seeing the upload) passed the selection through other games and none, each updating the bar -> fades for the
  same game. currentItemChanged / itemSelectionChanged are ignored while _refilling; _after_rebuild updates once.
- Nothing selected <-> a game / folder (owner): the WHOLE bar blends as one - every piece cross-fades from the same
  moment over BAR_WAKE_S 0.22 (the pieces' own timings made it arrive in steps). Switching games: per-piece as above.
- Picking a status from the drop-down fades its words (MainWindow._fade_status_words: old look drawn with the old
  index put back for a moment), the bar's pace. StatsLine's on-screen value fade uses the bar's pace too.
- Greyed trash and the bookmark button when off share one dimness: ICON_DIM 0.4 (trash was 0.3).
- Status line at a session's end: show_with_bar() holds an empty line's fade-in until BAR_OUT_S, swap timings = the
  bar's (IN_S = BAR_IN_S, SWAP_S = BAR_OUT_S), so it comes back with the light + stats. "Checking saves..." / "Game
  closed. Syncing saves..." only show if still going after SYNC_SHOW_AFTER_S (_play_status), like the light.
- ENTER in every pop-up (message()) = the safe "don't" button (_BACK_KEYS: Cancel / Later / Keep Open / no...) when
  there is one, else the first listed - set outright (setAutoDefault False + focus). Before, Qt gave Enter to the
  focused leftmost button: the same in effect, by accident; tests checked the dialog before it was shown and
  wrongly "saw" the main action as default (found 2026-10-17; tests now show the dialog).
- "Game Already Running" (owner, 2026-10-17): Cancel | Force Close | Wait for It to Close. The pop-up checks every
  0.4 s (message(done_when=...)) and closes itself once the game has been closed outside; the game then starts
  through Ikemen Reader (Read was pressed for that; owner asked for my view - "back to neutral" would be a one-line
  change in _launch_problem). Force Close: launcher.force_close_running(game folder), then _start_when_closed.
  Verified with the stand-in game (both paths: pop-up gone, outside copy ended, session playing).
- IGNORES WINDOWS ZOOM (owner, 2026-10-17: "I just want it to ignore zoom"): main() sets QT_ENABLE_HIGHDPI_SCALING=0
  + QT_FONT_DPI=96 before the QApplication -> exactly the 100 % look at any zoom, and zoom changes while open do
  nothing. QT_FONT_DPI is honoured on Windows (checked: 10 pt = 27 px with 144, 17 px with 96). Set through
  outside.own_setting so games / Luna (Qt too) never inherit them (outside.environment drops _OURS, from source
  too). Before this, at 150 % on 1920x1080 only 1.4 rows fit and at 175 % the window was wider than the screen
  (likely the laptop's "grid too big"). Not yet seen at a real non-100 % zoom: needs the owner's laptop / a zoom
  switch.
- Close Luna for you (owner, 2026-10-17; "only on 95-100 % certainty"): launcher.play checks "game already running"
  BEFORE the Luna checks (with the game open through Luna, "Luna is already open" was the wrong answer). Luna open:
  the message gets Close Luna only if luna.idle(): nothing Luna started outside its folder is running (parent ids,
  launcher._scan - psutil's first look took 3 s), no windowed program has ANY file from Luna's folder loaded (its
  hook LunaHook32/64.dll; renamed hooks still caught), and every windowed program could be looked into (one that
  can't, e.g. run as admin -> not sure -> no button). ~270 ms. Close = luna.close (asked like its X, waits <= 6 s,
  in the background), then Read again; if it stays open: status line says so. Verified with stand-ins (fake Luna
  folder + a windowed program with a DLL from it loaded); tests: test_launcher.CloseLunaForYou.
- TEXT STYLE (owner, 2026-10-17; follow it for every new text, EN + JA): the program speaking to the user IN THE
  MOMENT - what's true now, what to do, what happens when you do it ("When you close it, Luna closes too, and the game
  starts here." - a comma where a speaker would breathe). No narrating the program's plans ("Ikemen Reader will...",
  "then..."), no needless asides; warnings stay explicit; things that truly happen later stay future. Not radical:
  20 tips / messages reworded in the first pass (stylepass), owner-chosen wording untouched. Japanese in its own
  natural register (〜します / 〜してください), not a word-for-word mirror.
- Game already running THROUGH LUNA (owner, 2026-10-17): if Luna's only job is this game (luna.busy_only_with(lp,
  game folder): idle() but allowing this game's programs), the Game Already Running pop-up says so -
  play.already_running_luna "When you close it, Luna closes too, and the game starts here." - and after the game
  closes (or Force Close), Luna is checked again (idle), closed, and the game starts through it: one pop-up, not two.
  Verified with stand-ins (fake Luna folder + fake game loading a DLL from it: fakegame\IkemenFakeHookedNovel.exe).
- DISCORD PRESENCE (owner, 2026-10-17; presence.py): Settings "Show Activity on Discord" right under Pulsing Sync
  Lights (LocalSettings.discord, END field, per device, off at first). MainWindow._presence_look every 2 s: Reading...
  + title (wins) / Away (5 min without using Ikemen Reader; foreground_pid + seconds_since_input; Anki the egg opened
  counts as using it) / Tweaking... (PRESENCE_TWEAKING windows open) / Browsing.... Timer restarts when reading starts
  / ends. Picture by the MAIN AREA colour in use (owner, 2026-10-26; before: the logo fill, which a light custom
  theme with a cream logo got wrong): light bg (Light theme, light custom) -> "logo_light", else "logo". Hover: N Games in Library. Two Discord applications because Discord shows the
  APPLICATION'S NAME: CLIENT_IDS en "Ikemen Reader" 1561206702357872735, ja "イケメンリーダー" 1561208897988071475
  (owner made both, same pictures); use_application() reconnects on a language change. Thread + retry every 10 s (owner: Discord started later is picked up quickly), clears
  on close. Tests use a stand-in (rpc_class / a mocked presence) - never the owner's real Discord.
- PULSE SWITCH LIVE (owner, 2026-10-17): ticking Pulsing Sync Lights applies at once (SettingsDialog -> set_pulse;
  Cancel puts the original back). Switched off, each light finishes its breath and rests at the low point = the
  still look (PULSE_OFF_AT + pulse_settled_at; _lights_moving keeps the clock running until then). Switched back ON
  from rest (Cancel / ticked): the breathing starts again at the low point (PULSE_EPOCH reset by pulse_switched;
  the shared clock had kept running, so the lights jumped in mid-breath); on again while still settling: they carry
  on. Same when Ikemen Sync switches it (apply_settings). Test: PulseSwitch.
- Discord "Coding..." / コーディング中… (owner, 2026-10-17, "cute"): when run from the project folder (not
  updater.FROZEN) it replaces Browsing / Tweaking - that's the owner working on it. Reading and Away still win.
- Stats line that MOVES (the sync words before it changed length: game -> folder, "Saves Are in Sync" -> "2 Games"):
  BarFader fades it out and in as a whole (StatsLine.end_switch) - its own icon-steady switch drew under the sync
  words' fade, which cut the calendar icon in half. In place: the icon-steady switch as before. In that switch a
  group (icon + its words) moves as ONE unit, and only when it can't cross numbers: moving right during the fade-out,
  moving left during the fade-in (_paint_switch.at) - the calendar slid over the time ("12h 05m" -> "5m").
  BarFader covers the overlap of pieces fading in step only once (the doubled cover ate a letter of the sync words
  for a moment, folder -> game).
- QUICKER CUSTOM THEME PREVIEW (2026-10-18, plan item 4): a live colour step cost ~140 ms, almost all of it
  QApplication.setStyleSheet re-styling every widget (70 ms even for an EMPTY sheet). While Custom Theme is open the
  sheet sits on the OUTERMOST window instead (sheet_on(root) in _choose_theme; Settings, Custom Theme, the colour
  picker and drop-downs are its children and inherit it): 131 -> 52 ms a step, pixel-identical; closed -> back on the
  app (sheet_on(None)). Simulated picker drag: freezes 160 -> 78 ms, window 4 -> 6 updates/s, picker steps 67 -> 89
  of 187. Tried and dropped: the sheet on each open window ON TOP of the app's (Qt merges both: slower, 155 ms);
  shorter waits than 80 ms (the window updates more, but the picker itself gets choppier). Test: QuickThemePreview.
- LIVE COLOUR DRAG (owner, 2026-10-18: "liquid smooth", 60 fps like the live background): QSS can't (any sheet change
  rebuilds every widget's styling: 70 ms even empty, 43 on one window; palette(role) in QSS doesn't follow palette
  changes - tested). LiveColour: every pixel is linear in any ONE colour role, so while the colour picker is open
  (ThemeDialog._pick) each window (main + Settings; not Custom Theme / the picker) is drawn once with the role
  #000000 and once #FFFFFF (two restyles + grabs, then the real look restyled back underneath: ~215 ms set-up as
  the picker opens). A step = black + Difference(white, black) Multiply-tinted with the colour, Plus-ed (~1 ms) on a
  _ColourLayer (opaque, click-through) over each window. Measured: ~140 redraws/s at 143 Hz (every frame), gaps
  <= 19 ms; vs the real restyle 99.95 % of pixels identical, rest <= 7/255 (text gamma / derived shades). Picker
  closed: preview(colors) underneath, then finish() removes the layers - no visible jump. The lights PAUSE meanwhile
  (hold_pulse / PULSE_HOLD: paint_light's clock stops, PULSE_EPOCH shifts by the pause) - else they breathed under
  the still picture and jumped at the end. Hex typing / Start From still use the 80 ms restyle path.
  Test: LiveColourDrag. SmoothHoverPopups' quick-sync check now retries when a busy full run stalled the loop past
  SYNC_SHOW_AFTER_S (it then wasn't quick: failed 2x in full runs).
- Discord: when it isn't running, the connection is retried every 10 s (presence.RETRY_S; owner).
- DROP-DOWN WORD FADES (owner, 2026-10-18): a pick in the top bar's sort / status filter fades the box's words with
  the covers - old words out on the leaving covers' ease, new ones in from MainWindow.arrive_wait (the first arriving
  cover's start, set where the arrivals are queued) on their curve, stretched by MainWindow.arrive_span (the stagger)
  so they settle with the LAST cover (owner, 2026-10-18: past three covers it stopped looking uniform) (ThemedCombo.fade_words; the sort fade
  starts at the click - choose_sort runs a moment later and keeps that clock - so the new words never show for a
  frame first). Settings' Language + This Device (ThemedCombo.fade_on_pick): the bottom status drop-down's pace and
  curves (BAR_OUT_S out, BAR_IN_S in, ease). Language was taken off once (looked weird: the blank frame below), then
  put back by the owner once that was fixed - timed "at_once": the old words go in the same instant as every other
  word in the window, the new ones fade in from there (BAR_IN_S). Test: DropDownWordFades.
- Language switch in Settings: nothing is drawn until it's all done (setUpdatesEnabled off on Settings + the main
  window) and Settings gets its new size in ONE step (_fit_height(sizeHint width); adjustSize first shrank it, then
  _fit_height grew it back: a blank / see-through frame where the covers showed - owner, 2026-10-18). Real-screen
  check: 1 blank frame -> 0.
- Language switch: the bottom bar changes at once, no piece fades (MainWindow._bar_lang; Edit faded out and back in
  on its own - owner, 2026-10-18).
- SETTINGS OPEN / CLOSE (owner, 2026-10-18: "lags hard on close", covers seen through it on open):
  * Open: Windows' own open animation (fade + slight zoom, ~250 ms) made Settings see-through (screen pixel went from
    the cover's red into the Settings colour). no_open_animation(w) = DwmSetWindowAttribute(DWMWA_TRANSITIONS_
    FORCEDISABLED) on SettingsDialog: it appears fully drawn in one frame. Without the fade Windows showed a new
    window's TITLE BAR white for a frame before it turned dark (owner: "flash white"; an ordinary pop-up did it in 7
    of 8 openings even with the fade). Now EVERY pop-up (PopupsToFront, on Show): no fade + cloaked (DWMWA_CLOAK) until
    its first paint has gone out (_reveal; 250 ms fallback). Watched from a separate process (sampler: GetPixel waits
    for each screen refresh, so one point = every frame): 0 of 8 for Settings and pop-ups.
  * "Flickers every 10th open": a GREY title bar for 1-3 frames on EVERY opening (#2B2B2B = unfocused). Not the
    pop-up's: Settings lies exactly over the main window, and opening a modal pop-up disables the main window, whose
    title bar went grey while the pop-up was still cloaked. KeepsTitleBar mixin (MainWindow, SettingsDialog):
    nativeEvent holds back WM_NCACTIVATE(off) while _CLOAKED is non-empty; _reveal (on the first paint) draws the
    pop-up's title bar focused (WM_NCACTIVATE on), DwmFlush, uncloaks, DwmFlush, then re-posts the held messages and
    bring_to_front. Pop-ups open with WA_ShowWithoutActivating until revealed. Watched (separate process, one pixel
    per refresh, 20 openings): 20/20 -> 0 at opening (1 grey frame seen once, at a close).
    REGRESSION 2026-10-18 (owner: "flicker is back"): a widget given setVisible(True) BEFORE it has a parent
    opens as its own top-level window for a moment and takes the focus - the main window's title bar blinked grey
    (Settings' pulse checkbox, the edit window's Other Device heading). Only ever hide() loose widgets; set
    visibility after addWidget. Found by tracing Settings' __init__ line by line against the screen. Left: a 1-frame
    grey blink at CLOSING in ~1-3 of 20: fixed (owner: "do it now"). KeepsTitleBar.done(): before the pop-up
    closes (while it's the active window) WM_NCACTIVATE(1) goes to the window behind - its real focus came 3-8 ms
    after the pop-up had gone, a grey frame; and the closing window ignores its own last "unfocused" message.
    (Sending it on Hide was too late - tried, removed.) KeepsTitleBar on MainWindow, SettingsDialog, GameDialog.
    Watched: 30 open + close cycles, 0 blinks.
  * Save with the same cloud folder + device: no slot check / claim (Library reads + WRITES devices.json on Drive),
    and apply_settings keeps library + engine and re-reads the library with refresh_soon(keep_files=True) - nothing
    on Drive from the window's thread. Busy-Drive bench (+0.5 s per cloud read): Save froze 3.5 s -> 9 ms.
  * Cancel restores the theme / background only if one was previewed (_previewed / _bg_previewed): 129 -> 4 ms.
  Test: QuickSettingsClose. (test_features.SmoothHoverPopups.test_syncing_shows_only_when_it_takes_a_while failed once
  in a full run on 2026-10-18, passed 3/3 alone: timing-sensitive.)
- After a session the time no longer rolls up (owner, 2026-10-17: "more trouble than it's worth"): the numbers show
  the new total, only the clock's hand sweeps (still after the bar has settled). StatsLine._roll / ROLL_GAP removed.
- LIGHT THEME LOGO (owner, 2026-10-17): theme_colors("light") swaps logo_fill / logo_outline (dark fill, light
  outline) - so the top-bar logo, stars, trash, bookmark button and window icon are inverted on the light theme
  (before, every built-in theme used the original colours). discord_assets/logo.png + logo_light.png are the same
  pair, 1024 px, from Icon.png (uploaded to the Discord application as art assets "logo" / "logo_light").
- REMOVE: THIS DEVICE OR BOTH (owner, 2026-10-17; plan item 1): set up on the other device too -> "Are You Sure?"
  Cancel | Remove From Both Devices | Remove From This Device (confirm_remove returns "here" / "both"); otherwise
  Cancel | Confirm. Only here = Library.remove_here: this device's paths move into Game.removed_on[device] (END
  field); hidden on this device (MainWindow._load_library filters removed_here) and so never synced here; the other
  device sees it set up only there (lavender). Set up here again (add.existing -> set_paths) un-hides it and brings
  its save folder back. Removed on every device that had it -> deleted (remove()). Undo for both kinds. Guide updated.
  Mixed versions: 1.0.4 drops unknown fields when it saves a game, so a laptop on 1.0.4 can bring a removed-here game
  back here as "Not Set Up on This Device Yet" until both run this version.
- Undo for Remove From Library (owner, 2026-10-17): Library.remove returns what went (game file text, cover bytes,
  the folder entry if it emptied); restore_removed puts them back (None if the game is already back). Status line
  'Removed "X".' + "Undo" (FadingStatusBar.show_action: a clickable word after the message, COLORS["text"] like the
  stats' date, underlined, goes with the message) for 10 s, from the trash / menu and the Edit window's button.
  Test: UndoRemove.
- A game that closes within INSTANT_CLOSE_S (5 s) of appearing: the status line says "The game closed right after
  starting." / 「ゲームは起動直後に終了しました。」 instead of "Read for 3s" (owner, 2026-10-17; playtime still recorded).
  Verified with the stand-in game (EN + JA, and a 7 s session still says Read for 7s).
- Status line texts (owner, 2026-10-17: the "already running" text ran off the window): everything written to the
  strip goes through i18n.line(key) = the short "<key>:line" version when there is one (≤ 60 chars, EN + JA; pop-ups
  keep the full text); title lists via i18n.games_list (1-2 names, more = "N games"). Test: PopupTextPass.
- Pop-up text pass 2 (2026-10-17, owner: "weird or nonsensical text"; EN + JA): launch
  problems with nothing to choose show OK, not a lone Cancel; "already running" titled Game Already Running (not
  Can't Start the Game); close-while-running button "Close Anyway" / それでも閉じる (answers "Close anyway?"); device
  taken: "Use Device N" + title; titles for Force Close / shared folder / restore / remove folder pop-ups; clearer
  stop.body / play.already_running / add.existing. Owner-chosen wording untouched. Test: PopupTextPass (incl. every
  key has EN + JA with the same {placeholders}).
- Test with a stand-in game, NEVER Notepad or another real program (a test's taskkill / cleanup can close the
  owner's own windows): scratchpad fakegame\IkemenFakeNovel.exe built with the Framework csc.exe (WinForms window). Stats on screen before and after: StatsLine fades its own values (_switch / _paint_switch: words +
  numbers out then in, icons stay, gliding if they move, the old words travelling with their icon); BarFader only
  fades the whole line when it appears / goes. The count-up waits BAR_OUT_S + BAR_IN_S + COUNT_UP_SETTLE_S.
- ALL animation clocks are VsyncClock (owner: equally smooth at every common refresh rate): one shared thread
  (_VsyncHub, DwmFlush) ticks every running clock once per screen refresh, in the same frame. Every animation is
  paced by real time (the two per-tick ones fixed: AnkiBox settle, drag edge-scroll now px per 1/60 s with carry).
  Cost: idle with breathing lights at 143 Hz ~24 % of one core vs ~14 % at 62.5 (measured, 40 covers).
- Stats + status drop-down follow the LIGHT (quiet()): hidden while it says Starting / Now Reading / Syncing, back with
  Synced (the button is Read again before the upload ends).
- Status line (FadingStatusBar), hover pop-ups and the time roll step on VsyncClock (once per screen refresh).
  Roll: numbers travel digit height + ROLL_GAP 5 px.
- Pop-ups to the front: PopupsToFront (app event filter): every QDialog that opens is put above all windows once
  (bring_to_front: SetWindowPos TOPMOST then NOTOPMOST, with wintypes.HWND argtypes - without them -1/-2 are cut to 32
  bits and ignored) and can be covered again afterwards. Verified over Notepad.
  QFileDialog is SKIPPED (2026-10-19, owner's screenshot): with Windows' native picker Qt's QFileDialog is an
  invisible stand-in, and cloaking / bring_to_front put it on screen as a small empty white "Choose t..." box.
- Windows' file picker no longer flashes white (owner, 2026-10-19): its Explorer view is white until painted (~150
  ms) and Windows' fade showed that. PickerAppearsDrawn (with ... around every pick_folder / pick_file / pick_files):
  thread hooks while the picker is open - WM_SHOWWINDOW of #32770 -> no fade + cloaked; WM_PAINTs of its windows
  watched; uncloaked once they've been quiet PICKER_QUIET_S 0.05 (cap 0.6 s). A fixed 40 ms wait still showed white.
  Filmed (claude-tools pickfilm.py / pickhook.py): folder + file pickers appear dark in one frame. Only our own
  pickers - other programs' windows (games, Luna, Anki) and the UAC prompt are out of reach.

## 1.1.4 launch pass (2026-10-19; owner: "close and launch 10 times, make sure beyond doubt")
- LESSON: 1.1.3 shipped without running the BUILT program on the owner's PC; the opening flash was back there. Test
  launch / window changes on the real build + the owner's setup (close their copy: claude-tools reopen.ps1).
- Opening flash (regressed, built program only, 4-6 of 7 openings): the WM_SHOWWINDOW pre-paint into the still-hidden
  window was often lost when it became visible. MainWindow.nativeEvent now paints at WM_SHOWWINDOW (picture kept,
  paint_into_window returns it) and AGAIN at WM_WINDOWPOSCHANGED with SWP_SHOWWINDOW (visible, not yet composed;
  _prepaint_left 2 -> 1 -> 0). GdiFlush alone did nothing (5/8 still flashed). IKEMEN_DEBUG_OPEN=1 -> open.log.
- Open Game / Save Folder: ExplorerAppearsDrawn (see open_folder): WinEvent hook on EVENT_OBJECT_CREATE (out of
  context, other processes) catches CabinetWClass while hidden: DWMWA_TRANSITIONS_FORCEDISABLED (works cross-process;
  DWMWA_CLOAK is access denied) + WS_EX_LAYERED alpha 0; a thread reads it with PrintWindow(PW_RENDERFULLCONTENT)
  every 25 ms and reveals once two readings match (dark mode: and not mostly white), cap 1.5 s; its own style and
  fade put back. Live watchers are kept in _EXPLORER_WATCHES until stopped: a watcher garbage-collected while hooked
  CRASHED the program on the next window created (found by the 10x check). An already-open folder window is just
  brought forward by Windows (no create, nothing to do).
- Window position: LocalSettings.window_pos (END field, [x, y] client top-left, per device, not shared) saved in
  closeEvent (_remember_position; normalGeometry when max/minimised); main() -> place_at_last_position() before
  show; only if that spot is on a screen (QApplication.screenAt), clamped into its usable area. Before: Windows put
  it on the monitor the mouse was on (owner has two: DISPLAY2 left of the primary, x -1920..0).
- Nothing active at launch: Qt gave the keyboard to the search box (first in tab order); showEvent's first-show
  block sets focus on the window itself. IKEMEN_DEBUG_FOCUS=1 -> launch.log (focus / selection 3 s after opening).
- Checks (claude-tools): launchcheck.py = 10 x close + launch of the built exe on the owner's setup with a black
  backdrop (backdrop.py), first visible frame must hold the picture (least squares: picture share > 0.03), opened
  exactly where closed (alternating screens, mouse left alone), nothing active: 10/10 all three. explcheck.py = 10 x
  open_folder (NOHOOK=1 control: 2/3 flash) -> 10/10 clean. openseq.py (single opening), flashscore.py / strip.py.
  Gotchas: the window may open on the other screen (old copies); a new copy waits for an old one still exiting.
- Closing Ikemen Reader while an Explorer window is still hidden: show_hidden_explorer_windows() (closeEvent) shows
  it (_EXPLORER_HIDING; _show is once-only under a lock) - the reveal thread dies with the program.
- Settings / Edit never open on a half-cut row (owner, 2026-10-19: "Install Updates Automatically" showed its top
  half): FitsScreen._no_half_rows, after fitting, sets the scroll area's bottom viewport margin so the visible part
  ends just above the row the edge would slice (rows <= HALF_ROW_MAX 60 px; leaf widgets only). Window height
  unchanged (still flush with the main window). My Device: everything fits, nothing to do.
- Tests: test_features.LaunchPass (window_pos validation, reopen spot + off-screen fallback, nothing active, whole
  rows) -> 258 tests.

## Solo mode ("My Device" / マイ端末, button "Dual Device" / デュアル端末 - owner renamed them 2026-10-18; plan item 3; building since 2026-10-18 - see memory next-features-plan.md)
- LocalSettings.solo (END field); machine_name + cloud_root stay as they were (Dual Mode fills them in again).
  LocalSettings.library_root = library.solo_dir() (%APPDATA%\IkemenReader\solo) when solo, else cloud_root.
  start_solo_library(): a fresh copy of the cloud library's games/ artwork/ folders.json order.json (not saves /
  devices / device_settings), made when switching Dual -> Solo (or if the folder is missing).
- NO SyncEngine while solo (MainWindow.engine None): the per-device sync records stay untouched, so back in Dual the
  usual three-way compare sees solo progress as this device's own changes. launcher.play(engine=None) just runs the
  game (no sync, no save-folder detection); playtime / title as usual.
- Settings: This Is gets "A Solo Device" (data "solo"): the device + cloud rows hide, Dual Mode (settings.dual)
  takes Ikemen Sync's place, its heading becomes Mode; Dual Mode brings the rows back with the remembered device
  (_dual_slot) and cloud folder. Save: no cloud checks when solo.
- Hidden while solo (MainWindow._apply_mode): top-bar Synced/Syncing/Error, every sync light (paint_light returns at
  once: LIGHTS_SHOWN), the bottom bar's light + words (stats LEAD 0), Sync Now + Restore an Earlier Save in the
  menu, the edit window's Other Device fields + Registry Saves (values kept) + save suggestions, Custom Theme's
  light colours, Ikemen Sync sharing, live refresh, conflict / save-folder pop-ups. Only games set up here show,
  as display copies with only this computer's playtime + dates. Hover: "12 Hours 5 Minutes" (i18n.playtime_words)
  and the full date. Removing = this computer only (confirm_remove(solo=True): Cancel | Confirm).
- Back to Dual (MainWindow._merge_from_solo, before the cloud library is opened): backup_solo_library, then
  library.solo_joins (games added on both sides meanwhile, not the same id: matched by exe file name / title, generic
  + engine names excluded) -> Ask for Each | Join All (each: Keep Separate | Join), then library.merge_solo: per game
  the side whose file changed last (mtimes vs solo-start.json, written by start_solo_library) gives the details;
  this computer's paths / playtime / last_played_by / removed_on always from solo, other devices' from the cloud;
  added-while-solo -> copied in (+ cover); removed here while solo -> remove_here in the cloud; deleted on the other
  device meanwhile -> kept only if changed here; folders.json / order.json: the side changed last wins, the rest at
  the end (joined ids renamed); empty folders dropped. Then _ask_solo_saves (singleShot after the engine exists):
  every game whose saves are a CONFLICT in one SaveChoicesDialog (per row This Computer / Cloud with dates, newer
  preselected; Later | Keep Newest for All | Keep These) -> SyncWorker with those answers (backups as usual); the
  rest syncs silently as always.
- Backups: backup_solo_library -> %APPDATA%\IkemenReader\solo backups\<time> (games, artwork, folders, order,
  solo-start), last 5 kept; on closing while solo and before the merge.
- Round trip checked (scratch roundtrip.py): both devices' time kept, newer details win, rename kept, removed-here gone,
  same id -> one game, different names -> join asked, save conflict offered + resolved, backup made.
- Switching on screen is animated (owner, 2026-10-18; "stats pop up in its place"): MainWindow._apply_mode ->
  _mode_step on a VsyncClock, the bar's pace. To My Device: the top bar's Synced, the bar's light + words, the time +
  date and every cover light (LIGHTS_ALPHA, applied in paint_light) fade out (BAR_OUT_S); then the bar takes its new
  shape and the time + date fade in where the light was (BAR_IN_S). Back to Dual: time + date out, then all of it
  in together. QGraphicsOpacityEffects only while fading. light_state keeps the real colours until faded out
  (_mode_shown).
  Fixed after the owner's check: on My Device the time + date were never shown again (quiet() hid them for a game
  with no save folder - "save at least once" - now never on My Device; the bar is re-filled when the switch
  ends), and the bar was 5 px shorter (an empty line collapsed: the third row of covers showed; the window also
  started 5 px shorter) - d_stats keeps its size when hidden (retainSizeWhenHidden) + min height of the light's
  line. Measured: bar 83 px and window 89..955 in both modes, whichever it starts in.
- Switch fade made smooth (owner, 2026-10-18: "switching back to dual seems to choke"): (1) the solo-saves question
  scanned every game's saves ON THE WINDOW'S THREAD (3.6 s frozen, mid-fade) - now _ask_solo_saves takes the games
  from the first background check's "conflict" states (_sync_checked) and reads only their dates in a task;
  (2) the background save check waits until the fade ends (_check_after_mode); (3) the fade redraws only the
  lights (_tick's lights-only frames), not the whole grid each frame; (4) CoverCache keys covers by FILE NAME +
  mtime (not the full path): My Device's copies have the same names / times, so no re-decoding (a 117 ms frame).
  Measured: to My Device 121 frames in the fade, longest 15 ms; back to Dual 79 frames, longest 17 ms.
- Settings stays centred on the main window through LATER height changes while it hasn't been moved by hand
  (FitsScreen._set_fit_height: _aligned_pos == pos()): Dual Device's rows coming back used to grow only the bottom
  edge (owner: "snap back to matching the window"), and late fit top-ups could leave it 1 px off. Measured with
  the VISIBLE edges (DWMWA_EXTENDED_FRAME_BOUNDS): +0 / +0 in Dual, also when switched late; moved by hand -> stays.
- "Still 1 px off" (owner): measured the owner's LIVE windows from outside (scratch measure_live.py: DWM visible
  bounds + client rects) - identical. The difference is the border's DRAWING on Windows 10: the unfocused main
  window's bottom border row is almost see-through (desktop shows through), Settings' (focused) is solid #181818 -
  so it looked 1 px taller; the top rows both show a line. Windows 10 can't recolour borders (DWMWA_BORDER_COLOR is
  Windows 11), so SettingsDialog._height_cap is 1 px less on Windows 10 (WINDOWS_10: build < 22000): its solid edge
  sits on the main window's last visible row. Windows 11: set_border() gives every window (main window on show,
  each pop-up in PopupsToFront, all of them again in restyle_all) DWMWA_BORDER_COLOR = the theme's band colour,
  the same focused or not -> same-size windows are flush by construction, no pixel offset. Documented API, but NOT
  SEEN on Windows 11 yet (the owner can't run Claude on the laptop): check it there when possible.
- My Device, this computer's date unknown (read here before dates were kept per device, 2026-10-17, and both
  computers have time on it - the shared date can't be told apart): the display copy's last_played = -1 ->
  "Unknown" / 不明 (day_text) on the bar and the cover, hover "????" (owner, 2026-10-18; first chose to show
  nothing, then this). Sorts after dated games. Fills in by itself the next time it's read here.
- First start (settings.json missing only): message "One Computer | Two Computers" (first.*); One opens the
  welcome Settings already on My Device (SettingsDialog(solo=True)) - no cloud folder needed.
- Guide: paragraphs starting with "§" are two-device only, "¤" My Device only; DUAL_SECTIONS (The Sync Lights,
  Ikemen Sync) left out on My Device; guide_html(solo=...) from GuideDialog (main window's settings.solo, or
  Settings' pending _solo). Settings hides Pulsing Sync Lights on My Device too.
- END-OF-SESSION CHECKS (owner: no scans until the end): tests for solo mode (switch both ways, merge cases,
  SaveChoicesDialog, first start, guide tags); scratch solosmoke.py's bar check failed 1 in 3 (d_stats.last read as
  0 right after selecting - timing of the probe or a real moment of no date?); full suite.

## 1.1.0 audit (2026-10-18; owner: "check every line, make it perfect")
- Saves: restore() protects the backup being restored from pruning (restoring the oldest of 10 deleted it);
  _mirror_map compares names case-insensitively (Save.dat vs save.dat was copied, then deleted as "not in source").
- Launch watch: _snapshot_nt = ONE NtQuerySystemInformation call per look (Toolhelp made ~320 calls, each waiting for
  Python back: >1 s per look with a busy thread, 43 ms hitches for it; now 17 ms / 2 ms), lock-guarded buffer;
  STARTUP_POLL 0.03 s in a launch's first 3 s (a helper living ~0.1 s broke the launcher->game chain: the sibling-
  folder test, the "unexplained" flake since 10-14). _details_win uses the same kernel32 argtypes as _ExactClock (a
  clash made every quick lookup fail after the first launch -> slow psutil). luna.running uses _scan.
- Library: _read_game_files caches each game file's text by (size, mtime_ns) from the folder listing (re-read if
  changed < 2 s ago: Windows' ~15 ms time stamps); change_signature uses scandir stats. Drop out of a folder 47 -> 14
  ms, list_games 31 -> 7 ms (local; more on Google Drive). set_artwork copies before deleting the old cover.
- New sync state "failed" (grey, "Couldn't Check the Saves", rechecked in a minute): a read error used to show yellow
  "Not Set Up on This Device Yet". Check results from an older engine (mode / settings changed mid-check) are dropped.
- My Device: no DetectDialog after a session (it crashed: engine None); restore guarded; solo backup also on the
  close-while-reading path; vn.py CLI follows library_root. "Read for X" no leading gap.
- Text: JA first start uses イケメンリーダー and breaks after the first question; もう一方の端末 everywhere; "Saves Changed in
  Both Places"; presence.games_one; 10 dead keys removed; JA colon in Sync Now's line. Guide: Discord in Accessibility,
  "game already open / Close Luna" bullet, grey light incl. couldn't check, JA backup sentence in the right paragraph.
- SaveChoicesDialog buttons never squeezed (JA dates were clipped). Every window: 22 px side margins (owner, was 20 or 22;
  the Edit window's button row follows: Remove under the fields, Save under Browse - measured).
- Checks: fuzz110 (2 x 600 random actions incl. My Device switching, drags, rename, undo, other-device changes): 0
  errors; searchfuzz 1500: 0; real-window frame bench at 143 Hz: launch 0 late frames, worst 22 ms anywhere.
- Single instance: claim_instance() takes a Windows named mutex (Local\IkemenReader-<user>) at the very start of main();
  later copies wait (hand_over_when_ready, <= 8 s) for the first window and bring it forward. Before, the check came
  before the first copy's QLocalServer existed: spam-clicking opened 3 windows on the laptop (5 quick launches -> 1 now).
- Opening (owner, 2026-10-18): Windows' open animation (fade + slight zoom) fades in whatever the window shows, and an
  undrawn window is WHITE. The first paint came ~150-250 ms after showing (covers decoded in it, the background picture
  prepared) - the whole animation was a white window fading in (filmed: 104 -> 235 grey, then a pop). First tried:
  cloaking until drawn = no animation at all (owner wanted it cohesive with the animated close). Now:
  prepare_first_screen() decodes the opening covers before show (first paint 165 -> 6 ms), and MainWindow.nativeEvent
  at WM_SHOWWINDOW draws the window's grab() straight into it (paint_into_window, SetDIBitsToDevice): the animation
  starts with the real window, background picture included (filmed with the owner's look). A dark class brush does
  nothing (Qt never erases). Settings / pop-ups still open at once (no_open_animation + cloak, unchanged).
  Tools: scratchpad openfilm.py (contact sheet of the first frames), openflash.py.
- Minimized: nothing animates (_update_anim checks isMinimized; changeEvent restarts it): 6-8 % of a core -> 0 %.
  Restore measured clean (0 white / black frames).
- Gotcha: the Bash tool collapses double backslashes in inline heredocs - write scripts to files or use Edit.

## Laptop pass (2026-10-18, Claude running ON the laptop: Windows 11, Ryzen 3 7320U, integrated Radeon, 60 Hz)
- Checked, no change needed: zoom ignored (Qt sees 96 DPI, window 1200x833, bar 81 px - same as the PC); Windows 11
  borders = band colour focused or not, Settings flush (+0 / +0, 310 px gaps both sides); title bar: 30 Settings /
  pop-up open + close cycles = exactly 60 colour changes, no blink (Windows 11 fades the title bar itself); opening
  filmed clean; minimise 0 % CPU, restore 0 white / black frames; idle ~20 % of one core (lights breathing, 60 Hz);
  fuzz110 1,200 actions 0 errors; tests pass on Python 3.15.
- Fixed: launch watch (psutil status() 13 ms + window titles 17 ms per look, every 30 ms: launch frames > 34 ms 2-5 ->
  0; titles now sampled every TITLE_EVERY 0.5 s, votes weighted by time). Big library (240 games, scratch makebig.py):
  scrolling drew the grid TWICE a frame (the scroll's full paint dropped the still picture, the lights frame remade
  it) -> LibraryGrid.painted_all skips that lights frame; without a background picture Qt blits a scroll and the
  still picture stayed put (stale squares round the lights) -> it scrolls too (QPixmap.scroll); covers beyond the
  memory budget decoded while drawing -> MainWindow._prefetch_ahead (on scroll: view + a screenful each way, nearest
  first) and CoverCache._trim_ready(evict_drawn) (only those push out covers drawn longest ago, never the last
  KEEP_DRAWN 48; the broad start-up prefetch never does - it evicted covers a sort brought straight back).
  Scroll frames > 50 ms 17-21 -> 0, folder open 300-420 ms -> < 33, sort worst 70-580 -> ~30-50 (rare system spikes).
- Not changed (told the owner): Custom Theme's colour picker takes ~0.6 s to open on the laptop (LiveColour's three
  restyles; 0.2 s on the PC), ~0.2 s to close; the drag itself keeps up with every step.
- Tools (claude-tools): bigbench, sortbench, launchpaints, scanload, stillscroll, titleblink (sampler: one BitBlt per
  refresh; GetPixel is ~25 ms on Windows 11), livebench, sizes, makebig, openwhite, showstacks, eggbench, spikehunt.
- Easter egg on the laptop: 60 fps (rocking frame ~8.5 ms); simulated weak PC (1-2 cores) 46-52 fps - the cost is
  Qt rotating each cover (~0.5 ms each); cheaper only with jagged edges, left as is.
- Rare sort spike (240 games, laptop only, ~1 in 10-20 sorts, 70-300 ms): caught during folder-mosaic drawing while a
  background cover decode runs; not the GIL (decode releases it), not GC -> CPU scheduling on a weak machine. Left.
- Back on the PC afterwards (same day): 249 tests pass; bench110 at 143 Hz launch worst 13-17 ms (was 22); 240-game
  library smooth (96 sorts: no spike, one 64 ms first sort); Windows 10 title bar: 30 cycles = 60 changes, no blink;
  Settings top +0 / bottom -1 (the Windows 10 rule) / centred. The one 64 ms first sort: a folder kept its place while
  a sort reordered its games, so its new mosaic covers were decoded mid-frame -> _apply_filter compares each folder's
  first four (_mosaic_ids) and passes changed ones to _slide_from(restyled=...): they fade out and in like a moved
  cover, covers loaded in the background first. First sorts 64 -> 17-20 ms, 0 decodes while drawing. Owner-sized
  library: folder open / close worst 14 ms at 143 Hz. Text 16 px + bar 81 px on BOTH machines (older "17 /
  83" notes were other conditions).

## Library views + drop-down shadow (2026-10-18, owner's design; in 1.1.1)
- The drop-down next to the sort, two devices only: This Device (DEFAULT: set up here, incl. games on both) / Other
  Device (set up ONLY on the other one) / Both Devices (the whole library), a divider, then All Games + the reading
  statuses. A view is a whole LIBRARY: folders stay folders (holding only that view's games; hidden if none), the sort,
  My Arrangement and the folder options apply as usual (MainWindow._rebuild filters self.games by _on_device first).
  The statuses filter within the view exactly as before (flat, games out of folders) and are picked like the folder
  options: remembered, never shown in the box - the box always shows the view (_mark_filter). No ticks.
  LocalSettings.device_filter (END field, "here" default, per device, not shared). Rearranging in a view keeps the
  hidden games' places (merge_order, _all_top_ids). Add to Folder lists every folder. An EMPTY view (no search / status /
  folder) says so instead of "No Results Found" (owner, 2026-10-19, option A: a new second computer opened on an empty
  This Device with the library hidden): grid.empty_here "No Games Set Up on This Device Yet" / grid.empty_other "No
  Games Only on the Other Device" (_no_results_target). Test: DeviceFilter.test_empty_view_says_so. My Device: no views (the
  group isn't listed, _device_filter -> both). First built WRONG (views pulled games out of folders, statuses shown
  in the box, default Both) - owner corrected it. Guide (EN + JA, two-device only). Tests: DeviceFilter.
- Drop-down lists: Windows' drop shadow redrew a frame late around the slide-open's growing mask (a dark line /
  band jumping down the edge, sticking out right - owner: "flashing a little"). Now ours: _ListShadow, drawn inside
  the list's own window (5 px right + below, Windows' shadow measured on white and matched to within 1/255), so it
  unrolls with the list in the same frame. The list window gets NoDropShadowWindowHint | FramelessWindowHint when it
  first opens (Qt resets its flags after __init__; without Frameless it was never really see-through: the margin
  showed black) and grows by the shadow after Qt has sized it (layout margins 0 before showPopup, 5 after). Every
  drop-down is a ThemedCombo, so all seven have it. Tools: ddfilm (one screen read per refresh, contact sheets),
  shadowprofile / shadowcompare, ddtransparent, ddothers.

## Lists, menus, clicks (2026-10-18 night, owner's checks; in 1.1.1)
- Drop-down lists (all seven ThemedCombos) FLOAT 3 px from the box (LIST_GAP) with all four corners rounded (6 px, as
  the box), padding 4 px top / bottom, rows padding 1 5 3 5 px (text starts exactly where the box's does - measured;
  #fontpick rows 5 5) - room to breathe below the letters. Our shadow follows the rounded corners (drop_shadow(),
  cached per size, put together from a small model's corners + stretched edges: pixel-identical to the per-pixel
  _shadow_pixels, ~0.05-1.5 ms for any size instead of 3-8 ms). A reopened list's see-through window still held its
  last picture (shown for a frame): cloaked until the slide's first picture is out. Direction = the SCREEN rule
  (owner, 2026-10-19, after an inside-the-window rule was tried): down while the screen has room for the whole list
  (gap + shadow included, past the program's edge too), up only when it doesn't; the arrow (_opens_up) matches.
- Right-click menus: rounded + our shadow (MenuLines: on Polish -> NoDropShadow | Frameless + translucent; QSS
  margin right / bottom MENU_SHADOW for the shadow, + setContentsMargins(0, 0, MENU_SHADOW, MENU_SHADOW): Qt frames a
  menu by its TOP border + padding on every side, so the shadow room ate the bottom padding - "New Folder" sat on the
  bottom edge; now 12 px above / 13 below the words like every row, measured: claude-tools menugaps.py); submenu
  arrow = the drop-down chevron turned (chevron_right). Qt's menu fade is off (UI_FadeMenu / UI_AnimateMenu: it
  restarted from see-through on every submenu switch). Submenus float SUBMENU_GAP 3 px from the menu, first item level
  with the item that opened them (MenuLines._place_submenu, on Show + Move: Qt moves it once more after showing).
  Reading Status submenu (#ticks): words start where every menu's do, the status in use gets the app's tick (ICONS
  "tick", text colour) at the RIGHT end (drawn by MenuLines; QAction data "current", no checkable actions).
  Submenu switch flash (Reading Status <-> Add to Folder): Qt destroys the old submenu's window and makes a new one,
  shown only once drawn - 1-2 frames with no submenu on every switch (filmed). SubmenuHandOver (native filter): at
  the old one's WM_WINDOWPOSCHANGING + SWP_HIDEWINDOW its grab() goes into _MenuStandIn (a click-through window
  already on screen while the menu is open), cleared a frame after the new submenu paints (HOLD_MS 120 at most).
  Filmed: 0 empty frames. (Stripping SWP_HIDEWINDOW / repaint at Show / SW_SHOWNA all failed: the window is
  destroyed, not hidden.) Tools: menufilm, menuhold, menupos, menugaps.
- Settings: a faint line (the owner's idea) between This Is's hint and Cloud Folder, so This Is's open list ends
  well above the cloud folder box (it cut across its top edge - owner: "not clean"). EVERY Settings line is a
  SettingsDialog._rule block whose room above / below comes from SETTINGS_RULES per line, language and My Device
  (re-placed on language / mode switches): exactly 20 px clear above and below each line, measured on the screen
  (scratch settingslines.py) - they were 20/19, 22/19, 15/15 before. The cloud line hides with the cloud rows.
- Grid hit-testing: LibraryGrid.indexAt only counts the COVER (its resting rect), not the cell around / below it -
  hover, clicks, right-clicks, double-clicks (MouseButtonDblClick on no cover is eaten: Qt turned it into a click).
  setSelection is shifted by GRID_TOP_SHIFT like indexAt (a click near a cover's foot selected the hidden row
  below it). paintEvent asks Qt about its region shifted up by GRID_TOP_SHIFT too, so a strip at a cover's foot
  gets that cover (only the background was drawn there: a dark box under a light).
- Launch: lights keep their first look until OPEN_SETTLE_S (0.35 s) after the window appears (opened_at, set at
  WM_SHOWWINDOW): the first check's answers came within ~25 ms, during Windows' opening animation and the uneven
  first frames - grey -> colour looked abrupt. Then the usual 0.22 s cross-fade on steady frames.
- Tools: clickgap, blackbox / blackclick (OLD=1 = without the click fix), ddupward, ddalign, fontalign, menushot,
  devlist, lightlaunch, ddcloak.

## Saves the game made by starting (2026-10-19, owner's report "newer saves that aren't newer")
- "Newer" on the lights / status words = changed since the last sync (fingerprints, no dates). Only the "which saves to
  keep" window (ConflictDialog) uses dates: newest file mtime per side -> "(Newer)". After "Find It While Reading" the
  game had rewritten its files just by starting, so that copy was "(Newer)" against real progress on the other device.
- Game.setup_saves {device: fingerprint} (END field): finish_first_play(started_at=PlayResult.started_at) records this
  device's saves when EVERY file in the folder was created in that session (sync_engine.all_made_since, creation time;
  not with a registry key: no creation time). ConflictInfo carries local_fp / cloud_fp; a side still equal to a
  recorded fingerprint shows "Made When the Game Was First Opened on This Device / the Other Device" (conflict.setup_*),
  never "(Newer)"; Enter = the other side. Nothing chosen automatically (owner's no-guess rule). Once the files change
  the label goes. Guide (EN + JA). Tests: SetupSavesLabelled.
- Known small bug, not fixed: a registry game's local date = when the export stage was rewritten (e.g. right after a
  pull), not when it was played. None of the owner's games use registry saves.
- Library views + folders (owner's note 3): checked with a copy of the real library, every view keeps folders whole -
  owner: "If it works fine, then all is well."
- Windows 11 cold start (owner's note 2): only during the opening animation, only the first opening after a restart,
  the top bar looked much LARGER for a moment. Not reproducible on the PC at 125 % (filmed: top bar normal from the
  first frame; open.log: window 1200x833 at 120 dpi = picture 1200x833). Safety check added to paint_into_window:
  the pre-painted picture is drawn only if it is exactly the window's client size (GetClientRect) at that moment;
  open.log now records window size, GetDpiForWindow and picture size. UNCONFIRMED as the fix - check on the laptop
  after a restart (IKEMEN_DEBUG_OPEN=1, read open.log). Not started at login (owner: Launch on Startup is off) - it's
  opened by hand, the first run after a restart (cold disk / font caches: the slow first opening).
  Noticed while filming: the first ~0.1 s of the opening shows the top bar without the logo / "Search..." text.
  LAPTOP (same evening): owner's detail = "a dark band with nothing loaded on it". Ruled out on the laptop: the
  pre-painted picture (saved in debug mode: complete), sizes (match), inner native windows (none), cold file cache /
  no prefetch / busy CPU (claude-tools coldsim.py: fresh unbuffered copy in a new folder + half the cores busy; the
  INSTALLED 1.1.4 opened clean too). Owner + I: most likely Windows' OWN title bar on its first use after a login
  (text / icon / buttons not loaded yet) stacked on our dark top bar. Workaround (owner picked it over cloaking the
  window, which loses the opening animation): warm_title_bar() in main() before MainWindow - a 200x100 QWidget with a
  normal title bar, CLOAKED before show (never on screen / taskbar: watched every window per refresh), frame redrawn
  (RDW_FRAME + UPDATENOW), DwmFlush, hidden; ~0.12 s. Opening filmed clean after it. UNCONFIRMED until the owner's
  next restart on the laptop. Debug mode (IKEMEN_DEBUG_OPEN=1) also saves the pre-painted picture
  (%APPDATA%\IkemenReader\open_picture_*.png) - AFTER drawing it: saving first made the opening WHITE (the second
  paint happens with the window already visible; ~0.1 s of delay there = white frames). Never add work before that
  second paint.
- My Device: the bar's folder button is Open Game Folder (the .exe's folder; MainWindow._folder_key / _bar_folder),
  with two devices Open Save Folder (owner, 2026-10-19). Right-click menu keeps both. Guide (¤ paragraph). Test:
  BarFolderButton.
- Settings: the This Is list (3 rows since My Device) cut into the "Cloud Folder" heading (list bottom 435, heading
  426). SETTINGS_RULES "cloud" +11 px above and below (31 / 31 clear instead of 20 / 20): heading at 448, list + its
  shadow clear of it.
- Zoom note: the owner's PC screens are at 100 % (a zoom test of mine on 2026-10-19 briefly left them at 125 %).
  SPI_GETLOGICALDPIOVERRIDE is RELATIVE to Windows' recommended size - measure with GetDpiForMonitor. Never change the
  zoom from the session again: it killed it. Test tools should stay zoom-aware anyway (launchcheck / explcheck /
  backdrop are).

## Laptop smoothness check (2026-10-19 evening, owner: "check scroll and animation smoothness on laptop")
- claude-tools (paths updated to the project's new home Desktop\Utility\Ikemen): bench110.py (owner's look, 22-game
  copy, stand-in game; now also counts >25 / >34 ms frames - its old "late" rule was max(20, 2.5 x median) = ~45 ms),
  bigbench.py <appdata> (BIG_PROFILE=paints / stats / scroll, BIG_NOCACHE=1), makebig.py; scratch ad_small / ad_big
  = the owner's laptop settings pointed at the copies. Run with py -u (os._exit at the end skips flushing).
  GOTCHA: a probe that saved pulse=False into a test copy's settings made the clock idle between actions -> fake
  0.2-0.6 s "freezes" and "no frames" (the gap between ticks). Reset the copy before comparing.
- Everyday use (22 games): idle / hover / search / sort / launch / close all smooth at 60 Hz (a couple of single
  skipped refreshes).
- 240 games: a scroll repaint took ~11 ms of 16.7 (every cover resampled + cut to its rounded edge each frame);
  ~1 frame in 15 skipped. No file access on the main thread while scrolling (checked: 0 os.stat calls).
  FIX: CardDelegate._clipped(key=...) keeps the finished rounded tile of a STILL cover / folder mosaic (_flat, LRU
  FLAT_TILES 64, ~15 MB) and repaints copy it (cover_rect is whole pixels). Key = what it depends on: game -> the
  cover / placeholder pixmap's cacheKey; folder -> its first four covers' cacheKeys + statuses, bookmarks on/off,
  button + placeholder colours (none while the bookmarks fade); + size + dpr. Hovered tiles draw live as before.
  Repaint 11 -> 7 ms; hitches scroll 20+23 -> 2+2, folder open/close 11 -> 5, three sorts 41 -> 3.
  Pixel check (scratch samepix.py): identical within 1/255 except folder MINI-bookmarks, which can sit 1 px apart:
  paint_bookmark rounds positions (banker's rounding of x.5) and the old still path used screen coordinates while
  the hover layer always used tile coordinates - the cache matches the hover path (no 1 px nudge on hover now).
- MOUSE-WHEEL GLIDE (owner, 2026-10-19, after asking whether Steam's library glides - it does: Chromium; browsers and
  Windows' newer apps too, File Explorer jumps). Built on the LAPTOP first (owner: weaker machine first).
  LibraryGrid.wheelEvent: a whole notch (angleDelta multiple of 120, no modifier) moves _glide_to by
  wheelScrollLines x singleStep (72 px, the old jump), clamped to the range; _glide_step on a VsyncClock closes
  1 - exp(-dt / WHEEL_GLIDE_TAU 0.05) of the way each refresh (~0.15 s to arrive, more notches = one continuous glide),
  ends within 0.5 px. Anything else changing the scroll bar's value (_scrolled_elsewhere: scroll bar, keyboard
  scrollTo, rebuilds, drag edge-scroll) ends it on the spot. Touchpads (since 2026-10-20 fine-delta
  wheels glide too), sideways, with a key held: Qt's own scrolling as before. Measured on the laptop, 240 games, bursts of 3
  notches down and up (bigbench BIG_PROFILE=wheel): ~1,070 glide frames, 2 over 25 ms (worst 29), never backwards,
  ends exactly at top / bottom. Test: WheelGlide.
  CURVE v2 (owner, 2026-10-19: "not as smooth as Steam's"): the exponential chase kicked hardest on the first frame,
  shoved again on every notch and had a long whole-pixel stair-step tail. Now Chromium-like: each notch -> _aim()
  starts a cubic Hermite curve from the CURRENT position and speed to the target at rest (WHEEL_GLIDE_S 0.2; shortened
  to 3 x dist / speed when already heading there, so it never overshoots) - eases in, stacked notches build one push,
  ends firmly. Notch = wheelScrollLines x WHEEL_LINE_PX (100/3: Chromium's 100 px at Windows' 3 lines; was 72).
  glide_to_show uses the same curve (0.2-0.45 s by distance). A flick the OTHER way starts from zero speed (owner:
  "rubbery" - it carried on the old way ~30 ms first).
- WHEEL GLIDE = SLIDING STRIPS (owner, 2026-10-19: "smooth as butter like Steam"; "the stutter is horrific", worst
  with the pointer over a cover). LibraryGrid._layer: the covers (no background, no lights) drawn into strips
  LAYER_TILE 256 px tall in CONTENT coordinates; while layer_active() (a glide runs, or _layer_hold, and nothing else
  moves the covers: no drag / slides / search fade / rumble / marker / bookmark fade / no-results / live background)
  _paint_layer = background + strips at the scroll offset + covers settling from a hover (live) + every light (live).
  Strips: kept between flicks (_keep_layer for the hand-back repaint); dropped by any normal paint that isn't a lights
  / hover frame, model / selection changes, resize. Made in quiet moments (_prebuild: LAYER_AHEAD 2 screens each way,
  one per LAYER_STEP_MS, LAYER_QUIET_MS after the last drop, only strips whose covers are in memory); one ahead per
  frame while gliding. A hover beginning / settling patches only that cover's spot (_sync_skip / _patch_layer: a whole
  rebuild in one frame was the pointer-over-a-cover hitch). Strips NEVER read covers (CoverCache.no_decode, art()
  too): a cover still loading = plain placeholder (no title), loaded in the background (want_cover), patched in on
  arrival (covers_arrived, a few per frame while gliding: LAYER_PATCH_BUDGET_S); a glide ending with covers still
  loading on screen keeps the strips until they arrive (_layer_hold, max LAYER_HOLD_MAX_S) - normal drawing would
  read them all at once. Hover: no cover lifts while wheel-scrolling; HOVER_AFTER_SCROLL_MS 250 after it stops (or
  a mouse move). Lights: stamped per look per frame (_LIGHT_SPRITES; breathing value rounded to 1/256 so a frame's
  lights share it; only at 100 % opacity / translation-only). _tick skips its per-cover loop while gliding.
  Measured (claude-tools scrollstress.py, real window at 143 Hz, owner's look, 600 games with 600 separate cover files,
  pointer over the covers; library / search / 162-game folder x down / up / mixed / slow / free-spin; Dual + My
  Device): ~1 % of frames one refresh late (0 % on My Device: no lights), essentially none two late, worst 18 ms
  (was 90-230 ms: covers decoded mid-frame), strip frame ~1.4 ms (My Device ~1.0); pixel checks mid-glide vs normal
  drawing identical. Owner's 22-game library by real wheel: 1 of 1,098 frames late.
  GOTCHA: filming the screen (recfull / wheelrec: a screen copy per refresh) knocks the app off its rhythm - 28.7 %
  late frames with the recorder vs 0.1 % without, same input. Judge smoothness live or by the in-app log
  (IKEMEN_DEBUG_WHEEL=1 -> %APPDATA%\IkemenReader\wheel.log: wheel events, glide steps, paints + why not strips).
  Tests: GlideStrips.
  Hardening after the stress tests (same day): a glide's end checks EVERY cover on screen (+ the row Qt draws above
  it) - still loading or pushed out of the 120-cover memory since its strip was made -> asked for in the background,
  strips stay until they're back (_missing_in_view; LAYER_HOLD_MAX_S 10 s safety net); the live-drawn hovered cover
  never reads either. Cover loading tasks run at LOW thread priority (TaskOwner._run(low=True)): on 1 core, nonstop
  flinging through 600 unseen covers went 15-17 % -> 2-3 % late. Checked: starting a flick with a cover fully lifted
  (280 first frames, 1 late), flicks into / against / away from both ends (slows 7,6,4,4,2,1 px into the end, never
  past it or back), stale-picture fuzz (fuzz110 FUZZ_STALE=1: 53 mid-glide frames after random changes, all identical),
  fuzz 1,582 actions 0 errors. 2 cores: long nonstop runs 3-8 % one refresh late at 143 Hz (worst ~35 ms), all else
  ~1 %. Known leftover: ~3 covers read on the window's thread just AFTER a long nonstop run on 2 cores (not while
  scrolling). Not measured on the laptop (60 Hz, 4 cores) - expected fine (16.7 ms a frame; strips ~2-3 ms there).

## 1.1.5 pass on the PC (2026-10-19 night; owner: "all tests on the new build... hone performance... build, push,
## pack it up")
- Hand-over back from the laptop landed identical (8 files; G:\My Drive\Claude hand-over 2026-10-19 laptop to PC).
- Code scan: pyflakes clean on every file; dead-code scan (names defined once, Qt overrides skipped) found only diag()
  (unused since the stall log stopped timing sort picks) -> removed, stall-log docstring fixed. No unused i18n keys.
- ConflictDialog's setup label: _conflict_choice(fresh=True) re-reads the game file ONLY right after a save folder was
  found (finish_first_play just wrote setup_saves); otherwise the in-memory game - a cloud read on the window's thread
  can stall while Google Drive is busy.
- Hover follows the scroll: MainWindow.scrolled() makes the cover under the pointer the hovered one on every scroll step
  (it only followed mouse moves: with the wheel's glide the lifted cover slid away under a still pointer).
- HOVER FRAMES (PC, 143 Hz): a hover frame redrew every cover (Qt redraws all items in the box around everything that
  changed; the breathing lights span the grid) - 4.5 ms. Now _tick builds a "live" region (the moving tiles, plus any
  light square touching them, repeated until nothing new joins) and LibraryGrid.paintEvent copies the still picture
  for the rest, draws the other lights, then _paint_part(QPaintEvent(live part)) - the very same routine a normal
  repaint uses (an own copy of it missed covers Qt picks by its GRID_TOP_SHIFT-higher rects). prepare_still(skip=live)
  leaves the live part dirty (patched once the hover settles). Paint 4.5 -> 1.3 ms; hover tick median 8.1 -> 7.1 ms.
  Pixel check vs a full redraw (scratch hovercheck.py, frozen clock): identical or <= 5 edge pixels <= 32/255.
  Test: HoverFrames.
- Text caches: fit_title() remembers (title, font.key(), width, lines) -> (font, lines) (_FITTED), advance() remembers
  text widths (_ADVANCES; runs_width / draw_runs); both cleared past a few thousand entries. Scroll repaint (240 games,
  pointer over the grid) 3.9 -> 3.4 ms median, slowest tenth 6 -> 5 ms.
- Measured at 143 Hz (claude-tools bench110 now also counts "missed" = > 1.5 x median): idle / search / sort / launch
  / close medians 7.0 ms, ~1-2 % single missed refreshes; 240 games: scroll, folders, search, sorts no frame > 25 ms
  after the first pass; wheel glide 0-1 frames > 25 ms per run.
- Stress (fuzz110 + wheel notches; FUZZ_WHEEL=1 = wheel-heavy): 2 x 800 + 700 actions, 0 errors.
- Visual: Settings lines 20/20 (31/31 at the cloud line) EN + JA, Dual + My Device; bottom bar 25 px both edges, 81 px
  tall, EN + JA, both modes (scratch barcheck.py); shots.py set reviewed.
- Built 1.1.5 on the owner's setup: launchcheck 10/10 clean opening / same place / nothing active; explcheck 10/10
  (now watches the whole screen: Explorer cascades new windows); taskbar filmed during start-up: the title-bar
  warm-up window never shows a button. Tools made zoom-aware (the PC was briefly at 125 %): launchcheck,
  explcheck (SetProcessDpiAwarenessContext -4), backdrop.py (QT_ENABLE_HIGHDPI_SCALING=0).

## Drag fixes (2026-10-19 late, owner: "it'll snap back" + "the white drop line flickers like crazy")
- Reproduced with scratch dragscroll2.py (a game carried to the edge, edge-scrolled, dropped): dropping ONTO a cover
  (new folder) after edge-scrolling jumped the view - down: 1076 -> 0, up: 9951 -> 10947. Cause: My Arrangement didn't
  know the new folder, so in_order put it at the END; _select_item then scrollToItem'd there. Now _drop_game puts
  FOLDER_PREFIX + fid in the target's place in library_order (the dragged game's entry removed): the view stays put.
  In an automatic sort the folder goes where the sort ranks it; _select_item(glide=True) GLIDES there
  (LibraryGrid.glide_to_show = scrollTo's math in _showing() + the wheel's glide; setAutoScroll off around
  setCurrentRow, else Qt jumps first). Test: DragFolderInPlace.
- Drop line: held still or trembling over a gap it was steady (filmed: 0 of 191 frames missing - scratch markerfilm.py).
  The flicker was the EDGE SCROLL: rows racing past a still pointer switched the line on over every gap and off over
  every cover, and covers under it lifted / dropped (24 changes in 1.5 s). While the edge scroll runs faster than
  DRAG_AIM_SPEED (8 px per 1/60 s) _drag_racing is set: no line, no target lift (_move_game_drag), and letting go
  then puts the game back (nothing was shown to aim at). Slow edge scrolling still shows them. 24 -> 0 changes.

## Refocus hitch (2026-10-20, SOLVED)
- Cause: pressing the TITLE BAR. Windows' own WM_NCLBUTTONDOWN(HTCAPTION) handling waits, without running the
  program, until the button is released or the mouse moves (drag detection) - frozen exactly as long as the click is
  held (held 30 ms -> 32 ms, 100 ms -> 102 ms; a click inside the window: 0). Every app has it; browsers / Steam draw
  on another thread so it never shows. Fix: KeepsTitleBar.nativeEvent eats that press (_caption_pressed); a PreciseTimer
  (_watch_press, 8 ms) watches the button: released = a click; moved past SM_CXDRAG / SM_CYDRAG while held -> window
  moved by the offset (no lag) + windowHandle().startSystemMove() (snapping etc. as usual). Double-click maximise is
  its own message (untouched). Measured with real Opera <-> app clicks (scratch refocus.py / dragcheck.py): 0 ms frozen,
  drag follows the mouse exactly, double-click maximise + restore OK. 268 tests pass.
- Earlier steps kept: LibraryGrid WA_InputMethodEnabled False (harmless; NOT the cause), sys.setswitchinterval(0.0005).
  The IME / text-services experiment switches and the focus message log were removed once solved (1.1.6). Debug:
  IKEMEN_DEBUG_FRAMES=always (frames.log outside sessions too).
- DON'T: py-spy / in-process SuspendThread samplers on the owner's app (froze / crashed it).
- Second, smaller one (owner: "minor stutter when tabbing in"): Qt's item view repainted the WHOLE grid (and the still
  picture was remade) on every window switch - WindowActivate/Deactivate and focus in/out with ActiveWindowFocusReason.
  LibraryGrid.event / focusInEvent / focusOutEvent skip QAbstractItemView's handler for those (QAbstractScrollArea's
  runs); covers look the same focused or not. Alt+Tab test: a skipped refresh on most switches -> ~1 in 10 (a bare Qt
  window's level). IKEMEN_DEBUG_LATE_MS (default 20) lowers the frames.log threshold for small hitches.
- Wheel-press scrolling (owner, 2026-10-20): _AutoScroll (middle press in the grid; hold = until release, quick click =
  until next click / wheel / Esc / switching away); counts as a glide (_glide_to) so the strips draw it.
  AUTO_SCROLL_DEAD / _SPEED / _CLICK_S.

## Wheel-press scrolling stress pass (2026-10-20, owner: "do em all... as perfect as regular scroll")
- Bench: claude-tools autobench.py <appdata> [library search folder swap ends misc small] (real cursor via
  QCursor.setPos, Qt events for buttons / wheel / keys; frame timing, evenness per frame vs speed x frame time, paints,
  old-way frames, main-thread decodes, hover, stuck states, pixel checks with diagnostics) and autoreal.py (REAL
  SendInput middle / wheel / Esc / left click: 14 checks). autoprof*.py = per-piece timing of fast runs. Copies:
  %TEMP%\claude\C--Users-Jaden-Desktop-VN-Cloud-Test-vnlauncher\0051e5ba-009c-49f3-9334-137778801b2d\scratchpad\
  adbig (600 games), adsmall (owner's look, 22), adsolo (My Device).
- Fixed: (1) steps placed by WHEN THE FRAME SHOWS - frame_time() (DwmGetCompositionTimingInfo: last vblank + period;
  _DwmTiming is pack 1, 292 bytes) - not when the step ran (0.5-4 ms late, unevenly): 5,000 px/s moved 22-55 px a
  frame, now 34-35. The wheel glide's _glide_step uses it too. (2) Each cover arriving mid-scroll repainted whole ROWS
  on every strip it touched (~4 ms): visible_range gives whole rows; a still cover draws only inside its own cell and
  cells never overlap (checked 1000-1913 px wide), so _patch_layer paints just that cell + cover (_draw_strip only=),
  found via _index_of (id -> row, checked on use, cleared by _drop_layer) instead of walking five screens. (3) Upward
  runs built the strip BEHIND (direction came from _glide_to >= v, and _glide_to = the unrounded position): _heading.
  No strip past the end; a frame building a strip ahead skips that frame's patches; _hand_back patches queued arrivals
  (else the next flick showed placeholders for loaded covers). (4) Esc never stopped it: keys arrive as
  ShortcutOverride and the window's Esc shortcut took them - now any key stops it, Esc accepted (does nothing else).
  (5) Steering lifted covers (viewport MouseMove -> _set_hovered): none while auto_scrolling(); a press settles a
  lifted one. (6) Nothing to scroll: a press does nothing (it showed the cursor and ate the next click).
  (7) REAL BUG for any fast scroll: _load_wanted_covers skips covers in memory at request time; one pushed out of the
  120-cover memory before the answer was marked GIVEN UP (placeholder in strips + decoded on the window's thread
  whenever drawn, until the library reloaded) - _pushed_out asks again. MainWindow._tile_games shared helper.
- Results (PC, 143 Hz, owner's look): slow / crawl / steering / search / folder / small library / My Device ~0 late;
  600 games at 5,000-max px/s 2-4 % single late frames (was 7-20 %), steps even; swap wheel <-> press 51 rounds no
  jumps, 0.1-0.2 % late; pixel checks 0 differences (were 3-5); wheel glide (scrollstress) unchanged ~1 %; autoreal
  14/14. Tests: test_features.WheelPressScroll (7).
- Bench gotchas: frame gaps only within one session; a press is delivered ~25 ms after SendInput (measure at start()).
- Pointer (owner, 2026-10-20): scroll_cursor(way) = the drop-downs' chevron, up + down (centres 7 px from the hot spot,
  text colour, band-coloured edge), replacing Windows' SizeVerCursor; the way it's scrolling bright, the other 0.35.
  Both lit only at the press or after AUTO_SCROLL_REST_S 0.15 back in the middle (a quick reverse goes straight
  across). AUTO_SCROLL_DEAD 12 -> 6 (owner: slow starts felt dead). Folder bar margins 14/10/16/12: the folder name
  17 px from the top bar and 17 px from where the covers are cut off (was 10 bottom 0: covers cut right under it).

## Session 2026-10-24 (late): drag-scroll stutter, going home cleanly (uncommitted, after 2.0.0)
- Edge-scroll stutter at set-off: while a game is held, MainWindow._tick redraws the lights / picked-up cover / settling
  hovers each frame with a plain update; _paint_normal dropped the strips every frame, so reaching the edge built them
  all in one frame (4 x ~2 ms -> late frame). The tick now sets grid._keep_layer during a drag (those parts are left
  out of the strips anyway); _begin_drag starts _prebuild LIFT_S + 20 ms after pick-up. dragbench: strips built
  mid-scroll 6 -> 0; remaining late frames 0-2 per 3 s (like the wheel).
- DragGhost._step redrew at most every 7 ms: at 143 Hz (6.99 ms) every other frame -> lift / landing at ~70 fps.
  Now 0.5 x frame_period(). Landing repaints 16 -> 26-29 per 0.22 s.
- Let go where it can't land (or Esc): it glided home - over the bars, or toward a place scrolled out of view (it
  swelled and faded where it was let go). Owner's choice: the floating copy now fades out where it is (land() to its
  own rect, opacity 0) and the cover fades back in at its place with the usual arrival fade (appearing, started at
  appear_fade 0.75 = how dimmed it was; _dim_gid cleared at once). Folders / trash / moves still glide.
- Fast full-force up-and-down drags (owner: "max force, up and down, fast") - scratch yoyo.py: 11-13 late frames + 40
  normal-way paints in 6 s, all at the turns: (1) at the end, still pushed past the edge, the glide ended; (2) the
  swing to the other edge crosses the middle (target 0) and ended it there. Now: past the edge at the end it stays a
  glide, held; stopped elsewhere it stays one for DRAG_REST_S (0.15 s) before handing back to aiming / normal drawing.
  Result: normal-way 40 -> 4 (pick-up only), late 1 per 6 s once the app has settled. A cluster ~3.4 s into a run
  started 1.5 s after opening = start-up work; gone when the run starts 10 s after opening.
- Drag right after a game closed (owner: "stuttery 3 fps mess"): found with a recorder run in the owner's real app
  (scratch recorder.py: every drag step + who moved the scroll bar). One of Qt's own item-view timers (QEvent.Timer
  in LibraryGrid.event) moved the library ~30 px under the edge scroll right after _play_finished, which ended the glide
  (_scrolled_elsewhere) -> a jump + a fresh start. setAutoScroll(False) did NOT stop it. Fix: _scrolled_elsewhere puts
  the value back while a game's edge scroll runs (_drag_scroll_pos). Left: ~0.3 s after a close nearly the whole
  window repaints each frame (bar cross-fade, status fade, Synced fade, Read button): steps 3.2 -> 5.6 ms med, 9.7 max.
  Owner's choice: while a game's edge scroll runs, the bars' changes wait (_bars_wait / _bars_later / _bars_flush in
  _update_details, _update_sync_label and _play_finished's messages; flushed when the scroll stops or the game is let
  go). Replayed close mid-scroll: 0-0.3 s after, steps 5.6 -> 4.1 ms med, max 9.7 -> 6.2.
- THE REAL CAUSE of the "3 fps" drag after a game closed (owner's description: picking a game up WHILE the session is
  still ending): drags are refused while self.worker runs, so the held button's moves went to Qt = its own
  drag-select, whose edge autoscroll (QEvent.Timer) jumps the library a few times a second. The eventFilter now eats
  held-button moves while a worker runs; the drag starts once it's done. (The recorder only saw the aftermath.)
- Picking a game up while a dropped one fades back in: the fade counted as a search arrival (_search_moving) and kept
  the strips off (~30 slow frames). MainWindow._returning marks drop-return fades; _search_moving(returns=False) ignores
  them for the strips, _sync_skip leaves them out and _paint_layer draws them live (under_pass, light with it).
- Title bar click didn't focus the window: KeepsTitleBar eats WM_NCLBUTTONDOWN (refocus-hitch fix), and Windows'
  handling of it was what activated the window. _caption_pressed now activates it itself. Owner: fixed.
- Seen, not changed: a gen-2 garbage collection took ~10 ms once (outside the drag); gc.freeze() after start-up is an
  option if late frames show up again.

## Ideas for later (owner interested, not scheduled)
- Language flags on the cover picker (owner, 2026-10-25: "add flag implementation to the idea pile"), like VNDB shows.
  Data: add "languages.lang" to vndb._covers' release query -> Cover.langs (main cover: the VN's "olang"), ~15 min.
  Showing: real flag images ~1 h (Windows can't draw flag emoji - it shows "JP" letters - so bundle ~20 small flags
  from an openly licensed set, drawn in a corner of each thumbnail + tooltip with the language name), or text tags
  "JA / EN · ZH" under each cover ~20 min (fits the monochrome look). Flags would be the only colour besides the lights.
- Magpie (owner, 2026-10-28: idea pile). Per-game "Launch With Magpie" + a Magpie path box in Settings; we only START
  Magpie beside the game (its own per-program profile with auto scale does the scaling) - never write Magpie's config
  (undocumented, changes between versions). Magpie captures the window, doesn't inject, so LE + Luna should coexist;
  test that Luna's text window stays above Magpie's full-screen view. ~2-4 h. Works today without us (hotkey
  Alt+Shift+A in 0.12). DxWnd assessed + NOT recommended (injects like LE/Luna -> clashes, /R:n picks by list
  position, its process sits between us and the game); own resolution switching = crude, Magpie does it better.
- Agent text hooker (0xDC00/agent, Frida-based; owner, 2026-10-29: idea pile). Only worth it for emulated (yuzu /
  Vita3K / PPSSPP / RPCS3) or Unity games Luna can't hook; Luna covers normal PC VNs. Agent needs a per-game script and
  the user picks target + script + Attach in its own window; no script = no text (it doesn't guess like Luna). Its
  command line (`agent.exe [options] [target]`) is undocumented - check `--help` first (~15 min). Only build the fuller
  version: script file chosen once in Edit, "Launch With Agent" greyed out until then, and only if the command line can
  auto-attach (otherwise it just opens Agent = little value). Luna OR Agent per game (both inject); test with LE;
  Defender may flag Frida. ~2-4 h.
- Characters read / reading speed (owner, 2026-10-29: idea pile, LOW - "usually tracked with programs that take Luna's
  text, so kind of pointless"; build only if users ask for it). Count characters from Luna's text output per session,
  synced across devices -> chars per VN, chars/hour, speed over time. Check how Luna hands text out first (~15 min).
  ~half a day to a day. Also offered + NOT wanted (don't re-propose): reading log / heatmap, VNDB list updating,
  difficulty ratings (jiten.moe).
- Meikipop (owner, 2026-10-31: idea pile, only if it becomes part of the routine). OCR popup dictionary (tray app,
  github.com/rtr46/meikipop, GPL-3.0): no CLI flags for window/region, one saved region set from its tray, no Anki.
  Verdict: deeper integration = bloat; worth it only as a per-game "Launch With Meikipop" = open alongside (like the
  standalone LunaHook path), mainly for games Luna can't hook (emulators / Unity - same gap as Agent). ~1-2 h.
- Folders inside folders (owner, 2026-10-19: "low priority, could be fun if we run out of stuff to do").
- Background writes (owner, 2026-10-24: idea pile; "is it seriously worth it?" - verdict: worth it eventually, not
  urgent). Window-thread cloud writes that freeze the window while Google Drive stalls: reading status, renames (game /
  folder), folder drops / Add to / Remove From / Rename / Remove Folder, rearranging + sort, remove + Undo, the VNDB
  auto cover, Edit / Add Game saves. Plan: ONE ordered background write line (generalise _write_notes), memory updated
  at once, failure -> message + re-read; live poll waits while writes are queued; Undo after its removal; flush on
  close (incl. the os._exit path); tests with a fake 2 s-per-write cloud + fuzz. ~1 day (quick actions 3-4 h, Edit /
  Add Game 1-2 h, tests 1 h). Likeliest moment it bites: marking a game Finished / moving it right after closing it,
  while Drive uploads its saves. No freeze from a write has been reported yet (all seen stalls were reads, fixed):
  decide from data first (a write-timing log), do status / renames / folder drops first if it shows up.
- Cover size slider (owner, 2026-10-24: back to the idea pile, NOT in 2.0.0). See the 2026-10-18 entry below. Re-
  assessed 2026-10-24: ~half a day now - everything since caches at the current size (wheel strips, covers decoded
  at size + prefetch, _flat tiles, placeholders, first-screen prepaint, START_ROWS height, drag ghost, mosaics,
  bookmarks / lights / hover text at small sizes); live preview must scale existing pictures while dragging and
  re-decode on release. Open questions for the owner: Settings slider and/or Ctrl+wheel; per device (lean) or shared;
  smallest ~60 %.
  2026-11-11 (owner asked again, kept in the pile): suggested plan = ~5 fixed steps (60-100 %) so covers stay sharp,
  Ctrl+wheel over the library (covers glide to new places) + a Display setting, per device; test scroll/drag at every
  step + the laptop. ~half a day.
- DONE in 2.0.6 (2026-10-26, taskicon.py; see the 2026-10-26 notes at the end - the RelaunchIconResource part was
  replaced by a folder watcher): Themed icon on a PINNED taskbar button (owner, 2026-10-19): the window icon already follows the theme (Light swap +
  Custom edits; restyle_all / MainWindow.restyle -> app_icon()), and an unpinned taskbar button shows it (owner
  confirmed). A PINNED button (owner's: `%APPDATA%\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\
  Ikemen Reader.lnk`) always shows the shortcut's icon = the .exe's build-time icon, and re-pinning takes the .exe's
  icon again. Two parts, both wanted together: (1) on every theme change write the themed icon to an .ico in
  %APPDATA%\IkemenReader and point the pinned .lnk's icon at it (icon only; SHChangeNotify to refresh Windows' icon
  cache, which can be stubborn - test with a real pinned button); (2) set the window's
  PKEY_AppUserModel_RelaunchIconResource (+ RelaunchCommand / DisplayName, same AppUserModelID "IkemenReader.App")
  so pinning takes the current themed icon (only as it was at that moment - hence (1)).
  Desktop shortcuts too (owner, 2026-10-19): same rule (a .lnk shows the .exe's icon unless it has its own), so (1)
  should also update any Ikemen Reader .lnk on the desktop (user + Public). The program makes none itself; the owner's
  desktop has none today (only an "Ikemen Reader" folder/item, no .lnk). The .exe file's own icon stays the build-time one.
- PINNED (owner, 2026-10-17: "we'll come back to it"): adaptive performance. Measure real frame times (+ Windows
  power status / battery saver) and pick a level: Full (screen rate) / Balanced (cap 60, lights 30) / Light (lights
  <= 30, rest 60 if possible), with hysteresis; optional Display setting Automatic / Always Full / Battery Saver;
  log the chosen level. Lights share MainWindow._tick with hover / drags - split carefully. Buildable + testable on
  the PC (1 core affinity + injected frame cost, mocked power status, forced clock rates); quick final check on the
  laptop. Estimate given: 1-2 hours.
- Gradient options in the colour selector (Custom Theme): a colour role could be a gradient (two or more stops,
  direction) instead of one flat colour (owner's idea, 2026-10-15). Assessed 2026-10-16, skipped for now: 33 roles,
  86 style-sheet uses (QSS takes qlineargradient: easy), 55 painted uses (gradient per shape), 19 colour-maths spots
  (lighter / alpha / contrast warning / blended backdrop / logo recolour: no single answer), gradient editor, and
  Ikemen Sync only accepts #RRGGBB (store gradients in a new field old versions ignore). Recommended scope if
  revived: SURFACES only (library background, bars, buttons, placeholder covers) = ~1/3 of the work.
  Re-checked 2026-10-17 (owner asked which are easy; kept as a note): ALREADY = covers without art (top/bottom
  colours). SUPER EASY = top + bottom bars ("band": style sheet + only the contrast warning -> average colour, and
  the tick icon -> first stop). EASY = buttons ("button"/"button_hover": style sheet + folder tiles, easter-egg
  boxes, contrast warning) and text boxes / drop-downs ("input": + the drop-down list, one painted spot). NOT EASY
  (leave): main library area (blended with the background picture), Read button (PulseButton paints it), lights,
  bookmarks. Shared cost: a gradient option in Custom Theme (second swatch + direction) and storage in a new field.
- macOS / Linux support: UI, sync engine, library already portable; games would run through Wine (start/track via
  wine, save paths inside the Wine prefix + translation between devices), Wine registry for registry saves,
  LE/Luna don't apply, startup/.lnk/window titles/playtime need equivalents, build per OS (Mac signing ~$99/yr).
  Can't be tested from the owner's Windows machines.
- (2026-10-24 clean-up: saved themes + theme editor are built (2.0.0); undo for removal, the closed-at-once
  message and Close Luna exist; the stress test's fingerprint cache exists in memory (sync_engine._HASHES) - keeping
  it on disk only speeds the first check after opening: not worth it. "Cover size changer" merged into the slider.)
- Folders inside folders: assessed 2026-10-24 - ~1.5-2 days (one level only: ~1 day); needs both devices updated together
  (an older version would show subfolders at the top level). Owner: not now.
- Background writes: owner asked 2026-10-24 if worth it - advice: first a write-timing log (~30 min), build only if
  writes ever take 100s of ms.

## Shortcut arguments (2026-10-25, after 2.0.2; owner confirmed it works)
- 相州戦神館學園 万仙陣 opened only AlphaROMdiE's own window ("Siglus RealLive引擎一键解锁程序"): its shortcut
  malie.exe.lnk = "AlphaROMdiE.exe malie.exe" and only the target was kept. Now MachinePaths.args (per device, added
  at the end; old versions ignore it): lnk.resolve_launch keeps a shortcut's arguments; a plain .exe gets those of a
  shortcut to it in its own folder (lnk.args_beside; two disagreeing shortcuts = no guess); play() falls back to
  args_beside when none are stored (games added before). Library.edit keeps args while the exe stays the same; a
  different exe drops them. launcher.split_args splits like Windows (CommandLineToArgvW). Not for LunaTranslator
  --Exec launches. No UI field (owner chose automatic only). Purple status line shortened to "(Only on This Device)".
- Capitalisation rules (owner, 2026-10-25; apply to all new English text): labels / buttons / headings / menu items /
  sync-line states / box placeholders / short progress messages ("Checking Saves...") = Title Case, keeping a, an,
  the, and, or, but and prepositions of 3 letters or fewer lowercase (to, in, on, at, for, of, by) - With / From /
  Without / Into are capitalised. Full sentences (pop-ups, tooltips, status-strip messages) = sentence case, with a
  full stop. "This Device" / "Other Device" capitalised mid-sentence ONLY when pointing at that row in Edit ("Set This
  Device's .exe in Edit"); otherwise "this device" / "the other device". guide.py left as it is (owner).
- Edit: "Choose VNDB Cover" (game.vndb_covers) under Find on VNDB opens CoverPickerDialog straight away for the linked
  VN. Owner's design: Game.vndb_multi (in the game file, both devices) = "its VNDB entry has 2+ covers". Shown only
  while artwork_from == "vndb": vndb_multi known -> simply there when Edit opens (no fade). It FADES IN
  (VNDB_COVERS_FADE_MS 250) only when first discovered: the cover picker came up (VndbDialog.multi), the suggestion
  banner / an older game's first Edit (one background vndb.covers check; written to the game at once, even if Edit is
  cancelled), and _auto_cover after a first play stores vndb_multi itself. Own cover / Remove Cover: the button stays
  until Save (to switch back); after Save, artwork_from = user -> not shown. VNDB unreachable = no button, no message.
  (Rejected: a local per-device count file + background counting at startup - owner preferred this.)

## Fixes 2026-10-20 (evening; released as 1.1.7)
- Cloud folder not answering (Google Drive stall: library vanished ~30 s): _apply_library keeps the games already shown
  (same library_root, _shown_root), status.cloud_waiting, re-reads every CLOUD_RETRY_MS 5 s.
- Settings back to Dual Device: _set_fit_height resizes + re-centres in ONE setGeometry (bottom edge flashed); while
  opening (_aligning) still resize + move as before (one step brought back the open flash).
- Wheel: any mouse wheel glides, also parts of a notch (high-res / free-spin wheels jumped: "smooth only sometimes");
  touchpads (pixel delta or a scroll phase) keep Qt's scrolling.
- Closed windows are deleted (discard(): Settings, Custom Theme, colour picker, font, background). They stayed as hidden
  children and every theme restyle also restyled them - slower the longer the program ran. Closing Custom Theme
  0.40 -> 0.17 s, Cancel 0.15 -> 0.07 s. Keeping the sheet on the main window while open is still right (without it
  the picker opens in 0.54 s instead of 0.24). Picker set-up ~0.24 s = the restyles + grabs LiveColour needs.
- SmoothWheel (app event filter, install_smooth_wheel in main): every scroll area except LibraryGrid glides on the
  wheel with the library's curve (Settings, Edit, Custom Theme, guide, drop-down lists, VNDB, restore...); item views
  switched to per-pixel scrolling; touchpads / sideways / modifiers / nothing to scroll that way -> Qt as before.
  Test: SmoothWheelEverywhere.
- Drive outage + Read: an unreadable cloud reads as empty -> decide() = PUSHED (never "deleted everything") -> the
  push fails -> sync.failed, game not started. Local saves never touched.
- SmoothWheel fixes after the owner's checks: a notch past the end while still gliding there is spent (handing it on let
  Qt scroll the bar itself and cut the glide off: Settings "bounced"); a drop-down / number box / slider inside a
  scrolling window passes the wheel to the window (the glide slid Language / This Is under the pointer and the next
  notch switched them). While gliding, a QScrollArea in a dialog gets a solid background (COLORS["bg"], _solid) so Qt
  slides what's drawn instead of repainting the whole view: Settings quick wheel late frames 9-16 -> 0, pixel-identical
  (dark + light). Owner's mouse sends whole notches (120): the fine-delta change wasn't his "sometimes smooth".
- Launch: the library's first glide builds its strips on the spot (one ~14 ms frame); after ~0.25 s as steady as ever.
- Probe scripts (scratchpad, this session): allscroll*.py (real wheel over each window, steps + paints per frame).
- Wheel-press scrolling everywhere: _AutoScroll split into _begin / _end / _move hooks (library: glide + strips);
  _AreaAutoScroll for any other scroll area (SmoothWheel._press on a middle press over a scroll area or anything inside
  one; solid background while it runs). Test: WheelPressEverywhere.
- Every flick started with an 8-16 ms frame: right after each glide, drawing the lights' still picture (render() into
  _still, _making_still) went through _paint_normal and DROPPED the strips, so the next flick rebuilt them. Now a
  still-picture render never drops them (nor uses up _keep_layer). Owner's real setup, 3 automatic launch + scroll
  rounds (scratchpad launchscroll.py: closes the app, starts it with the recorders, wheel spins the moment ITS window
  shows - matched by pid, not title: an Explorer window "Ikemen Reader" exists): late steps ~20 -> 1-2 per 500,
  slow glide frames only the very first flick after launch (11-15 ms, strips not built yet).
- Easter egg fades (owner: "something seems off"): the see-through dark layer made Qt redraw the whole window (background
  picture too) every frame: ~40 % late frames, darkness steps 20-30 uneven; boxes popped in / out. Now EasterEgg fades
  over a picture of the window (_freeze: window.grab() before it shows / on dismiss with the boxes hidden and the layer
  drawing nothing, WA_OpaquePaintEvent) with box pictures (_box_picture: render() on transparent - grab() gave a solid
  square) fading alongside; FADE_S 0.3, ease-out cubic placed by frame_time(); settled: _thaw = the live window (swap
  pixel-identical). Late frames 33/80 -> 4-10/100 opening, 30/34 -> 0-6/45 closing; steps even (12). Test updated
  (SmoothAnimations: the boxes are live after the fade).
- Easter egg boxes: words / right-hand edges shifted when a wiggle settled (Windows draws text + edges one way while
  turned or grown and snaps them to pixels upright at rest size; the size also snapped its last 0.002). WobbleBox now
  shows _settled_picture(scale, fill) = the box drawn EXACTLY as before standing still at the size it's heading for
  (old look within 2/255), 1:1 when still, moved / turned / grown from there while moving; a new size / colour blends
  from the picture it left over the move. TrashButton's final snap 0.002 -> 0.0002. Settle now = a slight even
  sharpening (~2x a normal late frame's change), no shift. (A 2x-picture version was tried first: words looked
  lighter at rest - owner: "odd".)
- Long drop-down lists (60 rows, real wheel): per-pixel glide, 1-2 late of ~110 frames, list paint 2.4-3.3 ms.
  ThemedCombo lists scroll per pixel from the start; _AreaAutoScroll._begin switches any item view to per pixel (same
  row kept on top) - wheel-press in a list moved whole rows before. In an open list it scrolls, the list stays open.

## Session 2026-10-24: hover bug, smooth drag edge-scroll, even wheel steps
- Bottom-row hover bug: while a mouse button is held the grid keeps the mouse past its edge, so itemAt() found the row
  hidden under the bottom bar and lifted it. The viewport MouseMove handler now only hovers inside viewport().rect().
- Drag edge-scroll (owner: "make it as smooth as scrolling"): strips (layer_active) now stay on during a drag; the
  picked-up game is drawn live with its light then faded (_sync_skip adds _dim_gid), the drop line is drawn on top of
  the strips, set_marker keeps the layer (dropping it cost an 8 ms hitch at scroll start). _drag_autoscroll: speed eases
  with a critically damped spring (DRAG_SCROLL_EASE_S 0.16), brakes before the end (DRAG_SCROLL_BRAKE 5000 px/s^2),
  moves a WHOLE number of px per refresh with hysteresis (no 1,2,1,2 judder when slow; minimum 1 px per refresh),
  timed by frame_time() / frame_period(), repaints right after setValue (before the mouse work). Mouse moves during a
  drag are handled once per frame (_drag_moved), the ghost only moves (no repaint). Owner's choice: no drop aiming while
  scrolling (the aiming work was the last difference from the wheel); only letting go while scrolling fast
  (> DRAG_AIM_SPEED) sends the game back. Measured on the owner's library: steps constant mid-scroll, late frames
  ~= the wheel (1-2 per 3 s).
- Wheel glide steps: per-frame step now changes by at most 1 px and only in the glide's direction (within 1.5 px of the
  curve): one notch 1,2,2,3,3,4,4,4,5..5,4,4,4,3,2,2,2,1 instead of jumps like 4,4,4,4,6.
- Bench tools in ..\claude-tools: dragbench.py (real-window drag scenes, env DB_*), film.py (samples the real screen
  each refresh; it disturbs timing itself, so late counts with it on are inflated), dragprof.py.
- DROPPED by the owner: "keep the saves from before a Find It While Reading session" (rare case; the setup-saves
  marking from 2026-10-19 already covers the real problem). Don't re-propose.

## Session 2026-10-24 (cont.): Notes, Saved Themes, the 2.0.0 sweep
- Notes (owner's spec): right-click a game -> "Add Notes" ("Notes" once it has some), under Edit. NotesLayer (DimLayer
  base, shared with EasterEgg: frozen-picture fade, click outside / Esc closes): ElidedLabel title 20pt in the text
  colour + QTextEdit (per-pixel scrolling, so SmoothWheel glides it) 72.5 % of the window each way, both centred
  together, size follows the window. Saved on CLOSE only (owner's choice), only if changed. Game.notes (last field).
  Opens at once from memory; a background read shows newer notes from the other device unless typing has begun
  (NotesLayer.refresh). Saved in the background (never during the fade): in memory at once, then written; saves of one
  game queue in order (_notes_queue / _notes_saving); closing the program writes anything pending (_flush_notes, also
  before the "game still running" os._exit). Every key but Esc stays in the box (ShortcutOverride accepted: F5 /
  Alt+Left / Enter / Backspace never reach the window). Removing a game warns that its notes go too (both-devices
  wording when shared). Other device removed the game meanwhile: notes.gone message.
- Saved Themes (owner's spec): Custom Theme gets two tabs (left, centred between the window top and the content: 18 px
  above and below) "Colours | Saved Themes". Saved page: ThemeGrid (ONE widget draws every card - 41 widgets made each
  live restyle 245 ms instead of 65): 2 per row, each a small drawing of the library in its colours / background (crop +
  opacity) / font, name below (elided), the big dashed + last ("Save Current Theme" -> name asked). Click = preview
  everything (colours, background, fonts); Save keeps it, Cancel restores all. A theme without a background REMOVES the
  current one (owner). Right-click: Rename / Delete (Are You Sure?). Shared via the cloud: themes.py,
  <library root>/themes/themes.json + pictures/<id>.<ext> + fonts/<file> (same-name different fonts -> _2 suffix).
  A damaged list is never overwritten (strict read before writes). The cloud is touched ONLY in the background:
  the list loads as the window opens (load_saved_themes: local copies in %APPDATA%\IkemenReader\theme_cache - only
  new/changed files copied, unused ones tidied, the one being tried protected - pictures decoded small with
  QImageReader.setScaledSize, 4x faster); save / rename / delete run in the background then reload; picking a theme
  with a picture decodes it in the background first (the library decoding a 4K picture while drawing froze 50-100 ms).
  Fonts: shown from the cached copy (_PREVIEW_FONTS, loaded once), added for good (add_user_font) only on Save;
  missing everywhere -> this device keeps its own. Solo: going solo copies themes (SOLO_PARTS), back to Dual merges
  (themes.merge: added / renamed / deleted while solo; a rename made on the other device meanwhile stands).
  Measured (40 themes, 4K pictures): open 40 ms, background load 0.48 s cold / 0.3 s warm, cards 0.4 ms to lay out,
  ~1 ms each to draw, scroll frames <= 4 ms, picking = the same restyle as any colour change.
- 2.0.0 sweep: APP_VERSION 2.0.0. pyflakes clean; every tr() key exists in EN + JA, placeholders match; review of all
  changes since the 1.1.0 audit. Fuzz (claude-tools fuzz200.py = fuzz110 + notes, saved themes, drag edge-scrolls,
  faulthandler on) found: delayed calls running on windows already deleted (ThemedCombo._update_arrow, FitsScreen
  _top_up, VndbDialog.search, PopupsToFront._reveal, DragGhost, Custom Theme) - now QTimer.singleShot(ms, context,
  fn): dropped with their window. The silent hard crashes (exit 127) were the HARNESS: QTest.keyClicks with
  Japanese text hits a Qt test-library assert (qasciikey.cpp) - fuzz200 types ASCII only; qInstallMessageHandler now
  logs Qt's own messages (an assert's text), faulthandler on.
  Test fix: SmoothHoverPopups.test_deselect... flaked when a whole-grid redraw landed in its pause (painted_all, by
  design) - the test now starts from a known state. Notes title elides; saved-themes grid lines up with Save when no
  scroll bar shows; tab buttons follow any page switch; theme menu "Rename" like the folder menu's.
- Bench tools added: claude-tools themebench.py (saved themes latency / stress), notesbench.py (notes / egg fades in a
  real window), bench2\ (a copy of the owner's library + settings pointed at it, for real-window benches).

## Session 2026-10-25: 2.0.2 (folders: add into, rename at the top; removal fades)
- Adding while a folder is open (drag-drop .exe/.lnk or + Add game): the saved game goes into that folder
  (_add_files `into`); setting up the other device's game here only files it if it has no folder yet.
- Folder bar name = ElidedLabel (clickable) -> same in-place rename as the bottom bar's name (_start_rename(top=True);
  its own box f_title_edit + ClickAway; _rename_parts picks box / label / click-away).
- Dropped on the trash: the cover STAYS FADED in place (as while dragged, owner: not hidden) while Are You Sure? asks
  (_asking_gid; _landed keeps the dim; the lights-only quiet frame is off meanwhile - it drew the light at full).
  Cancel -> _fade_back(gid, 0.75) (same as a failed drop).
- Every removal (trash click / drop, right-click, Edit): the cover fades + shrinks out from a grid snapshot (the
  search's _leaving pictures), THEN the others slide into the gap (_slide_t0 moved LEAVE_S ahead; slide_offset clamps
  t >= 0). Still in the grid after (removed here only, both devices shown): nothing fades. Undo = the reverse: the others
  make room, then it fades back in (appearing delayed SLIDE_S).
- Full suite now ~7-8 min on the PC with the app open (was ~3): no test hangs (watchdog run, 45 s per test); earlier
  "hang" = just my 500 s timeout. Run it in two halves or give it 10 min.

## Session 2026-10-25 (later): 2.0.3 redone - folder return, drag jumps (found with a drag recorder)
- Back out of a folder: lands on the exact scroll value the library had when the folder opened (open_folder /
  _select store _library_scroll); only if the folder tile is fully off screen there is it scrolled into view. Before:
  scrollToItem only, which nudged a tile half under the bottom bar into full view = "a few rows off".
- Drag recorder (temporary, removed; recreate if needed): per-frame scroll value / range / grid geometry / marker in
  _drag_autoscroll, every scroll bar valueChanged with a short stack, every range change in updateGeometries, drop /
  landing / slide offsets for 1.5 s after a drop. The stacks pointed straight at each cause:
  1. "jumps quickly then snaps back": Qt's delayedAutoScroll (QAbstractItemView timer, ~doubleClickInterval after a
     press) scrolls a pressed, partly hidden cover into view - mid-drag, 30-45 px. LibraryGrid.timerEvent sets
     _in_timer; scrollTo ignores timer calls once `dragged` (set in _begin_drag, cleared on the next press).
  2. "weird effect" placing a game: _move_to ended with _select_item -> scrollToItem: a game dropped under the bottom
     bar scrolled the library up to 100 px at once, after _slide_from's "before" picture -> every cover slid. Now
     _select_item(iid, scroll=False).
  3. "auto scrolls up a bit" in the last rows: Qt's own updateGeometries range (no GRID_END_EXTRA, 36 px shorter)
     clamped the value before ours widened it. updateGeometries now keeps the value (marked _gliding meanwhile so a
     glide / edge scroll isn't ended by it). Top needs nothing (both ranges start at 0).
- A cover pushed into another row by a drop slides in one cell from the edge beside its new place (was a diagonal
  slide across the whole grid). The drop line / drop also work in the grid's thin side margins (_drag_hit: over grid).

## Arrangement per view (2026-10-25, owner)
- Owner: "My Arrangement should not affect any arrangements on other devices apart from ... Both Devices" (they use
  This Device on both computers; covers placed for one library moved in the other). Before: ONE shared order.json
  (+ folders.json "order") written from every view on both computers (merge_order kept hidden games' places, but the
  shown ones still moved on the other device).
- Now: Both Devices = the shared order.json / folders.json orders (unchanged). This Device / Other Device = this
  computer's own, in <cloud>/views/<slot>.json {"library": {view: ids}, "folders": {view: {fid: ids}},
  "folder_sorts": {fid: sort}}, written only by that device (no Drive "(1)" copies). A view never arranged here starts
  from the shared order (nothing jumps on update). Library.slot (set in the non-solo branch; My Device = "": all
  shared, as before). MainWindow._own_view / _lib_order / _folder_order / _own_folder_sort / _set_*.
- Other contradiction fixed: a folder's SORT was shared (folders.json "sort") while the library's sort is per device;
  now per device too (first choice here starts from the shared sorts). Dragging inside a folder sets its sort to My
  Arrangement on this device only.
- Library.set_folder also takes the game out of THIS device's view lists (lands at the end, as in the shared order);
  the other device's file is left alone (a stale id there is ignored by in_order).
- Still shared on purpose (game data, not view): folder membership + names, statuses, titles, covers, notes. Owner
  agreed 2026-10-25: folders stay shared (per-device folders would split one game between folders) - don't re-propose.
  Test: ArrangementPerView.

## Unfocused wheel scrolling (2026-10-25, measured, not fixed)
- Owner: wheel scrolling less smooth while the window is unfocused (PC, desktop focused, "just less smooth").
- claude-tools/screenwheel.py (SendInput wheel + 1-px screen column grabbed each refresh = what DWM shows): late
  shown frames ~9-11 % focused vs ~21-23 % unfocused, and ~10 % fewer distinct pictures unfocused. The app's own
  glide steps are identical both ways (abwheel_focus.py: 0 vs 2 late of ~1800) -> Windows presents them differently.
- NO effect (tried, removed): main-thread priority HIGHEST, process HIGH_PRIORITY_CLASS, GPU scheduling priority
  (D3DKMTSetProcessSchedulingPriorityClass HIGH, needs a real OpenProcess handle). DwmFlush returns ~0.13 ms after
  vblank (phase.py). Sleeping in the vsync thread after DwmFlush halves the rate (bad experiment, ignore).
- Left: the GPU route (QOpenGLWidget / flip-model viewport) - the bigger job from the 2026-10-20 plan.

## Language list fade (2026-10-25, owner's idea; in 2.0.4)
- Settings' Language list covered the Font / Ikemen Sync / About row. Owner rejected segmented buttons and opening
  upward; their idea: what the list lies on fades out, picking fades it back. FIRST built WRONG (faded the whole page
  below) - owner: only the things directly UNDER the list, layer-wise.
- Veil (app.py): a mouse-transparent child of the window painting the window's bg colour over each leaf widget
  (whole buttons / labels) that meets the list's reach (ThemedCombo._list_need) and starts below the box (not the
  scroll bar). ThemedCombo.veil: showPopup -> veil.cover(then _show_list); hidePopup -> uncover on the NEXT event-loop
  turn, so a picked language (relayout + _fit_height) is in place first and doesn't eat the 0.1 s fade. Rects found
  again on every window resize. Test: LanguageListFade.
- Still open: Cloud Folder section 31 px above / 20 below (the "cloud" rule's +11 is room for This Is's list).
  Offered: give This Is the same Veil, then SETTINGS_RULES "cloud" back to 20/20 - owner hasn't answered yet.

## Laptop test pass (2026-10-25 night, 2.0.4, owner: "run all the tests you can" on the laptop)
- Laptop: Ryzen 3 7320U (4 cores), Radeon iGPU, 1920x1080 at 125 % zoom, 60 Hz, ON BATTERY (clock pinned at 2.4 GHz).
  Tests ran on a copy of the owner's library (69 games, 40 in folders; saves left out, save folders / registry blanked).
- FOUND: message() (every pop-up) never deletes its window; with done_when (the "already running" pop-up in
  _launch_problem) its 400 ms timer keeps calling launcher.already_running() after the pop-up closed = ~29 ms on the
  window's thread 2.5 x a second for the rest of the session. Also not discard()ed: add-game GameDialog (+ its VNDB /
  cover pickers), NameDialog (new / rename folder), RestoreDialog, ConflictDialog, DetectDialog, UpdateDialog,
  SaveChoicesDialog. Each stays a hidden child, restyled on every theme change: measured 0.27 s per theme change at
  start -> 1.07 / 1.92 / 2.71 s after 30 / 60 / 90 pop-ups (~27 ms each).
- FOUND (tests only): closed MainWindows were never deleted between tests and kept their timers -> later tests 24-76 s,
  1.8 GB, 18+ min run. test_features now deletes each test's closed main windows (timers stopped, save check + tasks
  waited first): 302 OK in ~9 min, flat memory.
- Start-up (built exe, real library on G:): picture appears after 5.6-6.3 s; 3.5 s with the same library on C:.
  Window thread before show: import 0.84 s, prepare_first_screen 1.84 s (40 covers read from G:; 0.56 on C:),
  __init__ 1.71 (game files from G: 0.52), restyle_all 0.65. Deferring the first save check saves only ~0.25 s.
  The first restyle_all in apply_settings looks redundant but ISN'T: skipping it (543 -> 9 ms) breaks the top bar
  layout ("Synced" cut to "Syncec") - don't re-propose as a one-liner.
- Fine: zoom ignored (1200x833), borders themed, Settings flush (+0/+0) and centred; launchcheck 10/10 clean / same
  place / nothing active; wheel scroll 0 late frames in ~2,000; wheel-press 0 late; drag edge-scroll smooth (the
  bench's 120-215 ms "pauses" are the pointer's 0.2 s travel to the edge, not stalls); notes + egg fades 0 late; sorts
  ~15 ms; fuzz200 1,486 actions 0 errors; bench110 2.0.4 vs 1.1.7 A/B equal (no regression).
- Slower than 10-19 (battery?): easter egg rocking ~50 fps (13.7 ms paint); Custom Theme first open 1.2-1.5 s (Qt's first
  styling; 0.4 s after), colour picker ready ~1.2 s (0.6 s on 10-19).
- Cosmetic: Settings path boxes show the END of a long path (Qt default) - Luna's loses only its "C".
- Re-measured PLUGGED IN (clock ~150 % vs 95 % on battery): everyday bench (hover / search / sort) 0-1 skipped frames =
  the battery runs' skips were the battery; start-up 3.6-4.0 s (battery 5.6-6.3); egg rocking ~56 fps (11.7 ms
  paint); colour picker 0.82-0.88 s; Custom Theme first open 1.34 s (NOT battery: Qt's first styling, 0.35 s after);
  leftover pop-ups still cost theme changes 0.22 -> 0.85 / 1.22 / 1.81 s after 30 / 60 / 90 (NOT battery).
- FIXED (owner: "Fix that bug"): run_once(d) = exec() then discard(); message() (all pop-ups incl. done_when's
  timer), Help and Guidance, both cover pickers, VNDB search, Save Choices, add-game GameDialog (both), New / Rename
  Folder, Restore, Conflict, Detect, the welcome Settings. Answers are read before deleting (all set in __init__, so
  Cancel is safe). Left alone: UpdateDialog (once per update; its download thread stays wired to it after Cancel).
  Measured: 90 pop-ups -> 0 left, theme change 0.15 s flat (was 1.81 s plugged in). Test: PopUpsAreDeleted (fails
  with the fix switched off).

## PC, 2026-10-25 late (after the laptop hand-over)
- Path boxes show the START of a long path (owner: "do 1"; Windows standard): app.path_box() for Settings' Cloud Folder /
  LE / Luna / Anki and the game window's exe + save folder (both devices). Back to the start when set by Browse /
  the save suggestion or when left. Owner: cut-off paths must end in "..." -> app.PathBox draws it when not focused
  (three full stops by hand: Qt's "…" is centred dots in the Japanese fonts), same text position as QLineEdit;
  full path on hover when cut via tip_at (SmoothTip; unless the box has its own tooltip, e.g. Other Device). First
  try called QToolTip.showText from event() -> Qt's own popup alongside ours flashed (owner) - never use QToolTip.
- Hover pop-ups wider than half their window may use the screen's width (SmoothTip._room; owner picked this over
  two-line paths / leaving it): a full path's tip was pinned to the Settings window's right edge, only moving up/down.
  Narrower pop-ups still stay inside the window. Test still to add (end-of-work pass).
- Start-up on the PC (startsteps.py, safe copy of the real library on C:, 69 games): window shown at 1.46 s (first
  run 2.32 s). Reading every game file + all 69 covers straight from G: (files warm): 0.6 s, from C: 0.1 s. So local
  cover copies would save the PC only ~0.3-0.5 s (laptop ~1.3 s on battery). Owner asked how hard / my take: not
  urgent; not built - raise again only if the laptop's start-up bothers the owner.

## Scroll stutter = Wallpaper Engine (PC, 2026-10-26 ~00:30)
- Owner: library wheel scrolling stuttered (focused; "almost smoother unfocused"). Cause: Wallpaper Engine
  (wallpaper32.exe) using ~36 % of the GPU: claude-tools/screenwheel.py's screen sampler fell from ~145 to ~100 grabs/s
  (the whole screen's presentation slowed). Paused (`wallpaper32.exe -control pause`) -> 145/s, ~7 ms median gaps;
  owner: "Without wallpaper engine on, scrolling is perfect both focused and unfocused". FIRST CHECK next time
  scrolling stutters: GPU use per process (Get-Counter '\GPU Engine(*engtype_3D)\Utilization Percentage').
- Same conditions, alternated twice: tonight's code vs 2.0.4 equal within noise (focused 43-44 vs 34-39 % late,
  unfocused 53-54 vs 47-50 %); nothing in the diff runs while scrolling. Both still above the afternoon's 9-11 %
  (unexplained; owner sees it as perfect, so left alone).
- Side finding, not acted on: with the window visible and idle (lights pulsing), csrss uses ~21 % 3D GPU (1 % when
  minimised; not the pointer, not DwmFlush, window not layered) = Windows' cost of showing our GDI-flushed drawing.
- screenwheel.py gotcha: the app it starts inherits its stdout -> a piped run never ends; start it with DEVNULL
  (fixed in claude-tools/screenwheel.py).

## Colour code boxes + Discord picture (2026-10-26, owner)
- Owner: "highlighting a colour box starts from the start of the text". Live test with real mouse input (real
  window, owner's fonts/theme): clicks and drags land exactly where pressed - Qt/Windows normal. The cause was
  double-click = word selection, which stops at "#" (selects "F6D3DD"). Real bug behind it: pasting "#F6D3DD" over
  that gave "##F6D3DD", cut to 7 characters by setMaxLength(7) -> invalid -> old colour quietly put back.
  Now: HexBox (double-click selects all, "#" included), no length cap, hex_code() reads what's typed/pasted (with or
  without "#", doubled "#", spaces, pasted into the middle = the code after the last "#"). Tests: ColourCodes.
- Discord picture now follows the Main Area colour, not the logo fill (see DISCORD PRESENCE above): the owner's pink
  light theme with a cream logo showed the dark-theme picture.
- Discord: honest Away timer + only the device used last shows (owner, 2026-10-26: "away for 19 hours"; both devices
  open = two statuses, Discord's choice which shows). Away's timer counts from the last use (it used to count from
  the last read / start); coming back = a fresh timer; reading counts as use (not Away the moment it ends).
  `<cloud>/discord.json` {"device": slot}: a device claims it on input while Ikemen Reader / its Anki is in front or
  while reading (written only when it changes hands - whoever wrote last wins, no clocks compared); every 2 s check
  reads it in the background and a device that isn't named clears its status. Closing doesn't hand over: the other
  device stays hidden (even Away) until used. Hidden until the first read (no flash at start); no note = as before.
  A read begun within DISCORD_CLAIM_HOLD_S (5 s) of this device's claim is ignored (Drive may still show the old
  note). My Device (solo): off. Owner chose these over "Away without timer" / "Last Read" line / a cut-off.
- Pinned taskbar icon EXPERIMENT (PC, Win 10, 2026-10-26, owner asked; Ikemen Reader running): pointing the pinned
  .lnk's IconLocation (WScript.Shell) at a NEW .ico file name + SHChangeNotify(SHCNE_UPDATEITEM on the .lnk path,
  then SHCNE_ASSOCCHANGED) changed the pinned button within 3 s, twice in a row (red, then blue), and back on restoring
  the original .lnk. No sign-out / Explorer restart needed. Laptop (Win 11) not tried. Feature itself not built yet
  (see "Themed icon on a PINNED taskbar button" above); owner leaning to 2.0.7.
- Themed shortcut icons BUILT into 2.0.6 (owner, 2026-10-26): taskicon.py. Every theme change (MainWindow.restyle,
  SHORTCUT_ICON_WAIT_MS 500 after edits pause; also SHORTCUT_ICON_START_MS 3 s after opening, and when a .lnk appears
  in a watched folder = a new pin / desktop shortcut) writes %APPDATA%\IkemenReader\icons\icon_<colours hash>.ico
  (10 sizes, PNG entries, like make_icon.py; built on the main thread, written in the background) and points every
  .lnk whose target is this .exe (pinned TaskBar folder, user + Public desktop) at it via IShellLinkW / IPersistFile
  over ctypes (Windows writes the file). Original logo colours -> icon location ("", 0) = the .exe's own. Already
  right = not touched (so our own writes don't loop through the folder watcher). Each shortcut's first state is
  copied to icons\originals. Newest 5 .ico kept. Packaged program only (updater.FROZEN): source runs / tests never
  touch the real taskbar. Chosen over PKEY_AppUserModel_RelaunchIconResource (the folder watcher covers new pins).
  Live check on the owner's PC (built exe): pinned button went from the original star to the pink theme's cream/rose
  star within seconds of opening. Laptop (Win 11) not seen yet.
- Shortcut icons, same evening (owner tests on the built exe): (a) the update ran on every theme step and Windows'
  SHCNE_ASSOCCHANGED made EVERY icon on screen flicker. Tried on the PC: SHCNE_UPDATEITEM alone, SHCNE_UPDATEDIR on the
  TaskBar folder, SHUpdateImage of the old icon - the pinned button ignored all three; only ASSOCCHANGED works. Owner
  chose "update once when you finish": the shortcuts update when Settings CLOSES (Save or Cancel; open_settings ->
  _icon_timer), at start, and when a new .lnk appears - never while editing; nothing changed = nothing written, no
  flicker. (b) Title-bar logos flashed black / white as the colour picker opened: LiveColour's sample looks went
  through restyle_all -> setWindowIcon. Now _ICON_HELD skips the window icons during those samples. (c) While the
  picker drags a logo colour (live layer, no restyle) the window icons follow via MainWindow.preview_logo every
  LIVE_LOGO_MS (16 = every frame, ~5 ms; 100 ms visibly lagged the layer - owner).
- Shortcut icons, gaps closed (owner: "fix everything possible", 2026-10-26 late): a shortcut that can't be written
  (shared desktop / Start menu need admin) is skipped, the rest still update; an icon the owner chose for a shortcut
  (not the .exe's own / not one of ours) is left alone; a deleted .ico (data folder cleared) is made again and
  Windows told; Start menu programs (user + shared, subfolders) added; .ico name includes a hash of Icon.png (a
  redrawn picture = new names, no stale cache); an update still waiting when Ikemen Reader closes runs on close.
  Still unseen: the laptop (Win 11). Owner has no Start menu shortcut on the PC.

## Notes title box (2026-10-28, uncommitted)
- Notes title was unreadable with dark text colours: theme text on the darkened layer (built-in Light measured 1.7:1;
  Dark 15.9). Owner's idea: put it on a button-coloured box like the easter egg's (QFrame#notes_title_box: button fill,
  border, radius 8, padding 14/4; sized to the title, left edge with the text box, no hover reaction). Text on button =
  a pair the Custom Theme warning already checks. Owner to tweak by eye.
- Contrast audit, same day: built-in themes fine everywhere else (>= 4.0). The Custom Theme warning does NOT check text
  on input (text boxes, pop-ups, notes box), muted text (hints, headings, sync line), or placeholder-cover titles;
  text straight on the library area with a background picture not yet looked at. Offered, not built.
- Built same day: the Custom Theme warning now also checks "text in text boxes and menus" (text/input), "secondary
  text" (muted on bg/band/input) and "titles on covers without art" (text on both placeholder ends, muted on their
  middle = "No Cover"); greyed text (other_*, disabled Read) left out on purpose. Built-in themes: no warning (test
  ColourCodes.test_low_contrast_warning_...). Light's secondary text 4.0:1 left as is (secondary, above 3).
- Background picture check: two texts sit straight on the picture - "No Results Found" / "No games yet" (muted at 70 %
  opacity, 2.7x size; even WITHOUT a picture Light measures 2.5:1, Dark 3.1:1) and the folder bar ("‹ Library" + the
  folder's name; transparent bar). No colour check can cover a picture. Options offered, not built.
- Folder mosaics garbled (owner, 2026-10-28, screenshot coverquestion): covers are kept at 2.2x tile size; a mosaic
  square draws them ~5x smaller while painting (bilinear -> aliasing: lettering / lines speckle).
  First try (Qt smooth = averaging) UNDONE: owner "blurry garbled messes" (it was soft; the black line on 紅殻町博物誌 is
  in the art). Compared on the owner's Mareni folder (artifact "Mosaic Sharpness Test"): now / averaged / Lanczos /
  Lanczos + light sharpening / + strong. Lanczos alone ~ averaged (sharpness 68.8 vs 63.0, now 81.8 = partly speckle);
  owner chose Lanczos + LIGHT sharpening (86.5) - the image-editor way to make screen thumbnails.
  BUILT: Pillow (new dependency, requirements.txt; missing -> mosaics as before, CoverCache.no_pillow). CoverCache.mini /
  mini_sources / make_minis / accept_minis: copies at mosaic_size() (rest size, whole device px, rounded down), Lanczos +
  UnsharpMask(0.7, 50 %), made ONLY in the background (~3 ms each; prepared QImage reused, else decoded again), LRU
  MAX_COVERS, each handed out once (_mini_tried; failed ones retried after a reload). Delegate: a ready copy at rest is
  drawn pixel for pixel against the outer edges; hovered it's stretched (+3 %); not ready -> drawn as before +
  MainWindow.want_minis (60 ms debounce, one job at a time). Arrival: LibraryGrid.tiles_changed (strips patched like
  arriving covers + the tiles' spots redrawn); the folder's _flat key includes the copies. Live capture of the owner's
  window: Keromakura folder 63.0 -> 67.6 sharpness, visibly cleaner. On first open / after a window resize the old
  drawing shows for a moment until the copies arrive.
  Same day, after owner checks: (a) hover looked blurrier (rest copy stretched 3 %) -> a second copy at the fully
  hovered size (mosaic_size(dpr, 1 + HOVER_GROW)), the two cross-faded by the hover's growth t; (b) "a tad noticeable"
  snap at the hover's ends -> continuous blend; (c) bottom covers moved down ~1 px as the folder rose (copies lined up
  against the outer edges, whole-pixel heights 129/133 in 129.5/133.8 slots) -> each square's rest spot (rounded) is
  carried along with the tile's growth (constant offset, proportional size). (d) owner picked 2 more: copies FITTED
  (ImageOps.fit: a sliver trimmed off both sides; squares are ~4 % narrower than a cover, which squeezed them) and
  arrivals FADE in over the old drawing (MINI_FADE_S 0.15; LibraryGrid.tiles_changed drives frames, strips patched at
  the end; the tile's _flat cache is skipped while fading) + copies asked for right after each cover prefetch and
  PREFETCH_QUIET_MS after launch (not during the open animation). Timers use the context form (window closed -> gone).
  (e) owner: "the little cover resize will happen on EVERY launch?" -> DISK CACHE: each copy also saved as a small PNG
  in %APPDATA%\IkemenReader\mosaics (name = sha1 of cover file name + mtime + crop + size; atomic write; oldest go past
  MINI_FILES_KEPT 2000, tidied after each job). CoverCache.mini() reads a kept copy the first time it's wanted (~0.34 ms,
  file existence checked first - a missing file via QImage costs 0.75 ms; never during a glide strip (no_decode)), no
  fade. The grid only knows its final cover size once shown, so this can't happen in prepare_first_screen. make_minis
  also checks disk before making. Checked live: launch 1 saved 56 copies; launch 2 captured 0.2 s after the window
  appeared (before any background job) already showed the fitted copies.
  (f) UNDONE the fit (owner: it "messes up the crops"): copies show the whole cover as cropped again, squeezed ~4 %
  into the square as always (owner agreed: nobody noticed the squeeze; matching the square's shape instead would make
  the row gap ~19 px vs 8 px). Copy file names now include CoverCache.MINI_RECIPE + MINI_SHARPEN, so a change to how
  copies are made never reuses old files (bump MINI_RECIPE). Today's 56 trimmed files deleted; live capture matches
  the morning's framing.
- Still open (owner: "circle back on 2"): "No Results Found" / folder bar text over a background picture.
- Folder bar "‹ Library" arrow misaligned (owner, 2026-10-28): the font's ‹ (U+2039, Hiragino Maru Gothic) is centred
  on the lowercase x-height, ~2 px (11pt) below the capitals / kana. Now BackButton draws the arrow (drop-down-style
  1.6 px rounded stroke, centred on capHeight, muted / text on hover like the style sheet); i18n folder.back is just
  "Library" / "ライブラリ"; QSS padding-left 6 + ARROW_ROOM (14). Not committed.
- Owner, same day, on "No Results Found" / empty library + folder bar over pictures: LEAVE THEM (boxes look clunky,
  not minimalist). The message's 70 % fade is DELIBERATE (owner: "aesthetically good... very minimalist") - keep it;
  don't re-propose dropping it. Light 2.5:1 / Dark 3.1:1 (large text); never critical (empty library / a search the
  owner just typed). Compared on a page (artifact "Light Secondary Text"): Light grey #505050 -> message 2.7 (NOT 3.0
  as first estimated), #474747 -> 3.0 but secondary text too close to main text, fade 85 % -> 3.1. Owner: LEAVE IT
  (#595959, 70 %). Picture-aware warning in Library Background: offered, not wanted for now.
- "No Results Found" flashed "No Games on This Device" when backspacing a search (owner, 2026-10-29): a typed change
  waits SEARCH_PAUSE_MS before the grid is refilled, but _no_results_target picked its words from the NEW search text
  every frame (empty text + This Device view -> grid.empty_here). Now the words are kept while _search_pause is active.
  Test DeviceFilter.test_backspacing_a_search_keeps_its_words (fails without the fix: 'grid.empty_here').

## Stuck closing copy + safeguards (2.0.8, 2026-10-29, owner)
- Laptop, updating 2.0.6/7 -> 2.0.7: Restart Now closed the window but the process never ended (cause unknown; nothing
  logged). It held the single-instance lock, so the update helper waited its 120 s and every later start handed over
  to a copy that never answered, then quit silently. Ending it in Task Manager fixed it; the update had gone through.
- Fixes: exit_watchdog (EXIT_GUARD_S 20 s from the start of closeEvent, called off while the "game is running" question
  is open; writes every thread's stack to exit.log, then os._exit - armed only by main(), never in tests); the update
  helper waits WAIT_FOR_CLOSE_S 30 s then Stop-Process, only if that pid's start time matches (no pid reuse); Restart
  Now's helper is written first but STARTED in closeEvent (a refused close used to leave it waiting -> would now end
  the program mid-sync); a start that finds the lock held and no answer within 8 s asks "Ikemen Reader Isn't
  Responding" Cancel | End It and Open (take_over_from_stuck_copy; closes itself if the stuck copy ends).
- Owner-approved extras: broken update undone (helper restarts with IKEMEN_UPDATE_STARTED -> new version writes
  update\started-ok via updater.confirm_started 1.5 s after showing / after a hand-over; exits without it -> new files
  to update\failed, previous back, old exe started; while it's still starting nothing happens, up to 10 min);
  settings.backup.json written with every settings save and used when settings.json is gone/damaged; note_crashes():
  faulthandler -> crash.log from the first moment + errors escaping main() -> error.log.
- These protect updates FROM 2.0.8 on: 2.0.7 -> 2.0.8 still runs 2.0.7's helper.
- Found on the BUILT exe (froze the running copy with psutil.suspend, started a second): no message at all - Windows
  accepts a named-pipe connection for a frozen process whose QLocalServer is still listening, so waitForConnected alone
  counted as "handed over" (very likely the laptop's exact case). Now the running copy replies b"shown" and only that
  reply counts (2 s); closeEvent closes the listener at accept. Re-checked on the built exe: message after 12 s,
  Cancel quits the new copy, frozen one untouched; launchcheck 10/10. Test AuditFixes.test_frozen_copy_does_not_count_as_answering.

## Luna: first launch adds the game + steady Luna note (2026-10-31, owner)
- Ticking Launch With Luna in the game window made the path boxes below jump: game.luna_note (2 wrapped lines) was
  shown/hidden, pushing the layout and refitting the window. Now it keeps its space when hidden (retainSizeWhenHidden).
- First launch of a game LunaTranslator doesn't know: launch_plan now checks "Luna open" FIRST, then
  luna.add_game() writes the game into userconfig\savegamedata_*.json exactly like Luna's own add (read from Luna
  5.3.1 source: uid "<time.time()>_<uuid4>", getdefaultsavehook fields + createtime, uid inserted first in list [0];
  Luna fills other defaults on load; written compact, ensure_ascii=False, tmp + replace). Only while Luna is closed
  (an open Luna rewrites the file on exit). Backup beside it: <file>.ikemen.bak (doesn't match savegamedata_*.json).
  Title = our library title. No/unknown-format list -> old "drag the .exe into Luna once" message.
  Not yet tried with the real Luna (owner to test on a new game).
- Same kind of jolt fixed in 4 more places (owner: "fix all four", keep spacing + symmetry): keep_place() + SteadyHint
  (a wrapped hint holding the room of its longest text; hasHeightForWidth forced True - Qt says False while the text is
  empty, so the room was dropped). (1) VNDB suggestion banner: room kept from the start only when adding with the VNDB
  lookup running (_keep_banner_room, measured with the cover icon). (2) "Suggested: ..." save hint: SteadyHint, spans
  under Browse too (Japanese wrapped to 3 lines for one character; now 2 like the Luna note, gaps match). (3) Custom
  Theme low-contrast warning: room for a warning naming the 3 longest places (all 7 = 4 empty lines). (4) Cover zoom
  slider / Remove Cover: greyed (disabled), not hidden - a hole between buttons looked broken; QSlider :disabled style
  added. Checked off-screen with the real fonts (EN + JA): nothing moves. Left as is on purpose: Solo Device rows,
  Library Background sliders, language switch.

## 3.0.0 (2026-11-11, owner)
- Eight saved themes made for the owner by writing themes.json directly (themes.add; backups in
  ..\save-backups\themes.json.before-*): Creme, Pastel Blue, Pastel Green, Lavender, Mocha, Burgundy, Fuchsia, Chrome (owner renamed /
  added pictures to several). Contrast checked against the editor's warning pairs before adding.
- Saved Themes: drag to rearrange (ThemeGrid: press + startDragDistance -> lifted card x1.04 + shadow follows the mouse,
  dashed slot, others glide 0.18 s, edge-scroll, Esc cancels via EscWatcher, the + never moves). Order = "order" per
  theme entry (older versions keep it when rewriting the list); unplaced themes after, by saved_at; themes.reorder.
- Same name on Save Current Theme -> "Replace Theme?" Cancel | Keep Both | Replace (themes.replace: keeps name, place,
  saved_at; new picture file name, old one removed only after the list points at the new one). Asked from
  NameDialog(check=...) WHILE the name box is open: opened the moment it closed, the pop-up showed WHITE (whole window)
  for a frame - the cloak-until-painted trick (PopupsToFront) didn't cover a window closing at the same instant.
  Cancel returns to the name box. Name box centred over the cards (scroll bar room made it look off-centre); the
  Replace pop-up centred on the theme window (message(over=...)): centred on the name box it looked "stilted" (owner).
- Library Background opacity jitter: the slider used the soft live copy and swapped to the sharp one after each 150 ms
  pause (+ framed a hair apart) -> opacity now always sharp (~1.2 ms a step); live copy uses toAlignedRect like sharp.
- Background / cover pickers open where the last picture came from (pick_picture,
  %APPDATA%\IkemenReader\last_folders.json, per device; shared by both pickers). Other pickers unchanged (offered).
- Cover size slider: kept in the idea pile with a plan (see Ideas). Laptop grid: columns follow window width (~188 px
  each), covers stretch to fill - I wrongly said the laptop screen was 1200x833 (that's the window); asked the owner
  what they see there (no answer yet).


## Session 2026-12-03 (owner's list; uncommitted)
- Refresh button (assets/Refresh.png, owner's icon): RefreshButton(TrashButton) right of the trash (owner moved it there), same size + gaps
  (Edit 18 | bookmark 2 | trash 2 | refresh; icon centres 54 px apart, measured). Both Devices only: hidden with its gap
  on My Device (_show_refresh, in both mode-switch spots). Click = refresh_soon + _check_sync (not quiet: "Syncing") +
  update check (if not asked yet); conflicts offered again. Arrows turn round their middle (CENTRE_PIVOT) while the check
  runs, finish the turn they're on (at least one) and rest upright; stopped from _update_sync_label (_refresh_done,
  waits for a _recheck). Nothing new -> status "Everything Is Up to Date". Checked on screen.
- Closing (owner: "closes never clean", "force close prompt so often"): measured first close 4-12 s after start = 8.2 s
  (closeEvent waited for the start-up save check up to 5 s + main 3 s more) - a start in that time waited 8 s for an
  answer, then asked "Isn't Responding". exit.log 2026-11-13: window thread in Qt code with no Python frame = Python's
  own teardown hanging after main(). Fixes: StatusChecker.stop() (finishes the game it's on, skips the rest); the window
  hides at once in closeEvent; the instance listener closes at once and closing.txt (pid) is written - a new start
  sees it (closing_copy_running) and waits silently for that copy (wait_for_closing_copy, <= EXIT_GUARD_S + 5) instead of
  asking; main() ends with end_now() = atexit funcs + flush + os._exit (skips the teardown that hung). Measured: close
  4 s after start 0.7 s, normally 0.2 s; close + instant reopen opened with no prompt. One copy open a few minutes took
  5.1 s (a background check mid-game, likely) - unseen now.
- Closed-game detection: left as is (game's pids watched ~7x/s, 2 s grace for launcher hand-overs). Possible later: a
  per-process wait (WaitForMultipleObjects) - gains < 0.15 s only.
- Sync light centring: drawn concentric at every sub-pixel offset (measured < 0.005 px) and on a real screenshot (dark
  theme + background, 4 lights x10 zoom): centred. Not reproduced; ask the owner for the place/state if seen again.
- Cloud audit: games (incl. notes, status, per-device paths/playtime), artwork, saves (+ registry), folders, order, views,
  themes, devices, discord, device_settings all in the cloud. Gap fixed: the OTHER device's views/<slot>.json is now in
  change_signature, so its rearranging shows live in the Other Device view (own file left out: own writes).
- "This Is" hint: + "Choose My Device to use Ikemen Reader on this computer only, without syncing." (EN + JA).
- Guide: refresh button line (dual-only, EN + JA).
- Sturdiness audit (owner: "do the full sturdiness check"), read: sync_engine, regsync, updater, launcher.play, library
  writes, notes saving. Fixed:
  * Cloud folder missing (Google Drive stall, 2026-10-20 kind): a write rebuilt "VNSaves" from scratch (Drive keeps two
    folders of one name) and a sync saw an empty cloud -> uploaded over the other device's newer saves. Now
    sync_engine.CloudMissing: SyncEngine._need_cloud refuses a game this device synced before (first setups still make
    the folder); Library.strict (MainWindow + vn.py; tests leave it off) refuses every library write (Library._write,
    covers); themes add / list writes and devsync publish call need_cloud.
  * Time read lost when record_session failed as the game closed (except OSError: pass): now kept locally
    (library.keep_session -> %APPDATA%\IkemenReader\pending_sessions.json) and added by apply_pending_sessions after every
    save check (MainWindow._apply_pending; never moves "last read" back; dropped only when the cloud answers and the game
    file is really gone - a first version dropped them all while the cloud was missing: caught by the new test).
  * Notes that failed to save were lost (box already closed): kept in unsaved_notes.json (keep_notes), message
    notes.kept, written by apply_unsaved_notes, and the notes box shows the kept copy meanwhile; same on exit flush.
  * Duplicate game file "G (1).json" sorted BEFORE "G.json" and won in list_games (shown copy != the file edits go to):
    the game's own file now wins.
  * Logs (*.log in the app folder) trimmed to their newest 256 KB once past 512 KB, at start (trim_logs).
  Checked, fine: regsync (HKCU safe area, validated before touching, backed up), updater (SHA-256, zip-slip refused,
  rollback), sync_engine backups / atomic writes / conflicts, settings backup.
  Not changed: registry import deletes then writes the key (a failure mid-way leaves it partial; the pull's backup
  restores it) - fine as is.
- Tests: test_features.Sturdiness20261203 (10 tests: refresh button, checker stop, cloud missing, strict library,
  kept time read, kept notes, duplicate file, other device's view, log trim, closing marker).
- Wrapper launchers (owner: BLACK SHEEP TOWN "doesn't detect the close"; "odd use case scenarios ... not a problem"):
  its exe is BST-Sync\Play BST.exe (owner's own wrapper, 6 KB) -> "Play BST (with text hook).bat" -> `start`s
  LunaTranslator (if not open), ..\Bst.exe and a Frida text extractor (bst-sync\.venv python, closes with the game).
  Luna joined the session's family (child of the .bat) and never closes -> the session never ended (+ its time counted).
  Fix: launcher.HELPER_PREFIXES / _is_helper - outside tools (Luna / LunaHost / LunaHook, Textractor, Anki, Magpie,
  console hosts, Discord, Steam, Explorer, LE, Meikipop, Ikemen Reader) aren't followed when a launcher starts them, nor
  anything they start; Settings' Luna / LE / Anki folders never count (helper_dirs from play()). By name only for
  launcher-started programs: a game named like a tool still counts in its own folder. Tests: WrapperLaunchers (3).
  Not done (rare): a wrapper in its own subfolder makes already_running / the download guard look only there (game
  started outside Ikemen Reader then Read: not noticed as open). Idea if needed: remember the folder of the session's
  main window process locally per game.
- BLACK SHEEP TOWN, round 2 (owner: "Doesn't detect it"; then "do all of this yourself"). The owner's 22:36 session
  ended after 37 s while the game ran on (saves at 22:45). Recorded real launches (scratch bstrec*.py): Play BST.exe =
  .NET wrapper: runs the .bat through a hidden cmd (stdin/out redirected), then waits by name for Bst/BstPlayer. The cmd
  lives ~0.3 s; a busy moment between two looks and it was never seen -> Bst.exe's parent unknown -> not linked to the
  launch (seen once in a recording: family stayed {wrapper}). Fix: launcher.LaunchJob - each launch (track_root) starts
  its program SUSPENDED, puts it in a Windows job (BREAKAWAY_OK, no kill-on-close), resumes it (NtResumeProcess,
  psutil fallback: never left paused); job members join the family each look (minus tools and what tools started).
  Admin launches (prompt) and Luna launches: no job, as before. Test LaunchJobs (fails with the job switched off).
- The wrapper also stays ~100 s after the game closes. LINGER_S (5 s) / _lingering: once every window of the launch has
  been gone 5 s, nothing new joined, and what's left is windowless and not started by anything that had a window ->
  session over, time read cut where the last window went. Frida's helper (%TEMP%\frida-*\idund.exe, lingers ~30 s)
  is a tool. Real runs: session ended 31.5 s after closing (before the Frida rule), then 5.8 s. Tests: LingeringLaunchers.
- Hand-overs through other programs (owner: "some launches can be routed through other programs"): HANDOVER_S 30 s -
  until a launch has shown a window, everything ending doesn't end the session at once: it waits up to 30 s for the
  game to come back (its folder or the job), e.g. a game restarting itself through Steam / DMM that first has to start.
  Normal 2 s grace once a window was seen. Stop pressed while waiting ends the wait. Only from the window (PlayWorker
  passes launcher.HANDOVER_S; play()/run() default 0, so tests keep their quick graces). Tests: HandOvers (2).
  Routing already covered: job (wrapper / .bat / loader chains), the game's folder (relaunches through a platform),
  Luna / LE, admin prompt; platforms themselves (Steam, Discord...) are tools, never the game.
- Flaky test fixed: SaveFolderSuggestionsInTheWindow.test_game_window_and_read_button failed 1 in 3-4 runs, also on the
  last commit (checked in a temporary worktree): the window's first background check, started as it opens, filled the
  save folder in before the test switched guessing off. certain_saves now patched before the window exists (5/5).
- Final full run before the hand-over rule: 343 tests, 342 OK + that flaky one.
- In-game exit tested for real (owner: "Test it with an in-game exit yourself"): BST title screen Exit -> ゲームを終了しますか？
  はい at 23:18:57; Bst.exe gone 23:18:58, session ended 23:19:03 (5 s, the linger rule; wrapper Play BST.exe still
  waiting), 73.7 s read for a 74 s run. Window title "Bst" isn't usable, so no title change (as before).
- Review pass after the hand-over rule: the linger rule now needs "nothing joined after the last window went"
  (newest_join < last_window) instead of "nothing new for 5 s": a VN restarting itself (some do after a display setting)
  with a slow new window kept the session only 5 s before. Test added to LingeringLaunchers. One joined line tidied.
- Final full run on the final code (2026-12-03 23:31): 345 tests, all OK (~8.4 min, app open).

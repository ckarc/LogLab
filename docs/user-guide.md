<!-- SPDX-FileCopyrightText: 2026 LabLog contributors -->
<!-- SPDX-License-Identifier: AGPL-3.0-only -->

# LabLog beta user guide

Welcome, and thank you for trying LabLog. LabLog is an amateur radio logger
that runs in your web browser. One LabLog server keeps the log for a whole
station or club, so several operators at several workstations log into the
same log at the same time. It also works with no internet at all.

This is a **first-round beta**. Most things work, some are rough, and a few
are not built yet. The section [What's not finished](#whats-not-finished)
lists what we know about. Please tell us about anything else.

Every time in LabLog is **UTC**.

## Getting in

brian (K9KSU) sets you up. He adds your email address to the list of
testers, makes you an account under **your own callsign**, and sends you a
**PIN** privately. Keep the PIN to yourself. There is nothing to install, so
a computer, tablet or phone all work.

1. Open **https://lablog.w0cy.com** in your browser.
2. A Cloudflare page asks for your email address. Type the address you gave
   brian. Cloudflare emails you a one-time code; type it in. Only the
   addresses brian listed get past this step.
3. You now see LabLog's own **Sign in**. Type your **callsign**, your
   **PIN**, and a **station** name. The station name says which position you
   are logging from; type `home`.
4. Click **Sign in**.

Your account can log and look things up. It can't run radios or change the
server's settings; those are for administrators.

![Sign in](images/guide/signin.webp)

**Please log in a practice operation** (see [Operations](#operations-and-overlays)).
Practice QSOs never go to LoTW or QRZ.com, and they can be wiped after the
beta.

To leave, open **Menu** and click **Sign out** at the bottom.

### On the FieldLab network

In FieldLab, open LabLog at **https://log.fieldlab.w0cy.com** on every
computer, tablet and phone, and bookmark it. It works with no internet, and
once a browser has opened it, the page can be opened or reloaded even while
the server is down. An address starting with `http://10.73.10.10` works too,
but not while the server is down.

## The page

The top bar shows LabLog, who you are and where (like `K9KSU at home`), and
**Menu**. Everything else is a set of boxes: New QSO, Station profile, Log,
maps, Operation stats and On air.

![The LabLog page during a practice Field Day](images/guide/workspace.webp)

### Menu

**Menu** opens a short list of headings. Click one to open it:

- **Operation**: which operation you are logging in, Quick start, and
  setting one up, changing it or ending it.
- **Log files**: importing an ADIF file, and exporting the log (PDF, ADIF,
  Cabrillo).
- **My accounts**: your own QRZ.com lookup and logbook, and LoTW.
- **Look and layout**: Auto, Light or Dark; unlocking the boxes to move
  them; choosing which boxes show.
- **Lookup lists**: the US and Canada call lists and the POTA park list
  LabLog keeps, so lookups work with no internet.
- **Radios and stations** and **Club admin**: only administrators see these.

A closed heading shows what is set under it, or what it holds. At the
bottom are **About LabLog** (the version, the license and source, and where
LabLog's data comes from), **Secure address** on computers that can use it,
and **Sign out**.

![The Menu](images/guide/menu.webp)

### Arranging the boxes

The layout is yours. It is saved with your callsign, so it follows you to
any computer you sign in on. LabLog keeps one for each kind of operation: the
next Winter Field Day opens the way you left the last one. The first time you
use a kind of operation, the page stays the way you had it most recently.

1. Open **Menu > Look and layout** and click **🔓 Unlock to move
   boxes**.
2. Each box now has a bar with a **⠿ handle**. Drag a box by it. Let go on
   the centre line for full width, or left or right of it for that side.
3. The width list on each bar sets a box to ¼, ⅓, ½, ⅔ or Full.
4. **Size** makes what is inside a box smaller or larger without changing its
   width. The **100%** button puts it back.
5. **Hide** takes a box off the page.
6. Click **🔒 Lock** when you're done. **Reset to default** starts over.

![Unlocked: every box has a handle, a width and a Size slider](images/guide/unlocked.webp)

While unlocked, the bar at the top lists every box with a tick, so you can
hide and show them there too. When locked, open **Menu > Look and
layout > Choose which boxes show**.

### Boxes that fold

The Station profile, Log, Operation stats and On air can grow long, so they
keep a short part in view with a thin bar under it.

- Click the bar (or tap it on a tablet) to open the rest **over** the page.
  Nothing else on the page moves. It fades away when the pointer leaves.
- While it is open, the **🔓** on the bar locks it open in place, taking its
  room on the page. Click **🔒** to let it fold again. LabLog remembers this
  for you.
- With **Auto expand** ticked (on the box's bar while unlocked), a box opens
  by itself when your pointer rests in it. It starts off for the Log.

![Operation stats open over the page](images/guide/stats.webp)

### Pop-outs

The **⧉** at the top right of a box opens it in a window of its own, to drag
onto a second screen. The main page then says the box is in its own window,
with **Bring it back**.

You can have several maps out at once, such as Sections on one screen and
World on another. Pop out the Map, then click **⧉** in its window, or **Open
another map** on the main page. Each window keeps the map you pick in it.
LabLog keeps up to four windows going beside the main page.

## Logging a QSO

The **New QSO** box is where you type.

1. Type the **Call**. Zeros show slashed (Ø) so they never look like the
   letter O.
2. **Tab** moves to the next box. In a contest the boxes follow the
   exchange, so Tab goes where you need to be next.
3. Date and time fill in for you and keep up with the clock, so the QSO is
   stamped with the moment you store it, in UTC. To log a QSO made earlier,
   type its time, like `1805`; then it stays as typed. **Now** puts it back
   to the clock.
   **Space** after the call fills in the usual signal reports, 599 on CW,
   RTTY and PSK and 59 on phone, and moves on: to the first exchange box in
   a contest, or to RST sent otherwise. In a report box, Space fills it if
   it's empty and goes to the next box. A report you typed is kept.
   **No radio connected?** Type the frequency, band or mode in the **Call**
   box and press Enter, Space or Tab: `14250` or `14.250`, `40m` or just
   `40`, `CW` or `SSB`. The boxes change, the Call box empties for the next
   call, and nothing is stored. The next QSO starts on the same frequency,
   band and mode as the last one from this computer, even after a reload; a
   frequency carried over says **last QSO**. This sets what LabLog logs; it
   doesn't tune a radio.
4. Press **Enter** or click **Store QSO**. In a contest, **Tab** out of the
   last exchange box (Section in Field Day and Winter Field Day) stores the
   QSO too. **Shift+Tab** goes back without storing.
   A date box is one Tab stop: Tab leaves it at once, and typing the date
   or using its calendar still works.

The QSO is in the log the moment the server saves it. There is no
"saved!" message; it simply appears at the top of the Log and the form
clears for the next one.

- **Clear**, or **Esc**, throws away a half-typed QSO and starts over.
  Nothing is logged.
- If the server can't be reached, a **Not logged yet** panel appears in the
  corner. Your browser keeps those QSOs and sends them by itself when it
  can; **Send now** tries straight away. Nothing is lost and nothing is
  logged twice. Don't clear the browser's data while QSOs are waiting there.
- While the server can't be reached, the Log and the dupe warning go on
  working from a copy of the current operation's log that your browser keeps
  by itself (with no operation, the latest 100 QSOs and any not yet uploaded
  to QRZ or LoTW); both say so. QSOs other stations log meanwhile aren't in it
  until the server is back. You can't edit a QSO until then either.
- In a contest, a **dupe** shows a warning under the form. It is a warning:
  you can still store the QSO.

### A station you've worked before

In a contest, once you leave the Call box LabLog looks for what that station
sent before: first in this operation, by any operator, then in the same contest
in earlier years. A section, state, zone or check can also come from another
contest. Signal reports and serial numbers are never filled in.

What it finds is **not what you heard**, so it shows in slanted text with a
dashed outline, and a line under the form says which QSO it is from.

- If it's right, just go on: **Tab** or **Enter** in the box confirms it.
- If it's wrong, type over it.
- A QSO isn't stored while a value is still unconfirmed. Enter takes you to
  the next one. With a mouse or a finger, a second press of **Store QSO**
  confirms them all.

### Fixing your last QSO

You can go back and fix a QSO without leaving the New QSO box or touching the
mouse.

1. Press **Page Up** or **Ctrl+Q** (or click **◀** in the box's title). Your
   last QSO opens in the same place, and the box changes colour and says
   **Editing** with its call, time and how far back it is. In a contest the
   cursor is in the first exchange box; **Shift+Tab** goes back to the call.
2. Press it again to go further back, up to 100 QSOs. **Page Down** (or
   **▶**) comes forward again, and past the newest is New QSO.
3. Change what's wrong and press **Enter**. The change is saved as a new
   version, and you're back in New QSO. **Esc** goes back without saving.

- The arrows step through **your own** QSOs, in the operation you're in.
- A contact you had half typed is still there when you come back, with its
  serial number.
- If you've changed something, the arrows wait until you press Enter or Esc.
- **Firefox on Linux** closes on Ctrl+Q, so use Page Up there. To turn that
  key off in Firefox, open `about:config`, find
  `browser.quitShortcut.disabled` and set it to true.

If you close the page with a contact half typed, or a change not saved, your
browser asks first.

### Country and zones

As you type a call, a line under it shows its country, CQ zone and ITU zone,
like "Federal Republic of Germany · CQ 14 · ITU 28 · from the call". LabLog
works them out itself, with no internet, and adds them to the QSO when you
store it, whether you typed it or a program such as WSJT-X sent it.

- For US and Canadian calls it uses the state on the QSO or the license, not
  just the number in the call: K9KSU is in Kansas, so ITU zone 7, not 8. A
  zone it can't be sure of is left empty.
- They are worked out, not heard, and LabLog always says so: they are in
  slanted grey text in the Log and in a QSO's details. Type over one and it
  becomes yours. Fix a wrong call and they are worked out again.
- In **CQ WW and IARU HF** the zone is what the other station sends you.
  There LabLog never logs its own guess: it offers the zone in its box as not
  heard yet, and you confirm it or type what you heard.
- QSOs already in the log, and QSOs from an imported file, are left as they are.

The country list is Jim Reisert AD1C's Country Files
(country-files.com). It comes with LabLog and is renewed with LabLog updates.

## Station profile

As you type a call, the **Station profile** box shows who it is:

- the name, QTH and other facts, from LabLog's own copy of the FCC and
  Canadian license lists first (these work with no internet), then from
  QRZ.com if you have set up a QRZ lookup;
- the operator's QRZ photo, and a **Biography** button that opens their QRZ
  biography in a large window;
- the **distance and heading** to them, worked out from the two grid
  squares (it says "from grid squares"). Click the distance to switch
  between miles and kilometres. Your own grid comes from your LoTW station
  location, or else from your own QRZ listing;
- every earlier QSO you have with that call.

Boxes you left empty in New QSO (name, QTH, state, grid) fill in from the
lookup. What you type always wins.

![Station profile for W1AW](images/guide/profile.webp)

## The Log

The Log shows ten QSOs and scrolls inside its box. A QSO logged, edited or
deleted at any workstation shows in everyone's Log, maps and Operation stats
within a second or two, with no need to reload.

- **My QSOs / Club QSOs**: slide the switch to see every operator's QSOs in
  this operation, not only yours. In an operation the Log shows only that
  operation's QSOs; logging everyday, it shows every QSO.
- The **magnifier** opens **Find a call**, which lists the QSOs with
  the whole call you type, and **Show
  deleted**, which shows QSOs that were deleted. Click it again, or press
  Esc, to put them away and see the whole list.
- **Columns** chooses which columns show (any ADIF field), and you can drag
  column headings to reorder them. Click a heading to sort.
- The **✎ pencil** at the end of a row opens that QSO.

![The Log during a practice Field Day](images/guide/log.webp)

### Changing or deleting a QSO

The pencil opens the QSO over the page. Change any field, add a note saying
why, and click **Save as new version**. **Delete** and **Restore** are
there too. **Fields** chooses which fields the window shows.

LabLog never throws away a real QSO. Every change is a new version, and
**History** shows each version: who changed it, when, and what changed. A
deleted QSO can always be restored.

![A QSO opened from the pencil](images/guide/detail.webp)

### Importing an ADIF file

**Menu > Log files > Import an ADIF file** brings in another program's log,
such as WSJT-X's `wsjtx_log.adi`. A QSO LabLog already has (same call, band
and mode in the same UTC minute) is left alone, so you can import the same
file again later and only the new QSOs come in. Every field in the file is
kept as it is.

While you are in an operation you choose whether the file's QSOs go into the
operation (only those made during its hours) or into the log with no
operation.

![Import an ADIF file](images/guide/import.webp)

### Exporting the log

**Menu > Log files > Export the log** saves a file on your computer. Pick an
operation (ended ones are there too, and under **Ended operations**), your
own QSOs, or the whole log.

- **ADIF** (.adi) holds every field of every QSO, for another logging
  program or as your own copy. Tick **Only the QSOs I made** to take home
  just yours after a club event.
- **PDF: the stats** is a report to print or share. It has the totals and
  score, QSOs per hour, bands and modes, and a map of the sections, zones or
  places worked. With more than one operator, a page of friendly competition
  shows a leaderboard, how the lead changed, who was on when, and awards such
  as the best hour, the longest run and the most new sections. On your own,
  you get your personal bests instead.
- **PDF: the log** lists every QSO in order, and marks the ones that don't
  count and why. Both PDFs are made on your own LabLog, with no internet.
- **Cabrillo** (.log) is the file a contest takes as your entry, so it is
  offered only for a contest operation. LabLog writes the exchange from the
  log and asks for the rest, like your power. Winter Field Day's score is
  filled in; for other contests type yours, or leave it empty.

LabLog never sends the file anywhere. **Where to send it** opens the
contest's own page. (ARRL takes the Field Day file in place of a dupe sheet;
the entry itself is the summary you fill in there.)

After a Cabrillo file is made, or with **Check only**, LabLog lists the QSOs
that need a look. A QSO that is missing part of its exchange, or was made
outside the contest's hours, bands or modes, is marked in the file so the
contest skips it. Click its call to put it right, then export again. Dupes
stay in, as contests ask.

## Operations and overlays

An **operation** is one event or one way of logging: Field Day under a club
call, a weekend of Sweepstakes, or just everyday logging. An **overlay** is
the set of rules and the layout an operation uses. These overlays come with
LabLog:

| Overlay | What it sets up |
| --- | --- |
| Everyday logging | General logging, a world map with paths to your latest QSOs, no dupe check |
| ARRL Field Day | Class and section exchange, dupe check, section map, Field Day points |
| Winter Field Day | The same for WFD |
| ARRL Sweepstakes CW, Phone | The Sweepstakes exchange with serial numbers, dupe check, section map |
| ARRL 10 Meter Contest | State or province, or a serial number from DX stations; dupe check per mode |
| ARRL RTTY Roundup | The same exchange, RTTY only; dupe check per band |
| CQ WW DX CW, SSB | CQ zone exchange, dupe check, CQ zone map |
| IARU HF World Championship | ITU zone exchange, dupe check, ITU zone map |

With no operation picked, you log everyday QSOs as your own call.

### Quick start

**Quick start** opens after you sign in when you are not already in an
operation. It asks where you want to log:

- **Join an operation**: every operation that is set up is listed, with the
  ones on now first. Click one and you are in it. If it has a GOTA station,
  Quick start asks which station you are sitting at.
- **Start an operation** (administrators): five short steps, one question at
  a time: the event, its hours, its name and station call, what you send and
  the bands and modes, then a last look before it starts. Everyone else can
  start one under their own call, for a park, a contest or practice.
- **Everyday logging**: no operation, just your own call.

It ends by showing the call you are logging as, what you send, and how to log
a QSO. Untick **Show this when I sign in** to stop it opening by itself; it
stays at **Menu > Operation > Quick start**.

![Quick start](images/guide/quickstart.webp)

### Serial numbers

In a contest that numbers its QSOs, New QSO shows **Send** and the number to
send, before you start the contact. The Engine hands out every number, so two
positions never get the same one. The QSO is stored with exactly the number
shown, and the next number appears.

- **Esc after typing a call** retires the number, because it may have gone
  out on the air. It is never handed out again, so it stays a gap. Esc on an
  empty form keeps the number.
- **No serial: Engine unreachable** means this position can't get a number.
  A number already shown still goes with the QSO you are making.
- Deleting a QSO leaves its number as a gap; nothing is renumbered.
- In the 10 Meter contest and the RTTY Roundup, only DX stations send a
  serial number. When setting up the operation, pick where your station is.
  The **State or serial** box takes either: `KS` is logged as a state, `123`
  as the other station's serial number.

### Setting up a practice operation

Quick start walks you through this. To do it all on one form instead:

1. **Menu > Operation > Set up an operation**.
2. Pick the **Overlay**, give it a **Name**, and use your own callsign as the
   **Station call**.
3. For a contest overlay, fill in what you send: for Field Day, your class
   (like `1D`) and section (like `KS`).
4. Give it UTC start and end times if you like. QSOs outside its hours are
   refused, so for testing, give it plenty of room.
5. **Tick Practice.** Practice QSOs never go to LoTW or QRZ.com. This can't
   be changed later.
6. **Save**. Pick it under **Log as** in the same Menu section.

The New QSO title then shows the operation's name, and the Log, maps and
stats show only that operation's QSOs. **Change or end this operation**
changes it or ends it. Once it has ended, it is listed under **Ended
operations** in the same Menu section, where you can change or archive it.

![Setting up an operation](images/guide/operation.webp)

## Operation stats

In an operation, **Operation stats** shows tiles for total QSOs, the last
hour, the current rate, the score, dupes and sections worked. Open its bar for
an hourly chart, bands and modes, and each operator's totals. Every
workstation sees the same numbers. The score tile is QSO points; for a
contest scored by objectives, like Winter Field Day, the **Objectives** box
shows the whole score.

With no operation picked (everyday logging), it shows your own stats instead:
your QSOs today, this week and this year (UTC; weeks start Monday), all
time, the US states and the countries you've worked. Open its bar for bands
and modes, the states (and, near the end, the ones you still need) and the
countries. States and countries come from each QSO's State, DXCC and Country
fields. Where LabLog worked the country out from the call, the box says for
how many QSOs; a QSO that names no country isn't counted.

If you don't see it, turn it on under **Menu > Look and layout >
Choose which boxes show**.

## Objectives

For a contest scored by objectives, like Winter Field Day, the **Objectives**
box shows the whole score: QSO points × (objective multipliers + 1). Each
objective shows its multiplier (OM) and its rule.

- **From the log:** three contacts on each of six bands, on each of twelve
  bands, and using more than one of Phone, CW and Digital. Nobody ticks these;
  the box shows how far along they are, like "5 of 6 bands with 3 QSOs, short:
  10m (2)". Dupes and satellite QSOs don't count toward a band.
- **Claimed:** everything else, like operating away from home. A claim belongs
  to the operation, so the whole team sees the same ticks. 100% alternative
  power also earns the station equipment objective.
- **Locked:** the claims start locked. An administrator, or the operator whose
  own call the operation is under, presses **Unlock to change**; it opens on
  that screen only and locks again after two minutes. The Engine refuses
  anyone else's change.
- **Changes:** every change is kept with who made it and when. Open
  **Changes** to see them; while unlocked, **Undo** puts the latest change of
  an objective back.

If you don't see it, turn it on under **Menu > Look and layout >
Choose which boxes show**.

## On air

In an operation, **On air** lists who is on the air right now: operator,
station, band, mode and their last QSO. Two stations on the same band and
mode under the same call are marked, since Field Day allows one transmitter
per band and mode. Folded, it shows only your own row.

The band and mode shown are what each operator's New QSO box is set to, not
read from a radio (unless that station runs a Station Agent).

![On air during a practice Field Day](images/guide/onair.webp)

## Maps

Each overlay shows the maps its rules count:

- **Section map** (Field Day, Sweepstakes): ARRL and RAC sections worked in
  this operation, and a list of those still to work.
- **CQ zones** and **ITU zones**: the same, by zone.
- **World map** (Everyday): paths to your latest QSOs. Set how many with
  **Last N QSOs** (50 to start). A QSO needs a grid square to be drawn.

Tap a section, zone or path for details. Grab the map and drag to
move it. A two-finger pinch, Ctrl and the scroll wheel, or the **+** and
**−** buttons zoom it; a plain scroll moves the page as usual. **Whole map**
puts it all back. With a finger, drag sideways to grab the whole map (up and
down scrolls the page); zoomed in, drag any way.

![The Field Day section map](images/guide/map.webp)

## Demo mode

Administrators can turn on **Demo mode**. Pretend operators then log pretend
QSOs in a practice operation called **Demo Field Day**, so every box has
something in it. Pretend QSOs are shown in *italic* and marked "pretend",
appear under **Club QSOs**, never upload anywhere, and are erased when Demo
mode is turned off. If you see them, that's what they are.

## QRZ.com

Open **Menu > My accounts > QRZ.com lookup and logbook**. Both parts are
yours alone, and both are optional.

- **Callsign lookup**: your QRZ.com username and password. QRZ's lookup
  needs a QRZ XML subscription. Without one, US and Canadian calls still
  fill in from LabLog's own lists.
- **Your QRZ logbook**: your logbook's API key, from the logbook settings on
  QRZ.com. Each QSO you log from then on is copied to your QRZ logbook, and
  edits and deletes follow it. With no internet, QSOs wait and go out
  later; logging never waits for QRZ.

Please don't connect your QRZ logbook while you are testing with practice
QSOs you don't want there. (Practice QSOs are never sent, but everyday QSOs
are.)

## LoTW

Open **Menu > My accounts > LoTW**, or the **LoTW** link on the Log.
LabLog never sends QSOs to LoTW as you log. LoTW can't change or delete a
QSO once it has it, so LabLog sends **batches** that you check first:

1. Under **Callsign certificate**, pick your `.p12` file. In TrustedQSL,
   choose your certificate and *Save the callsign certificate* to make one.
2. Fill in **Station location**: grid, state and county (or province), and
   zones.
3. Optionally, under **LoTW website login**, save your LoTW username and
   password. That is only used to fetch confirmations.
4. **Prepare a batch**. Check the QSOs in it. Nothing has gone yet.
5. **Send this batch to LoTW**, or **Cancel batch**.

**Fetch confirmations** brings back what LoTW has confirmed. **Past
batches** shows exactly what went in each one.

![The LoTW window](images/guide/lotw.webp)

For the beta, we suggest you set up LoTW only if you want to try it with real
QSOs. Practice QSOs are never sent.

## WSJT-X

There are two ways to get WSJT-X QSOs into LabLog:

- **Import** WSJT-X's `wsjtx_log.adi` from **Menu > Log files > Import an
  ADIF file** whenever you like. Only new QSOs come in.
- **Live, through the Station Agent.** The Station Agent is a small LabLog
  program that runs on the computer with the radio. It reads the radio
  (frequency, band, mode) into New QSO and logs each QSO the moment you click
  **Log QSO** in WSJT-X. It has to be installed and approved by an
  administrator, so it's not part of the first beta round. If you want to
  try it, talk to brian.

## Reporting problems and ideas

Everything you notice helps, even small things. Send brian a note the way he
gave you, with:

1. what you were doing;
2. what you expected;
3. what happened instead;
4. the UTC time it happened, your callsign, and your browser (Chrome,
   Firefox, Safari, Edge) on what (Windows, Mac, iPad, phone);
5. a screenshot if you can.

Ideas and "this is confusing" are just as welcome as bugs.

## What's not finished

These are known. You don't need to report them, but tell us if one gets in
your way.

- **Scores**: Winter Field Day's objectives are counted (Objectives box).
  ARRL Field Day's power multiplier and bonus points are not.
- **Radios**: the Station Agent only reads radios; it never tunes or
  transmits. It has been tried with Hamlib radios; a real FlexRadio has not
  been tested yet. It's not part of this beta round.
- **Phones**: LabLog is laid out for a computer or tablet. A phone works but
  is cramped.
- The beta server is a test machine. Its log may be reset, so don't make
  it the only copy of real QSOs.
- Tablet taps for folding boxes are new and haven't had much use.

# Deskring guide

Everything in detail. To install it, see the [README](../README.md#install).

## Everyday use

1. The first start opens a setup: appearance, name, phone, notifications, passcode. It
   finds and pairs the phone itself, so Ubuntu's Bluetooth settings are not needed. On the
   phone, keep the Bluetooth settings open meanwhile, and allow contacts and call history.
2. Keep Deskring running. Closing its window leaves call alerts on; Quit, in
   the menu or the panel icon, turns them off. "Start at login" is in Preferences.
3. Only calls come to the computer. Android also offers it music and videos, as to any
   Bluetooth speaker; Deskring closes that channel when the phone connects, so they stay
   on the phone. Preferences > Play the phone's media here allows them.
4. If the computer is removed from the phone's Bluetooth list, Deskring says that the
   phone has to be paired again and does it from there. No reset is needed.
5. The computer's Bluetooth can get stuck on an earlier attempt to connect and refuse new
   ones, a known problem of BlueZ 5.85. If that lasts 30 seconds while the phone is not
   connected, Deskring ends that attempt and connects again.

Deskring opens on Home: your favorites, missed calls of the last week that nobody has
returned yet, and the newest messages and notifications. The check mark takes a missed call
off the list. Locking keeps your place: after unlocking, the same page is open and what you
were typing is still there. Quitting forgets it.

Click a letter beside the contacts, or drag along the letters, to jump to the names that start
with it.

Contacts with a photo on the phone show it, also in calls and messages. Alerts on the desktop
do not: GNOME saves those to disk.

Favorites are the contacts starred on the phone, plus or minus what you change in Deskring.
Those changes stay on this computer: over Bluetooth, contacts can only be read.
The first eight are also under Favorites in the panel icon's menu, to call them from there;
not while Deskring is locked.

Click the phone's name at the bottom of the sidebar, or Menu > Connection, to see how the
phone is connected and what was loaded from it.

Several phones can be paired, under Phones in that window; Deskring uses one at a time. "Use
another phone" pairs a new one, "Use" goes back to one that is paired already, and the bin
removes one. Changing the phone clears the contacts, calls, messages and notifications shown and
loads those of the other. Preferences, recordings and favorites changed in Deskring stay. Phone
notifications have to be set up once for each phone. When a phone that is not in use connects by
itself, Deskring ends its connection for calls, so they stay on that phone.

The phone's battery is shown next to its name. With phone notifications set up, that is the
exact level and whether the phone is charging. Without them it is a rough one, such as ~40%:
over Bluetooth, phones tell it in steps of 20. A connected phone only tells it when it changes,
so Deskring remembers it for up to an hour while closed. If it is not shown after a start, it
appears when it changes or the phone connects again.

The alarm clock next to a missed call, on Home and Calls, reminds you to call back. The
reminder goes away by itself once you have spoken; one that came due while Deskring was not
running is shown at its next start.

The bell at the top left turns on Do not disturb, for a while or until you turn it off;
Preferences can do so every day at set times. Nothing rings or pops up then, except for
favorites. Calls, messages and notifications are still listed, and a silenced call can be
answered from Ubuntu's notification list. The phone itself is not silenced.

Silent, at the bottom of the sidebar and in the panel icon's menu, turns off the sound only: a
call still opens its window and messages still show, without the ringtone and the message sound.
It stays on until you turn it off. The phone itself still rings.

Music and videos playing on this computer pause when a call rings or is started, and continue
after it. This works with players that Ubuntu's own media controls show, browsers included.

### During meetings

Preferences > During meetings turns on Silent or Do not disturb by itself while you are in a
meeting. It is off until you choose one.

- The meetings come from the computer's own calendar: in GNOME, add your account in Settings >
  Online Accounts and leave its Calendar on. Only their times are kept, in memory, never the
  titles.
- What counts is a meeting with other people. Turn off "Only with other people" to include time
  you blocked for yourself. All-day events, and those that are canceled, declined or shown as
  free, do not count.
- Deskring looks every 5 minutes, so a meeting added at the last moment can take that long.
- To hear calls anyway, turn Silent or Do not disturb off. That is for this meeting only.
  Meetings that follow each other without a break count as one.
- Your own choice stays: what was on before the meeting is still on afterwards.
- After the meeting, Deskring tells who called and was not called back.

It needs the calendar library ECal, which the packages install where the system offers it.
Without it, Preferences says so.

## Sound

The call window has a Speaker and a Microphone choice. They can be changed during a
call and are remembered on each computer. The buttons name what is in use; "This computer" is
what is built in, and "Your phone" means that the phone has kept the sound. "As in the sound
settings" is the speaker and the microphone chosen in the system. A Bluetooth microphone is left out, as it often breaks
up the call; one of the computer's own is used then. On first start, Deskring sets that one up
for WirePlumber too, for the first moment of a call.

The call window tells when the other person cannot hear you, as your microphone is muted or
its volume is zero, and when the phone has kept the sound of the call. Phones often do so for
calls that are started or answered on the phone itself: choose the computer under Audio or
Bluetooth on the phone's call screen.

Some Bluetooth chips cannot carry the phone and Bluetooth headphones together, and the call
breaks up. No chip tells so beforehand. Deskring warns in the call window when both share
one, asks after the first such call how it sounded, and from then on uses the computer's own
speakers if it broke up. The answer is saved with the headphones' name and address; see
Connection > Calls in headphones. A second Bluetooth adapter for the headphones may help.

The speakers' sound reaches the microphone, so the other person would hear themselves.
During calls Deskring runs PipeWire's echo canceller between the microphone and the call
(`deskring/audio/echo.py`). Preferences > Echo cancellation turns it off.

### How you sound

A microphone that is turned up too far reaches its limit. That distorts your voice and picks up
the whole room, so you sound far away. The call window warns when this happens for a few seconds
and offers to lower the microphone, which changes it for other apps too. Deskring never changes
its volume by itself. For this it listens to how loud the microphone is during a call; nothing of
it is kept.

Some headsets are too quiet even at their highest volume. The call window and the microphone test
then offer to boost them, by as much as your voice needs. The boost is kept for each microphone
and only used on calls through Deskring, not in other apps. The test can remove it again. It is a
part of echo cancellation, so it needs that turned on.

Preferences > Sounds > Test your microphone records you for 6 seconds, as others would hear you,
and plays it back. The recording stays in memory until the window is closed. The phone and its
network can still change the sound of a real call. The keys of a laptop are close to its
microphone, and lowering it does not hide them: mute it while typing, or use a headset.

### Ringtone and message sound

Preferences > Sounds has the sound of calls and of text messages, each with a button to listen.
"Choose a file…" takes your own: MP3, OGG, FLAC, WAV and whatever else the computer can play.
Deskring keeps a copy of its first 30 seconds for calls, or 10 for messages, so the original can
be moved or deleted. Silent and Do not disturb turn both sounds off, and during a call messages
arrive without one. Text messages have a sound when they come over Bluetooth
(Preferences > Text messages); other notifications of the phone have none.

## Phone notifications

Install KDE Connect on the phone and choose Connect phone in the Notifications tab.
Both must be on the same network (the phone's own hotspot counts). Deskring speaks
KDE Connect's protocol itself; the desktop KDE Connect or GSConnect is not needed and
must not run at the same time, since both use port 1716.

The link is encrypted. Deskring listens on the network only while the pairing window
is open or a phone is paired, and then talks to that phone's certificate alone.
Notifications are kept in memory only.

## Text messages

The Messages page shows the phone's newest SMS and sends new ones, over Bluetooth (MAP).
Allow message access for the computer in the phone's Bluetooth settings. Picture messages
are only listed, and chats of other apps are not included. Messages are kept in memory
only; opening a conversation, or "Mark all as read", marks them as read on the phone too.
Sending costs what the operator charges. Preferences > Text messages turns all of this off.

While a call rings, "Decline with a message" rejects it and texts one of your quick replies,
or opens the conversation to write your own. It also works while Deskring is locked, with
the quick replies only. Change them under Preferences > Quick replies.

## Recording calls

Off until you turn it on under Preferences > Call recording, after a warning about the law.

Press Record in the call window during a call; press it again to stop. It records the other
person and your microphone, shows a red "Recording" for as long as it runs, pauses while the
call is on hold and ends with the call. Nothing is recorded unless you press it. Rules on
recording calls differ by country, and many require telling the other person.

Play and delete recordings under Calls > Recorded. They are the only personal content
Deskring saves to disk: Ogg Opus files, some 15 MB an hour, each with the name and number
of the call, in ~/.local/share/deskring/recordings. Only your account can open them, but
they are not encrypted, and the passcode hides them in the app only.

## When a call has no sound

Make a call, end it, and choose "Save problem report…" in the menu. It shows the report first;
Save writes it to a file that you can send to whoever is helping you. Deskring sends nothing
by itself.

The report says for each of the last five calls whether the phone's sound came to this
computer, whether it was sound or only silence, which speaker and microphone it used, and
whether they were muted. It adds the versions of the system, the Bluetooth chip, the phone's
maker, and what the system logged about Bluetooth sound in the last day. Names, phone
numbers, messages and Bluetooth addresses are left out.

To tell sound from silence, Deskring measures how loud both sides of a call are until it has
heard some seconds of each. The sound itself is not kept, and the notes about the calls are
in memory only, until Deskring quits.

"About Deskring" in the menu shows the version that is running.

## Reset

Preferences > Reset Deskring removes the phone from this computer's Bluetooth, unpairs
KDE Connect, deletes all call recordings and clears the preferences, passcode and "Start at
login". The setup then starts again. Forget the computer in the phone's Bluetooth settings
too. What stays is the WirePlumber rule for the built-in microphone, which holds nothing
about the phone.

Preferences > Bluetooth can give the computer another Bluetooth name, such as Deskring. It
is the adapter's, so every Bluetooth device sees it, also while Deskring is not running.
The computer's own name stays. An empty name or a reset puts the earlier one back; do that
before removing Deskring.

## Security

Preferences > Security sets a passcode. The app then locks when unused, when its
window is closed and when the screen locks; incoming calls can still be answered.
Contacts, their photos and call history stay in memory and are never written to disk, except the name and
number kept with a call you record. Favorites come
from the contacts starred on the phone; for a star changed in Deskring, the last digits of
the number are saved, without the name. The same goes for a missed call marked as needing no
call back. A reminder to call back is saved with the name and number until it is due.

To show a card about supporting Deskring once, on Home, Deskring counts your calls of 30 seconds
or more and keeps the date of the first. Both stay on this computer and are deleted when you
answer the card.

When the phone disconnects, what it shared stays in Deskring until you quit. Two choices in
Preferences > Security change that:

- **Lock when the phone disconnects** locks Deskring once the phone has been gone for a minute.
  It needs a passcode.
- **Clear phone data after disconnecting** removes messages, contacts, call history, phone
  notifications and a text you had not sent yet, after the time you choose. They load again when
  the phone is back; until then a caller may show without a name. Settings, reminders, recordings
  and your changes to favorites stay. Notifications stay as long as the phone still reaches
  Deskring over Wi-Fi.

Both count the time the computer sleeps. The phone counts as gone when its Bluetooth connection
ends.

The passcode keeps out someone at your unlocked computer. It cannot stop someone who
can run programs or change files in your account, so lock the screen too. Forgot it?
Quit Deskring and delete ~/.config/deskring/passcode.json.

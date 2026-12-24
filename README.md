# Deskring

Answer, reject and make your Android phone's calls from Ubuntu, using the
computer's microphone and speakers. Nothing to install on the phone: it uses
Bluetooth hands-free, as a car kit does.

## Install

Download the .deb from the repository's Releases page, the one with `ubuntu24.04` in its name
for that version, then:

    sudo apt install ./deskring_VERSION_all.deb

On Ubuntu 24.04, restart the computer once after installing. Its PipeWire cannot dial or
answer yet, so the package brings oFono for that and has Bluetooth calls go through it, for
the whole computer: microphones of Bluetooth headsets may not work meanwhile. Removing the
package and restarting undoes it.

Install a newer .deb the same way to update; `sudo apt remove deskring` removes it.
Before 1.2.0 it was called PhoneDesk: installing Deskring replaces that, and the settings,
pairings and recordings move over at the first start.
Log out and back in once after the first start, so calls use the built-in microphone.

To run from the source instead, use `./deskring.sh`, or `./install.sh` to add that copy
to the app grid. It takes precedence over the package: `./install.sh --remove` undoes it.

## Use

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

Needs Ubuntu 26.04, for PipeWire's org.pipewire.Telephony service, or 24.04 with oFono
(`deskring/ofono.py`; `deskring/compat.py` fills in for its older GTK and libadwaita). The
panel icon needs Ubuntu's AppIndicators extension, which is on by default.

Deskring opens on Home: your favorites, missed calls of the last week that nobody has
returned yet, and the newest messages and notifications. The check mark takes a missed call
off the list. Locking keeps your place: after unlocking, the same page is open and what you
were typing is still there. Quitting forgets it.

Favorites are the contacts starred on the phone, plus or minus what you change in Deskring.
Those changes stay on this computer: over Bluetooth, contacts can only be read.
The first eight are also under Favorites in the panel icon's menu, to call them from there;
not while Deskring is locked.

Click the phone's name at the bottom of the sidebar, or Menu > Connection, to see how the
phone is connected and what was loaded from it.

The alarm clock next to a missed call, on Home and Calls, reminds you to call back. The
reminder goes away by itself once you have spoken; one that came due while Deskring was not
running is shown at its next start.

The bell at the top left turns on Do not disturb, for a while or until you turn it off;
Preferences can do so every day at set times. Nothing rings or pops up then, except for
favorites. Calls, messages and notifications are still listed, and a silenced call can be
answered from Ubuntu's notification list. The phone itself is not silenced.

Music and videos playing on this computer pause when a call rings or is started, and continue
after it. This works with players that Ubuntu's own media controls show, browsers included.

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
only; opening a conversation, or "Mark all as read", marks them as read on the phone too. Sending costs what the
operator charges. Preferences > Text messages turns all of this off.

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
Contacts and call history stay in memory and are never written to disk, except the name and
number kept with a call you record. Favorites come
from the contacts starred on the phone; for a star changed in Deskring, the last digits of
the number are saved, without the name. The same goes for a missed call marked as needing no
call back. A reminder to call back is saved with the name and number until it is due.

The passcode keeps out someone at your unlocked computer. It cannot stop someone who
can run programs or change files in your account, so lock the screen too. Forgot it?
Quit Deskring and delete ~/.config/deskring/passcode.json.

The call window has a Speaker and a Microphone choice. They can be changed during a
call and are remembered on each computer. "Automatic" is the system's speaker and, set
up for WirePlumber on first start, the built-in microphone.

Some Bluetooth chips cannot carry the phone and Bluetooth headphones together, and the call
breaks up. No chip tells so beforehand. Deskring warns in the call window when both share
one, asks after the first such call how it sounded, and from then on uses the computer's own
speakers if it broke up. The answer is saved with the headphones' name and address; see
Connection > Calls in headphones. A second Bluetooth adapter for the headphones may help.

The speakers' sound reaches the microphone, so the other person would hear themselves.
During calls Deskring runs PipeWire's echo canceller between the microphone and the call
(`deskring/echo.py`). Preferences > Echo cancellation turns it off.

## Support

Deskring is free. If it is useful to you, you can
[buy me a coffee on Ko-fi](https://ko-fi.com/petrosandreou). Deskring mentions this once, in
a card on Home after 10 calls and a week; the count stays on your computer.

## Tests

    tests/run.sh

`tests/fake_phone.py` simulates a phone on a private bus.

## Release

GitHub tests every push to main. Pushing a version tag also builds the package and
publishes it as a release:

    git tag v1.0.1 && git push origin v1.0.1

`packaging/build-deb.sh 1.0.1` builds the same package here, in dist/, and
`packaging/build-deb.sh 1.0.1 24.04` the one for Ubuntu 24.04.

## License

Copyright 2026 Petros Andreou. Deskring is free software under the
[GNU General Public License, version 3](LICENSE): you may use, change and share it, and
versions you distribute must stay under the same license, with their source code. It comes
without any warranty.

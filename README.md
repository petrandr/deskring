# PhoneDesk

Answer, reject and make your Android phone's calls from Ubuntu, using the
computer's microphone and speakers. Nothing to install on the phone: it uses
Bluetooth hands-free, as a car kit does.

## Install

Download the .deb from the repository's Releases page, then:

    sudo apt install ./phonedesk_VERSION_all.deb

Install a newer .deb the same way to update; `sudo apt remove phonedesk` removes it.
Log out and back in once after the first start, so calls use the built-in microphone.

To run from the source instead, use `./phonedesk.sh`, or `./install.sh` to add that copy
to the app grid. It takes precedence over the package: `./install.sh --remove` undoes it.

## Use

1. Pair the phone in Settings > Bluetooth, and allow contacts and call history
   when the phone asks.
2. Keep PhoneDesk running. Closing its window leaves call alerts on; Quit, in
   the menu or the panel icon, turns them off. "Start at login" is in Preferences.

Needs Ubuntu 26.04's PipeWire (its org.pipewire.Telephony service), BlueZ and
GTK 4 with libadwaita. The panel icon needs
Ubuntu's AppIndicators extension, which is on by default.

## Phone notifications

Install KDE Connect on the phone and choose Connect phone in the Notifications tab.
Both must be on the same network (the phone's own hotspot counts). PhoneDesk speaks
KDE Connect's protocol itself; the desktop KDE Connect or GSConnect is not needed and
must not run at the same time, since both use port 1716.

The link is encrypted. PhoneDesk listens on the network only while the pairing window
is open or a phone is paired, and then talks to that phone's certificate alone.
Notifications are kept in memory only.

## Security

Preferences > Security sets a passcode. The app then locks when unused, when its
window is closed and when the screen locks; incoming calls can still be answered.
Contacts and call history stay in memory and are never written to disk.

The passcode keeps out someone at your unlocked computer. It cannot stop someone who
can run programs or change files in your account, so lock the screen too. Forgot it?
Quit PhoneDesk and delete ~/.config/phonedesk/passcode.json.

The call window has a Speaker and a Microphone choice. They can be changed during a
call and are remembered on each computer. "Automatic" is the system's speaker and, set
up for WirePlumber on first start, the built-in microphone. Some Bluetooth adapters
cannot carry the phone and a Bluetooth headset together, and the call breaks up.

## Tests

    tests/run.sh

`tests/fake_phone.py` simulates a phone on a private bus.

## Release

GitHub tests every push to main. Pushing a version tag also builds the package and
publishes it as a release:

    git tag v1.0.1 && git push origin v1.0.1

`packaging/build-deb.sh 1.0.1` builds the same package here, in dist/.

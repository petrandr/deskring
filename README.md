<p align="center"><img src="data/icon.svg" width="96" alt=""></p>
<h1 align="center">Deskring</h1>
<p align="center">Your smartphone's calls, texts and notifications on your computer.<br>
Answer from there and leave the phone where it is.</p>
<p align="center"><sub>For Linux today. Windows is being looked into.</sub></p>
<p align="center">
  <a href="https://deskring.app/">Website</a> ·
  <a href="https://github.com/petrandr/deskring/releases/latest">Download</a> ·
  <a href="docs/guide.md">Guide</a> ·
  <a href="CHANGELOG.md">What's new</a> ·
  <a href="CONTRIBUTING.md">Development</a> ·
  <a href="https://ko-fi.com/petrosandreou">Support</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/home-dark.png">
  <img src="docs/screenshots/home-light.png" alt="Home: favorites, missed calls to return and new messages">
</picture>

Calls, contacts and texts come over Bluetooth, as they do in a car, with **nothing to install
on the phone**. You talk through the computer's microphone and speakers. There is no account
and no cloud: everything stays between the phone and the computer.

## What it does

- **Calls:** answer, reject, dial, mute, hold, keypad tones, a second call. Declines with a
  text message if you like.
- **Missed calls:** listed until you return them, with reminders to call back.
- **Contacts, favorites and call history** from the phone. Favorites are also in the panel
  icon's menu.
- **Text messages:** read and send SMS.
- **Notifications:** see, dismiss and answer them, with the free KDE Connect app on the phone.
- **Sound:** cancels echo, and pauses your music during calls. Choose the ringtone and message
  sound, or use your own files.
- **Call recording:** off until you turn it on.
- **Silent**, to see calls and messages without a sound, and **Do not disturb**, for a while or on
  a daily schedule. Either can come on by itself during the meetings in your calendar.
- **Passcode** that hides everything when you are away. Incoming calls can still be answered.

<table>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/incoming.png" width="300" alt="Incoming call"><br>A call comes in</td>
    <td width="50%" align="center"><img src="docs/screenshots/call.png" width="300" alt="Call in progress"><br>Talking from the computer</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/messages.png" alt="Text messages"></td>
    <td><img src="docs/screenshots/notifications.png" alt="Phone notifications"></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/calls.png" alt="Call history"></td>
    <td><img src="docs/screenshots/keypad.png" alt="Keypad"></td>
  </tr>
</table>

<sub>The people and messages in the pictures are made up.</sub>

## Install

You need a computer with Linux and Bluetooth, and a smartphone. Deskring is made and tested with
Android. iPhones connect too, but are [new to it](#good-to-know).

> [!WARNING]
> **Ubuntu 24.04: Deskring turns off the microphones of Bluetooth headsets and earbuds.**
>
> This is for the whole computer and **every app, online meetings too**, for as long as Deskring
> is installed, even when it is not running. You still hear sound in them. The computer's own
> microphone and wired or USB headsets keep working.
>
> To undo it, remove Deskring and restart. Ubuntu 26.04 does not have this limit.
> [Why this happens](docs/compatibility.md#ubuntu-2404)

1. Add Deskring's package source and install it. It then updates with the rest of the system.

   **Ubuntu 26.04 and Debian 13**

   ```bash
   sudo wget -O /etc/apt/sources.list.d/deskring.sources https://petrandr.github.io/deskring/apt/deskring.sources
   sudo apt update && sudo apt install deskring
   ```

   **Ubuntu 24.04** (restart afterwards). **Turns off Bluetooth microphones, see the warning above.**

   ```bash
   sudo wget -O /etc/apt/sources.list.d/deskring.sources https://petrandr.github.io/deskring/apt/deskring-ubuntu24.04.sources
   sudo apt update && sudo apt install deskring
   ```

   **Fedora 43 and newer**

   ```bash
   sudo dnf config-manager addrepo --from-repofile=https://petrandr.github.io/deskring/rpm/deskring.repo
   sudo dnf install deskring
   ```

   **openSUSE Tumbleweed**

   ```bash
   sudo zypper addrepo --refresh https://petrandr.github.io/deskring/rpm/deskring.repo
   sudo zypper install deskring
   ```

2. **Arch, Manjaro**, or if you would rather not add a source: download the file for your system
   from the [latest release](https://github.com/petrandr/deskring/releases/latest) and install it
   from that folder, with the file's real name.

   | System | File | Install with |
   |---|---|---|
   | Ubuntu 26.04 | `deskring_VERSION_all.deb` | `sudo apt install ./FILE` |
   | Ubuntu 24.04 | `deskring_VERSION.ubuntu24.04_all.deb` | `sudo apt install ./FILE`, then restart |
   | Debian 13 | `deskring_VERSION_all.deb` | `sudo apt install ./FILE` |
   | Fedora 43 and newer | `deskring-VERSION-1.noarch.rpm` | `sudo dnf install ./FILE` |
   | openSUSE Tumbleweed | `deskring-VERSION-1.noarch.rpm` | `sudo zypper install --allow-unsigned-rpm ./FILE` |
   | Arch, Manjaro | `deskring-VERSION-1-any.pkg.tar.zst` | `sudo pacman -U ./FILE` |

3. Open **Deskring** from your apps. It finds and pairs the phone with you. Keep the phone's
   Bluetooth settings open meanwhile, and allow contacts, call history and messages.
4. Log out and back in once after the first start, so that calls use the built-in microphone.

Every package is tested with a simulated phone. **Calls with a real phone have been tried on
Ubuntu only** so far. If you use another system, please
[tell how it went](https://github.com/petrandr/deskring/issues).

Keep Deskring running to be told about calls. Closing the window is fine; **Quit** is not.
Preferences > Start at login starts it by itself. The [guide](docs/guide.md) explains the rest.

**Update** a downloaded file by installing a newer one the same way. **Remove** Deskring like any
other package, for example with `sudo apt remove deskring`. Coming from PhoneDesk, its former
name? Installing Deskring replaces it, and your settings move over at the first start.

### Notes for some systems

Is your system not listed? See [what it needs](docs/compatibility.md#systems). On plain GNOME,
the panel icon needs the AppIndicator extension; calls work without it. openSUSE does not package
that one, so get it from [GNOME Extensions](https://extensions.gnome.org).

**Arch** leaves Bluetooth off until you turn it on:

```bash
sudo systemctl enable --now bluetooth
```

**openSUSE's firewall** blocks phone notifications until you let them in:

```bash
sudo firewall-cmd --permanent --add-service=kdeconnect && sudo firewall-cmd --reload
```

### Good to know

- **On Ubuntu 24.04** the microphones of Bluetooth headsets and earbuds do not work in any app
  while Deskring is installed. [More](docs/compatibility.md#ubuntu-2404)
- **iPhones** have only been tried briefly, and the other person could not be heard yet.
  [More](docs/compatibility.md#phones)
- **Bluetooth headphones** cannot be used for calls on some computers.
  [More](docs/sound.md#bluetooth-headphones)

Something doesn't work? See [what to try](docs/troubleshooting.md).

## Privacy

Contacts, call history, messages, notifications and the times of your meetings are kept in
memory only. What is saved stays in your own account on the computer: settings and choices,
reminders to call back until they are due, and the calls you choose to record. There is no
tracking, and Deskring uses no server on the internet. [More](docs/privacy.md).

## Development

```bash
git clone https://github.com/petrandr/deskring.git
cd deskring
dbus-run-session -- python3 tools/demo.py
```

This opens Deskring with a simulated phone and made-up people. Type `ring` in the terminal
for an incoming call. [CONTRIBUTING.md](CONTRIBUTING.md) has what to install first, how to run
it with your own phone, the tests, the packages and a map of the code.

## Support

Deskring is free. If it is useful to you, you can
[buy me a coffee on Ko-fi](https://ko-fi.com/petrosandreou).

## License

Copyright 2026 [Petros Andreou](https://www.petrosandreou.com/). Deskring is free software under the
[GNU General Public License, version 3](LICENSE): you may use, change and share it, and
versions you distribute must stay under the same license, with their source code. It comes
without any warranty.

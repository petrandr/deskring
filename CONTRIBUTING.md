# Developing Deskring

Deskring is plain Python with GTK 4 and libadwaita. Nothing needs compiling, and everything it
uses comes from the distribution's own packages. The commands here are for Ubuntu 26.04 and 24.04.

## Set up

```bash
sudo apt install git python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good glib-networking openssl bluez bluez-obexd pipewire-bin wireplumber libspa-0.2-bluetooth sound-theme-freedesktop
```

```bash
git clone https://github.com/petrandr/deskring.git
```

```bash
cd deskring
```

## Try it without a phone

```bash
dbus-run-session -- python3 tools/demo.py
```

It has made-up people and settings of its own, and touches neither your phone nor your
settings. Type in the terminal: `ring` for an incoming call, `pickup` when you have dialed,
`hangup` to end the call from the other side, `quit`.

## Run it with your phone

```bash
./install.sh
```

This adds **Deskring Dev** to your apps: the yellow one, next to a Deskring that you installed
from a package. It runs straight from this folder. After a change, quit it from its menu and open
it again. `./deskring.sh` starts the same app from a terminal, where you see its error messages.

- Only one of the two runs at a time, as both would announce every call. Opening Dev closes
  Deskring, and quitting Dev brings it back in the background. Neither opens while the other
  is in a call.
- Dev has settings, a passcode and recordings of its own, in `~/.config/deskring-dev` and
  `~/.local/share/deskring-dev`. For phone notifications, pair it once more.
- The Bluetooth pairing is the computer's, so both use it, and resetting Dev removes it for both.
- Dev has no "Start at login".

`./install.sh --remove` takes it out of your apps again.

**On Ubuntu 24.04**, install [the package](README.md#install) once, even if you will run from
the source: it brings oFono and its settings, without which calls do not work.

## Tests

```bash
tests/run.sh
```

They take some ten seconds and need no phone, Bluetooth or sound. A new test file has to be
added to `tests/run.sh`. GitHub runs them on both Ubuntu versions for every pull request.

## Build the packages

```bash
packaging/build-deb.sh 0.1.0
```

```bash
packaging/build-deb.sh 0.1.0 24.04
```

They end up in `dist/`. The first is for Ubuntu 26.04 and Debian 13, the second for Ubuntu
24.04. `packaging/build-rpm.sh 0.1.0` (Fedora, openSUSE) and `packaging/build-arch.sh 0.1.0`
(Arch) work the same way, each on its own distribution or in a container of it.

## Where things are

| Path | What it does |
|---|---|
| `deskring/` | The app. `app.py` brings everything together; the other files here belong to no single folder below, such as the passcode, reminders and the problem report's contents |
| `deskring/edition.py` | Deskring or Deskring Dev, and switching between them |
| **`deskring/ui/`** | **What you see** |
| `mainwindow.py`, `homepage.py`, `messagespage.py`, `notifications.py`, `recordingspage.py` | The main window and its pages |
| `callwindow.py`, `setup.py`, `preferences.py`, `connect.py`, `connection.py`, `lockpage.py`, `reportwindow.py` | The other windows and dialogs |
| `tray.py` | The panel icon |
| `compat.py` | Stand-ins for newer GTK on Ubuntu 24.04 |
| **`deskring/phone/`** | **Talking to the phone** |
| `telephony.py`, `ofono.py`, `tracker.py` | Calls, through PipeWire's `org.pipewire.Telephony`, or through oFono on Ubuntu 24.04 |
| `bluetooth.py`, `phones.py` | Finding, pairing and connecting the phone (BlueZ) |
| `contacts.py`, `messages.py` | Contacts, call history and SMS over Bluetooth (obexd) |
| `link.py` | Notifications: KDE Connect's protocol |
| **`deskring/audio/`** | **Sound on this computer** |
| `pipewire.py`, `echo.py`, `headphones.py`, `recording.py` | Sound during calls, and recording them |
| `sound.py`, `sounds.py`, `players.py` | Ringtone, message sound, and pausing music during calls |
| `data/` | The icon, stylesheet, app grid entry and sounds (made by `tools/make_sounds.py`) |
| `packaging/` | The packages; `files.sh` is what they share, `24.04/` has the oFono settings |
| `tests/` | Tests, and stand-ins for the phone (`fake_*.py`) |
| `tools/demo.py` | The demo above. It also draws the README's screenshots |

## Contributing

Bug reports and pull requests are welcome. For a bug, say which Ubuntu, phone and Deskring
version you have, what you did and what happened; starting Deskring from a terminal shows
error messages. For trouble with sound, attach a report: make a call, then choose "Save
problem report…" in the menu. Leave out names and phone numbers. For a larger change, open an
issue first.

Contributions are under the project's license, the [GPL, version 3](LICENSE).

## Changelog

Every change that people will notice gets a line in [CHANGELOG.md](CHANGELOG.md), under
"Unreleased", in the same commit. Say what is different for them, not how the code does it.

## Guide

How a feature works is described in one place, on its page in [the guide](docs/guide.md). Update
that page in the same commit as the feature, and link to it from elsewhere instead of repeating
it. Installing is in the [README](README.md#install) only.

## Release

Versions go up by one at the end: 0.1.0, 0.1.1, 0.1.2 and so on. In `CHANGELOG.md`, put the new
version and the date above what is under "Unreleased", as in `## 0.1.4 - 2027-01-31`, and commit.
See what the release will say with `packaging/release-notes.sh 0.1.4`.

A version tag then has GitHub build all packages, test them and publish the release with those
notes. Without them in the changelog, it is not published:

```bash
git tag v0.1.4 && git push origin v0.1.4
```

After that, `.github/workflows/source.yml` puts the packages of the last three releases into the
source for apt, dnf and zypper on GitHub Pages (`packaging/build-source.sh`). It is signed with the
secret `SOURCE_KEY`, which `packaging/make-source-key.sh` makes once for the project.
The workflow also finds it as a secret of the environment `github-pages`. That is the safer place,
as only the branch `main` can use it there.

[Guide](guide.md)

# When something doesn't work

## The phone does not connect

- **The computer was removed from the phone's Bluetooth list.** Deskring says that the phone has
  to be paired again and does it from there. No reset is needed.
- **It is connected to another computer.** The phone is with one at a time: quit Deskring there.
- **Ubuntu 24.04:** restart the computer once after installing Deskring.
- **You upgraded from Ubuntu 24.04:** oFono, which Deskring needed there, may still be installed and
  take the phone's calls. Remove it with `sudo apt remove ofono`, then restart the computer.
- **Arch:** Bluetooth is off until you [turn it on](../README.md#notes-for-some-systems).
- **It worked before and now keeps trying.** The computer's Bluetooth can get stuck on an earlier
  attempt to connect and refuse new ones, a known problem of BlueZ 5.85. If that lasts 30 seconds
  while the phone is not connected, Deskring ends that attempt and connects again.

## A call has no sound

The call window tells when the other person cannot hear you, as your microphone is muted or its
volume is zero, and when the phone has kept the sound of the call. Phones often do so for calls
that are started or answered on the phone itself: choose the computer under Audio or Bluetooth on
the phone's call screen.

If that is not it, save a [problem report](#save-a-problem-report).

## A call sounds bad

- **The ringing and first words are missing in Bluetooth headphones:** update Deskring, start it, and
  log out and back in once when it asks.
- **It breaks up in Bluetooth headphones:** see [Bluetooth headphones](sound.md#bluetooth-headphones).
- **Others hear you badly:** see [How you sound](sound.md#how-you-sound), and test your microphone
  there.
- **Others hear themselves:** check that [echo cancellation](sound.md#echo) is on.

## A Bluetooth headset's microphone stopped working

On Ubuntu 24.04 this comes with Deskring, in every app. See [why, and how to undo
it](compatibility.md#ubuntu-2404).

## Phone notifications do not arrive

- They need Android and the KDE Connect app on the phone.
- The phone and the computer must be on the same network.
- KDE Connect or GSConnect must not run on the computer at the same time.
- openSUSE's firewall blocks them until you
  [let them in](../README.md#notes-for-some-systems).

## There is no panel icon

On plain GNOME it needs the AppIndicator extension; see
[Notes for some systems](../README.md#notes-for-some-systems). Calls work without it.

## You forgot the passcode

See [Passcode](privacy.md#passcode).

## Save a problem report

Make a call, end it, and choose "Save problem report…" in the menu. It shows the report first;
Save writes it to a file that you can send to whoever is helping you. Deskring sends nothing by
itself.

The report says for each of the last five calls whether the phone's sound came to this computer,
whether it was sound or only silence, which speaker and microphone it used, and whether they were
muted. It adds the versions of the system, the Bluetooth chip, the phone's maker, and what the
system logged about Bluetooth sound in the last day. Names, phone numbers, messages and Bluetooth
addresses are left out.

To tell sound from silence, Deskring measures how loud both sides of a call are until it has heard
some seconds of each. The sound itself is not kept, and the notes about the calls are in memory
only, until Deskring quits.

Then [report the problem](https://github.com/petrandr/deskring/issues/new/choose). Reports there
are public, so leave out names, numbers and messages. "About Deskring" in the menu shows the
version that is running.

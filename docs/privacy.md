[Guide](guide.md)

# Privacy, passcode and reset

There is no account and no tracking, and Deskring uses no server on the internet.

## What is saved

Deskring keeps contacts, their photos, call history, messages, notifications and the times of your
meetings in memory only and does not write them to disk.

These are saved, in your own account on the computer:

- your settings, which phone you use, its pairing for notifications, and the sounds you chose
- recordings of calls, if you make any, with the name and number of the call
- a reminder to call back, with the name and number, until it is due
- for a star changed in Deskring, and for a missed call marked as needing no call back: the last
  digits of the number, without the name
- how a call sounded in Bluetooth headphones, with their name and address
- the phone's battery level, for up to an hour
- the number of your calls of 30 seconds or more and the date of the first, to show a card about
  supporting Deskring once, on Home. Both are deleted when you answer the card.

## Passcode

Preferences > Security sets a passcode. The app then locks when unused, when its window is closed
and when the screen locks; incoming calls can still be answered.

The passcode keeps out someone at your unlocked computer. It cannot stop someone who can run
programs or change files in your account, so lock the screen too.

Forgot it? Quit Deskring and delete `~/.config/deskring/passcode.json`.

## When the phone disconnects

What the phone shared stays in Deskring until you quit. Two choices in Preferences > Security
change that:

- **Lock when the phone disconnects** locks Deskring once the phone has been gone for a minute.
  It needs a passcode.
- **Clear phone data after disconnecting** removes messages, contacts, call history, phone
  notifications and a text you had not sent yet, after the time you choose. They load again when
  the phone is back; until then a caller may show without a name. Settings, reminders, recordings
  and your changes to favorites stay. Notifications stay as long as the phone still reaches
  Deskring over Wi-Fi.

Both count the time the computer sleeps. The phone counts as gone when its Bluetooth connection
ends.

## Reset

Preferences > Reset Deskring removes the phone from this computer's Bluetooth, unpairs KDE
Connect, deletes all call recordings and clears the preferences, passcode and "Start at login".
The setup then starts again. Forget the computer in the phone's Bluetooth settings too.

What stays is the WirePlumber rule for the built-in microphone, which holds nothing about the
phone.

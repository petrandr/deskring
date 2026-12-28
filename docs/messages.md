[Guide](guide.md)

# Text messages and notifications

Text messages come over Bluetooth, with nothing to install on the phone. The notifications of its
other apps come over the network, with the free KDE Connect app on the phone.

## Text messages

The Messages page shows the phone's newest SMS and sends new ones. Allow message access for the
computer in the phone's Bluetooth settings.

- Picture messages are only listed, and chats of other apps are not included.
- Opening a conversation, or "Mark all as read", marks the messages as read on the phone too.
- Sending costs what the operator charges.
- Messages are kept in memory only.

Preferences > Text messages turns all of this off.

## Decline with a message

While a call rings, "Decline with a message" rejects it and texts one of your quick replies, or
opens the conversation to write your own. It also works while Deskring is locked, with the quick
replies only. Change them under Preferences > Quick replies.

## Phone notifications

They need Android. Install KDE Connect on the phone and choose Connect phone in the Notifications
tab. Both must be on the same network (the phone's own hotspot counts). You can then see, dismiss
and answer the phone's notifications.

KDE Connect or GSConnect is not needed on the computer, and must not run at the same time:
Deskring speaks the same protocol itself, and both use port 1716.

The link is encrypted. Deskring listens on the network only while the pairing window is open or a
phone is paired, and then talks to that phone's certificate alone. Notifications are kept in
memory only.

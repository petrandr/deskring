[Guide](guide.md)

# Sound, microphone and headphones

No sound at all in a call? See [When something doesn't work](troubleshooting.md#a-call-has-no-sound).

## Speaker and microphone

The call window has a Speaker and a Microphone choice. They can be changed during a call and are
remembered on each computer. The buttons name what is in use:

- **This computer** is what is built in.
- **Your phone** means that the phone has kept the sound.
- **As in the sound settings** is the speaker and the microphone chosen in the system.

The microphone of Bluetooth headphones cannot be used for calls while they share a Bluetooth chip
with the phone: the sound of the call is lost. One of the computer's own is used then, and you can
still listen in the headphones. A second Bluetooth adapter for the headphones may help.

Deskring also sets up the microphone that calls start with, preferably the built-in one. When that
changes, it asks you to log out and back in once.

## How you sound

**Too loud.** A microphone that is turned up too far reaches its limit. That distorts your voice
and picks up the whole room, so you sound far away. The call window warns when this happens for a
few seconds and offers to lower the microphone, which changes it for other apps too. Deskring
never changes its volume by itself. For this it listens to how loud the microphone is during a
call; nothing of it is kept.

**Too quiet.** Some headsets are too quiet even at their highest volume. The call window and the
microphone test then offer to boost them, by as much as your voice needs. The boost is kept for
each microphone and only used on calls through Deskring, not in other apps. The test can remove
it again. It is a part of echo cancellation, so it needs that turned on.

**Typing.** The keys of a laptop are close to its microphone, and lowering it does not hide them:
mute it while typing, or use a headset.

### Test your microphone

Preferences > Sounds > Test your microphone records you for 6 seconds, as others would hear you,
and plays it back. The recording stays in memory until the window is closed. The phone and its
network can still change the sound of a real call.

## Echo

The speakers' sound reaches the microphone, so the other person would hear themselves. During
calls Deskring runs PipeWire's echo canceller between the microphone and the call. Preferences >
Echo cancellation turns it off.

## Bluetooth headphones

Some Bluetooth chips cannot carry the phone and Bluetooth headphones together, and the call breaks
up. No chip tells so beforehand. Deskring warns in the call window when both share one, asks after
the first such call how it sounded, and from then on uses the computer's own speakers if it broke
up. The answer is saved with the headphones' name and address; see Connection > Calls in
headphones. A second Bluetooth adapter for the headphones may help.

## Ringtone and message sound

Preferences > Sounds has the sound of calls and of text messages, each with a button to listen.
"Choose a file…" takes your own: MP3, OGG, FLAC, WAV and whatever else the computer can play.
Deskring keeps a copy of its first 30 seconds for calls, or 10 for messages, so the original can
be moved or deleted.

[Silent and Do not disturb](silent.md) turn both sounds off, and during a call messages arrive
without one. Text messages have a sound when they come over Bluetooth (Preferences > Text
messages); other notifications of the phone have none.

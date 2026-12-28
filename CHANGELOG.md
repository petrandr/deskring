# Changelog

What changed in each version of Deskring, newest first. Each release on GitHub has the same text.

## 0.1.9 - 2026-12-28

### Fixed

- **After upgrading from Ubuntu 24.04 to 26.04,** the phone could stay on "not connected": oFono, left
  from 24.04, takes its calls. Deskring now says so and how to remove it, instead of sending you to
  the phone's settings.
- **The start of calls was missing in Bluetooth headphones** if the microphone that Deskring had set
  up was no longer there, such as a USB one that was unplugged. Deskring now corrects it, prefers
  the built-in one, and no longer lets calls start on the headphones' microphone. After this
  update it may ask you to log out and back in once.

### Changed

- **The microphone of Bluetooth headphones** can no longer be chosen for calls when they share a
  Bluetooth chip with the phone, as the sound of the call was lost. Deskring says so and uses the
  computer's microphone; listening in the headphones works as before.

## 0.1.8 - 2026-12-28

### Added

- **Several phones:** connect another phone from the Connection window, without a reset, and choose
  there which one Deskring uses. The others stay paired and are left alone. Preferences,
  recordings and the passcode stay, and each phone keeps its own notifications pairing.
- **Test your microphone,** in Preferences under Sounds: speak for a few seconds and hear what
  others hear, without calling anyone. It says if the microphone is too loud or too quiet.
- **A warning during a call** when the microphone is so loud that it distorts your voice, with a
  button to lower it.
- **A boost for quiet microphones,** as some headsets have: Deskring offers it in that test and
  during a call, when the microphone is too quiet even at its highest volume. Only calls get it.
- **Letters beside the contacts:** click one, or drag along them, to jump to the names that start
  with it.

### Changed

- The call window names the speaker and the microphone that are in use, instead of "Automatic",
  and says when the sound is on your phone.
- Contacts scroll smoothly, also when there are hundreds of them. Calls got the same improvement.
- Names with an accent are now listed with the others of their letter, and names that start with
  a number or a symbol are at the end.
- Searching the contacts shows the results from the top.

## 0.1.7 - 2026-12-27

### Added

- **Silent:** a switch in the sidebar, and in the menu of the icon in the panel. Calls and messages
  are shown as usual, without a sound on this computer. The phone itself still rings.
- **During meetings** Deskring can turn on Silent or Do not disturb by itself, and tell you
  afterwards who called. It uses the times in the computer's calendar, never the titles, and
  leaves your own Silent and Do not disturb as they were. Off unless you choose it in Preferences.

### Changed

- "Ring on this computer" is gone from Preferences. If you had turned it off, Silent is on.
- Support is no longer in the sidebar. It is still in the main menu.

## 0.1.6 - 2026-12-27

### Fixed

- **Ubuntu 24.04:** Deskring says when the computer has to be restarted once after installing it,
  instead of "Connecting…" without end. The problem report says so too.
- "Connecting…" now ends with a message when Bluetooth connects but the phone's calls do not come
  to the computer.

## 0.1.5 - 2026-12-26

### Added

- **Clear phone data after disconnecting:** Deskring can remove messages, contacts, call history
  and notifications once the phone has been gone for 1 minute to 1 hour. They load again when it
  is back. Off unless you choose a time in Preferences > Security.
- **Lock when the phone disconnects:** with a passcode, Deskring can lock once the phone has been
  gone for a minute. It is in the same place, and off at first.
- **Contact photos** from the phone, in place of the initials: in contacts, favorites, calls and
  messages. They are kept in memory only, like the contacts.
- **The phone's battery level** next to its name: exact, and whether it is charging, with phone
  notifications set up; otherwise roughly, in steps of 20%.

### Fixed

- The phone did not reconnect, with the error "br-connection-busy", when the computer's Bluetooth
  was stuck on an earlier attempt. Deskring now ends that attempt and connects again.

## 0.1.4 - 2026-12-26

### Changed

- Texts appear sooner after the phone connects, the newest first and all at once. Older ones
  follow in one go, and the open conversation stays where it is.

### Fixed

- A new text in an open conversation was hidden behind the text field for some seconds.
- Emojis were missing from texts, and a text of emojis only was shown as "Empty message".
- Line breaks were missing from texts.
- A text with emojis or several lines sent from Deskring appeared twice in the conversation.

## 0.1.3 - 2026-12-25

### Added

- **Updates through the package manager:** Deskring can be installed and updated with apt, dnf and
  zypper. The [README](https://github.com/petrandr/deskring#install) tells how.

### Changed

- New installs hide the text of notifications while Deskring is locked. If you had Deskring
  before, your choice stays. It is in Preferences: "Show text while Deskring is locked".
- When KDE Connect does not show a new text message within a few seconds, Deskring shows it.

### Fixed

- Two phone numbers with the same last 8 digits were taken for one person, so a name could be
  wrong and a text could go to the other number. Whole numbers are compared now, and a text goes
  to the number shown above the conversation.
- New texts stayed away after the phone once did not answer. Deskring now keeps asking.
- Older texts disappeared from the list when the phone sent one without a date.
- Settings were lost, and the ringtone could keep ringing, when the disk was full.
- A ringing call was reported as missed when the calling service was slow to answer.
- A phone link with an extension gave a wrong number. The extension is now left out.
- Music stayed paused when Deskring was quit right after a call.

### Security

- Text from the phone is always shown as plain text in notifications, on every desktop.
- Other devices on the network can no longer keep the phone's notifications from connecting.
- The wait after wrong passcodes no longer depends on the computer's clock.

## 0.1.2 - 2026-12-24

### Added

- Choose the ringtone and the sound of new texts, or use your own files. Texts had no sound before.
- An About window, which shows the version.

### Fixed

- A text cursor appeared on the Legal page of the About window.

## 0.1.1 - 2026-12-24

### Changed

- Deskring is described as an app for smartphones, with what is known about iPhones. The app
  itself works as before.

## 0.1.0 - 2026-12-24

The first version under the name Deskring. It was called PhoneDesk before.

### Added

- **Calls** over Bluetooth: answer, reject, dial and hold, and talk through the computer. Decline
  with a message, get a reminder to call back, and have music pause during calls.
- **Texts** over Bluetooth: read, search, write and reply.
- **Contacts, favorites and the call history** from the phone.
- **Phone notifications** from Android, through the KDE Connect app.
- **Call recording**, off until you turn it on.
- **Do not disturb**, for a while or daily, with favorites getting through.
- **A passcode**, which also locks Deskring together with the screen.
- A panel icon, a light and a dark look, and a problem report about the sound of calls.
- Packages for Ubuntu 26.04 and 24.04, Debian 13, Fedora, openSUSE and Arch.

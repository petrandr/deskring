[Guide](guide.md)

# Which phones and systems work

Whether yours works or not, please
[tell how it went](https://github.com/petrandr/deskring/issues/new/choose).

## Phones

| | Android | iPhone |
|---|---|---|
| Calls | yes | tried briefly: it connected and made a call, but the other person could not be heard on the computer, which is being looked into |
| Phone notifications | yes, with KDE Connect | no: an iPhone does not let KDE Connect read them |

Deskring is made and tested with Android.

## Systems

Every package is tested with a simulated phone. **Calls with a real phone have been tried on
Ubuntu only** so far.

| System | Package |
|---|---|
| Ubuntu 26.04 | yes |
| Ubuntu 24.04 | yes, but [without Bluetooth microphones](#ubuntu-2404) |
| Debian 13 | yes |
| Fedora 43 and newer | yes |
| openSUSE Tumbleweed | yes |
| Arch, Manjaro | yes, without updates by itself |

Other systems need PipeWire 1.4, WirePlumber 0.5, GTK 4.18 and libadwaita 1.7 or newer.

How to install it on each is in the [README](../README.md#install).

### Ubuntu 24.04

> [!WARNING]
> While Deskring is installed, the microphones of Bluetooth headsets and earbuds do not work in
> any app on this computer, also when Deskring is not running. They only play sound.

**Why:** the PipeWire of Ubuntu 24.04 cannot dial or answer calls, so the package has all Bluetooth
calls go through oFono instead. PipeWire can only use one of the two for the whole computer, and
oFono does not offer headsets what their microphone needs.

**What still works:** the computer's own microphone, and wired or USB headsets.

**To undo it,** remove Deskring and restart. On Ubuntu 26.04 PipeWire handles phone calls itself, so
Deskring does not change this there.

**After upgrading to Ubuntu 26.04,** Deskring no longer needs oFono, and if it is still installed it
takes the phone's calls. Remove it with `sudo apt remove ofono`, then restart the computer.

## Bluetooth headphones

Some computers cannot carry the call and the headphones together; see
[Bluetooth headphones](sound.md#bluetooth-headphones).

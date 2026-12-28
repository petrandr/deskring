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
| Ubuntu 24.04 | yes, with [limits](#ubuntu-2404) |
| Debian 13 | yes |
| Fedora 43 and newer | yes |
| openSUSE Tumbleweed | yes |
| Arch, Manjaro | yes, without updates by itself |

Other systems need PipeWire 1.4, WirePlumber 0.5, GTK 4.18 and libadwaita 1.7 or newer.

How to install it on each is in the [README](../README.md#install).

### Ubuntu 24.04

The package has Bluetooth calls go through oFono, because PipeWire cannot dial or answer there
yet. This is for the whole computer: microphones of Bluetooth headsets may not work meanwhile.
Removing Deskring and restarting undoes it.

## Bluetooth headphones

Some computers cannot carry the call and the headphones together; see
[Bluetooth headphones](sound.md#bluetooth-headphones).

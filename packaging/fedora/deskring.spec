# For Fedora and openSUSE. Built by packaging/build-rpm.sh, which sets "version" and "source".
%global __brp_python_bytecompile %{nil}
Name:           deskring
Version:        %{version}
Release:        1
Summary:        Handle your smartphone's calls and notifications
License:        GPL-3.0-only
URL:            https://github.com/petrandr/deskring
BuildArch:      noarch
# Named by what is needed where the two call the packages differently.
Requires:       python3 >= 3.12
Requires:       python3-gobject
Requires:       (gobject-introspection or girepository-1_0)
Requires:       (gtk4 >= 4.18 or libgtk-4-1 >= 4.18)
Requires:       libadwaita >= 1.7
# openSUSE keeps the bindings apart from the library, which is also called libadwaita.
Requires:       (typelib(Adw) = 1 if libadwaita-1-0)
Requires:       (gstreamer1 or typelib(Gst) = 1.0)
Requires:       (gstreamer1-plugins-base or gstreamer-plugins-base)
Requires:       (gstreamer1-plugins-good or gstreamer-plugins-good)
Requires:       glib-networking
Requires:       /usr/bin/openssl
Requires:       /usr/bin/setpriv
Requires:       bluez
Requires:       (bluez-obexd or obexd)
Requires:       pipewire >= 1.4
Requires:       /usr/bin/pw-dump
Requires:       /usr/bin/pw-play
Requires:       /usr/bin/wpctl
Requires:       wireplumber >= 0.5
Requires:       sound-theme-freedesktop
Requires:       hicolor-icon-theme
Requires:       adwaita-icon-theme
Recommends:     (gnome-shell-extension-appindicator if gnome-shell)
# The times of meetings. On openSUSE the bindings are apart from the library.
Recommends:     (evolution-data-server if gnome-shell)
Recommends:     (typelib(ECal) = 2.0 if (gnome-shell and libadwaita-1-0))

%description
Answer, reject and make your phone's calls over Bluetooth, using the
computer's microphone and speakers, record them, and browse contacts and
recent calls. With the KDE Connect app on the phone, Deskring also shows its
notifications and can dismiss and reply to them.

%install
%{source}/packaging/files.sh %{buildroot}
install -Dm644 -t %{buildroot}%{_datadir}/doc/deskring %{source}/README.md
install -Dm644 -t %{buildroot}%{_datadir}/licenses/deskring %{source}/LICENSE

%files
%{_bindir}/deskring
%{_datadir}/deskring
%{_datadir}/applications/io.github.petrandr.Deskring.desktop
%{_datadir}/icons/hicolor/scalable/apps/io.github.petrandr.Deskring.svg
%doc %{_datadir}/doc/deskring
%license %{_datadir}/licenses/deskring

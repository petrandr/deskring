#!/bin/sh
# Makes the package source for apt, dnf and zypper out of finished packages:
#     packaging/build-source.sh PACKAGES OUT https://where.it/will/be
# It is signed with the only secret key in gpg's folder (GNUPGHOME). Needs apt-utils,
# createrepo-c and gpg.
set -eu
packages=$(readlink -f "${1:?folder with the packages}")
out=$(readlink -m "${2:?folder to make}")
url=${3:?address of the source}
key=$(gpg --batch --list-secret-keys --with-colons | awk -F: '$1 == "fpr" {print $10; exit}')
[ -n "$key" ] || { echo "There is no key to sign with" >&2; exit 1; }
sign() { gpg --batch --yes --local-user "$key" --digest-algo SHA512 "$@"; }

mkdir -p "$out/apt" "$out/rpm"
gpg --batch --armor --export "$key" > "$out/deskring.asc"

# Ubuntu 24.04 has a package of its own. The other one is for all newer systems.
cd "$out/apt"
for suite in stable ubuntu24.04; do
    mkdir -p "pool/$suite" "dists/$suite/main/binary-all"
    for file in "$packages"/*.deb; do
        case $file in
            *.ubuntu24.04_all.deb) for=ubuntu24.04 ;;
            *) for=stable ;;
        esac
        [ $for != $suite ] || cp "$file" "pool/$suite/"
    done
    # Computers ask for their own kind too, as in binary-amd64.
    apt-ftparchive packages "pool/$suite" > "dists/$suite/main/binary-all/Packages"
    for kind in amd64 arm64; do
        mkdir -p "dists/$suite/main/binary-$kind"
        cp "dists/$suite/main/binary-all/Packages" "dists/$suite/main/binary-$kind/"
    done
    gzip -9nk "dists/$suite/main"/binary-*/Packages
    apt-ftparchive -o APT::FTPArchive::Release::Origin=Deskring \
        -o APT::FTPArchive::Release::Label=Deskring \
        -o "APT::FTPArchive::Release::Suite=$suite" \
        -o "APT::FTPArchive::Release::Codename=$suite" \
        -o "APT::FTPArchive::Release::Architectures=all amd64 arm64" \
        -o APT::FTPArchive::Release::Components=main \
        release "dists/$suite" > Release.new
    mv Release.new "dists/$suite/Release"
    sign --clearsign -o "dists/$suite/InRelease" "dists/$suite/Release"
    sign --armor --detach-sign -o "dists/$suite/Release.gpg" "dists/$suite/Release"
    name=deskring.sources
    [ $suite = stable ] || name=deskring-$suite.sources
    {
        printf 'Types: deb\nURIs: %s/apt\nSuites: %s\nComponents: main\nSigned-By:\n' "$url" $suite
        sed 's/^$/./; s/^/ /' "$out/deskring.asc"
    } > "$name"
done

# The signed list has the checksums of the packages, which are not signed one by one.
cd "$out/rpm"
cp "$packages"/*.rpm .
createrepo_c --quiet .
sign --armor --detach-sign -o repodata/repomd.xml.asc repodata/repomd.xml
cp "$out/deskring.asc" repodata/repomd.xml.key
cat > deskring.repo <<END
[deskring]
name=Deskring
baseurl=$url/rpm
enabled=1
gpgcheck=0
repo_gpgcheck=1
gpgkey=$url/deskring.asc
END

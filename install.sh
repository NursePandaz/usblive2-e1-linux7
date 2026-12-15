#!/usr/bin/env bash
# Install only em28xx-dkms/1.2 for the running kernel. Never unload shared drivers.
set -euo pipefail

# Only regular files and directories controlled by root may supply DKMS build input.
check_root_entries() {
    local unsafe
    unsafe=$(find -P "$@" \( \( ! -type d ! -type f \) -o ! -uid 0 -o -perm /022 \) -print -quit) || return 1
    if [[ -n $unsafe ]]; then
        echo 'Unsafe DKMS path. Restore the source from a trusted copy with root ownership and safe permissions before retrying.' >&2
        return 1
    fi
}

check_root_dir() {
    [[ -d $1 && ! -L $1 ]] && check_root_entries "$1" -maxdepth 0
}

check_source_paths() {
    local dir
    check_root_dir "$source_root" && check_root_dir "$dkms_root" || {
        echo 'DKMS and source directories must be root-controlled directories.' >&2
        return 1
    }
    if [[ -e $target || -L $target ]]; then
        [[ -d $target ]] && check_root_entries "$target" || return 1
    fi
    for dir in "$dkms_root/$package" "$registration"; do
        if [[ -e $dir || -L $dir ]]; then
            check_root_dir "$dir" || return 1
        fi
    done
    if [[ -e $registration || -L $registration ]]; then
        # Validate the link itself; resolving arbitrary link chains would trust
        # intermediate directories that might be writable by another account.
        [[ -d $target && -L $registration/source &&
           $(readlink -- "$registration/source") == "$target" ]] || {
            echo 'DKMS registration does not point directly to the verified source directory.' >&2
            return 1
        }
    fi
}

stage_source() (
    set -e
    umask 077
    local stage unsafe
    stage=$(mktemp -d -- "$source_root/.$package-$version.XXXXXXXX") || exit 1
    trap 'rm -rf -- "$stage"' EXIT
    # Copy without checkout ownership, ACLs or special mode bits. Never follow
    # source links. Validate the copied tree before making it visible to DKMS.
    cp -RP --no-preserve=all -- "$here/Makefile" "$here/dkms.conf" "$here/em28xx" "$here/patches" "$stage/" || exit 1
    unsafe=$(find -P "$stage" ! -type f ! -type d -print -quit) || exit 1
    [[ -z $unsafe ]] || { echo 'Symlink or special file in driver source.' >&2; exit 1; }
    find "$stage" -type f -exec chmod 0644 -- {} + || exit 1
    find "$stage" -type d -exec chmod 0755 -- {} + || exit 1
    check_root_entries "$stage" || exit 1
    mv -Tn -- "$stage" "$target" || exit 1
    [[ ! -e $stage ]] || { echo 'Source directory appeared during install; preserved.' >&2; exit 1; }
    trap - EXIT
)

driver_dkms() {
    dkms "$@" --sourcetree "$source_root" --dkmstree "$dkms_root"
}

install_driver() {
    local status
    check_source_paths || return 1
    status=$(driver_dkms status -m "$package" -v "$version") || return $?
    if [[ -n $status ]]; then
        [[ -d $registration && -d $target ]] || { echo 'Missing verified DKMS registration.' >&2; return 1; }
        echo "$status"
        echo 'Version 1.2 is already registered. Existing source was preserved.'
    else
        [[ ! -e $target ]] || { echo "$target already exists; preserved. Review it before registering." >&2; return 1; }
        stage_source || return 1
        driver_dkms add -m "$package" -v "$version" || return $?
    fi
    driver_dkms build -m "$package" -v "$version" -k "$kernel" || return $?
    # Replace only this package's em28xx modules; retain earlier DKMS versions for rollback.
    driver_dkms install -m "$package" -v "$version" -k "$kernel" --force || return $?
}

main() {
    if [[ ${1:-} == --help ]]; then
        echo 'Usage: sudo bash install.sh [--uninstall]'
        echo 'Installs the driver for the running kernel, without rebooting or unloading modules.'
        exit 0
    fi
    [[ $# -eq 0 || ( $# -eq 1 && $1 == --uninstall ) ]] || { echo 'Unknown argument; use --help.' >&2; exit 1; }
    [[ $EUID -eq 0 ]] || { echo 'Run with sudo: sudo bash install.sh' >&2; exit 1; }
    command -v dkms >/dev/null || { echo 'Install DKMS first; see README.md.' >&2; exit 1; }
    package=em28xx-dkms
    version=1.2
    source_root=/usr/src
    dkms_root=/var/lib/dkms
    target=$source_root/$package-$version
    registration=$dkms_root/$package/$version
    kernel=$(uname -r)
    if [[ ${1:-} == --uninstall ]]; then
        check_source_paths || return 1
        driver_dkms uninstall -m "$package" -v "$version" -k "$kernel"
        echo 'Uninstalled for the running kernel. Loaded modules and source were retained.'
        exit 0
    fi
    here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
    [[ -f /lib/modules/$kernel/build/Makefile ]] || { echo "Missing headers for $kernel; see README.md." >&2; exit 1; }
    command -v x86_64-linux-gnu-gcc-13 >/dev/null || { echo 'Install gcc-13 first; see README.md.' >&2; exit 1; }
    for item in Makefile dkms.conf em28xx/em28xx-video.c patches/USBLive2_Empia.patch patches/0002-e1-standard-query.patch patches/0003-e1-disable-raw-vbi.patch; do
        [[ -f $here/$item ]] || { echo "Missing source: $item" >&2; exit 1; }
    done
    install_driver
    printf '\nInstalled %s/%s for %s.\n' "$package" "$version" "$kernel"
    echo 'No loaded modules, boot settings, webcam configuration or NVIDIA packages were changed.'
    echo 'See README.md to activate the driver and select Composite or S-Video in OBS.'
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi

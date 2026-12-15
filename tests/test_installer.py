"""Exercise registered-driver repair without root or changes to DKMS/modules."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

INSTALLER = Path(__file__).resolve().parents[1] / 'install.sh'


class RegisteredInstallTests(unittest.TestCase):
    def run_install(self, status, failure=''):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / 'calls'
            env = dict(os.environ, MOCK_STATUS=status, MOCK_FAILURE=failure, MOCK_LOG=str(log))
            result = subprocess.run(['bash', '-c', r'''
source "$1"
package=em28xx-dkms
version=1.2
kernel=7.0.0-test
here=/unused
source_root=/unused-source
dkms_root=/unused-dkms
target=${MOCK_LOG%/*}
registration=$target
# These unit cases exercise status handling; SourceSecurityTests covers the filesystem checks.
check_source_paths() { return 0; }
dkms() {
    [[ "${*: -4}" == "--sourcetree $source_root --dkmstree $dkms_root" ]] || exit 97
    set -- "${@:1:$#-4}"
    printf '%s\n' "$*" >> "$MOCK_LOG"
    if [[ $1 == "$MOCK_FAILURE" ]]; then return 23; fi
    if [[ $1 == status ]]; then printf '%s\n' "$MOCK_STATUS"; fi
}
mkdir() { echo 'Unexpected source creation' >&2; exit 99; }
cp() { echo 'Unexpected source replacement' >&2; exit 99; }
modprobe() { exit 99; }
rmmod() { exit 99; }
install_driver
echo 'INSTALL_COMPLETED'
''', 'installer-test', str(INSTALLER)], env=env, text=True, capture_output=True)
            return result, log.read_text().splitlines()

    def test_registered_states_install_for_current_kernel(self):
        for status in ['em28xx-dkms/1.2: added',
                       'em28xx-dkms/1.2, 7.0.0-old, x86_64: built',
                       'em28xx-dkms/1.2, 7.0.0-old, x86_64: installed']:
            with self.subTest(status=status):
                result, calls = self.run_install(status)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, ['status -m em28xx-dkms -v 1.2',
                                        'build -m em28xx-dkms -v 1.2 -k 7.0.0-test',
                                        'install -m em28xx-dkms -v 1.2 -k 7.0.0-test --force'])

    def test_failed_status_or_build_never_installs(self):
        for failure in ['status', 'build']:
            with self.subTest(failure=failure):
                result, calls = self.run_install('em28xx-dkms/1.2: added', failure)
                self.assertEqual(result.returncode, 23)
                self.assertFalse(any(call.startswith('install ') for call in calls))
                self.assertNotIn('INSTALL_COMPLETED', result.stdout)

    def test_failed_install_is_not_reported_as_success(self):
        result, _ = self.run_install('em28xx-dkms/1.2: added', 'install')
        self.assertEqual(result.returncode, 23)
        self.assertNotIn('INSTALL_COMPLETED', result.stdout)


class SourceSecurityTests(unittest.TestCase):
    def run_fixture(self, commands):
        prefix = []
        if os.geteuid() != 0:
            if not shutil.which('fakeroot'):
                self.skipTest('root ownership fixture requires fakeroot or UID 0')
            prefix = ['fakeroot', '--']
        with tempfile.TemporaryDirectory() as directory:
            script = r'''
source "$1"
cd -- "$2"
umask 022
package=em28xx-dkms
version=1.2
kernel=test
source_root=$PWD/src
dkms_root=$PWD/dkms
target=$source_root/$package-$version
registration=$dkms_root/$package/$version
here=$PWD/checkout
mkdir -p "$source_root" "$dkms_root" "$here/em28xx" "$here/patches"
touch "$here/Makefile" "$here/dkms.conf" "$here/em28xx/driver.c" "$here/patches/test.patch"
chown -R 1000:1000 "$here"
chmod -R g+w "$here"
driver_dkms() {
    echo "$1" >> "$PWD/calls"
    case "$1" in
        status) if [[ -e $registration/source ]]; then echo registered; fi ;;
        add) mkdir -p "$registration"; ln -s "$target" "$registration/source" ;;
    esac
}
''' + commands
            return subprocess.run(prefix + ['bash', '-c', script, 'fixture', str(INSTALLER), directory],
                                  text=True, capture_output=True, timeout=30)

    def test_published_source_is_root_owned_and_reusable(self):
        result = self.run_fixture(r'''
install_driver
[[ $(stat -c '%u:%g:%a' "$target/Makefile") == 0:0:644 ]]
[[ $(stat -c '%u:%g:%a' "$target/em28xx") == 0:0:755 ]]
[[ $(stat -c '%u:%g:%a' "$target/em28xx/driver.c") == 0:0:644 ]]
install_driver
[[ $(cat calls) == $'status\nadd\nbuild\ninstall\nstatus\nbuild\ninstall' ]]
''')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_checkout_link_rejected_before_registration(self):
        result = self.run_fixture(r'''
ln -s "$PWD/outside" "$here/em28xx/link"
if install_driver; then exit 80; fi
[[ ! -e $target && $(cat calls) == status ]]
[[ -z $(ls -A "$source_root") ]]
''')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unsafe_registered_sources_stop_before_dkms(self):
        for damage in [
            'chown 1000 "$target/Makefile"',
            'chmod g+w "$target/em28xx"',
            'ln -s "$PWD/outside" "$target/linked"',
            'rm "$registration/source"; ln -s "$here" "$registration/source"',
        ]:
            with self.subTest(damage=damage):
                result = self.run_fixture("install_driver\nrm calls\n" + damage + r'''
if install_driver; then exit 80; fi
[[ ! -e calls ]]
''')
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()

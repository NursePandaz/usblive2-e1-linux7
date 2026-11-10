"""Exercise registered-driver repair without root or changes to DKMS/modules."""
from pathlib import Path
import os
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
dkms() {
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


if __name__ == '__main__':
    unittest.main()

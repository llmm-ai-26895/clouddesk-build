import unittest
from pathlib import Path
BASE = Path(__file__).resolve().parents[1]
AUDIO = ("firmware-sof-signed", "alsa-utils", "alsa-ucm-conf", "pipewire-pulse", "wireplumber", "dbus-user-session")

class SlimAudioTests(unittest.TestCase):
    def names(self):
        return [x.split()[0] for x in (BASE / "profiles/slim.list.chroot").read_text().splitlines() if x.strip() and not x.startswith("#")]
    def test_slim_has_sof_firmware_and_a_minimal_audio_stack(self):
        n = self.names()
        for p in AUDIO: self.assertIn(p, n)
    def test_no_duplicates_and_no_heavy_pulseaudio_or_jack(self):
        n = self.names()
        self.assertEqual(len(n), len(set(n)))
        for bad in ("pulseaudio", "jackd", "jackd2", "pipewire-jack", "pavucontrol"): self.assertNotIn(bad, n)
    def test_sof_package_is_the_debian_name(self):
        self.assertNotIn("sof-firmware", self.names())

if __name__ == "__main__": unittest.main()

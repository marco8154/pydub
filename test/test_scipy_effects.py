import unittest

from pydub import AudioSegment
from pydub.generators import Sine

try:
    import scipy  # noqa: F401
except ImportError:
    scipy = None


@unittest.skipIf(scipy is None, "scipy is not installed")
class ScipyEqTests(unittest.TestCase):

    CHANNEL_MODES = ("L+R", "L", "R", "M+S", "M", "S")
    # +3 dB and -3 dB run the two different branches of _eq()
    GAINS = (3, -3)

    @classmethod
    def setUpClass(cls):
        # Importing pydub.scipy_effects replaces some AudioSegment methods
        # (low_pass_filter, ...) for the whole process. Put the originals
        # back so other tests keep using the built-in versions.
        names = ("low_pass_filter", "high_pass_filter", "band_pass_filter",
                 "_eq", "eq")
        missing = object()
        saved = dict((name, getattr(AudioSegment, name, missing))
                     for name in names)
        try:
            from pydub import scipy_effects
        finally:
            for name, value in saved.items():
                if value is missing:
                    if hasattr(AudioSegment, name):
                        delattr(AudioSegment, name)
                else:
                    setattr(AudioSegment, name, value)
        cls.scipy_effects = scipy_effects

    def setUp(self):
        self.left = Sine(1000).to_audio_segment(duration=200, volume=-12)
        self.right = Sine(1000).to_audio_segment(duration=200, volume=-18)
        self.stereo = AudioSegment.from_mono_audiosegments(self.left,
                                                           self.right)

    def eq(self, seg, **kwargs):
        return self.scipy_effects.eq(seg, 1000, 100, **kwargs)

    def test_eq_supports_every_stereo_channel_mode(self):
        for channel_mode in self.CHANNEL_MODES:
            for gain_dB in self.GAINS:
                with self.subTest(channel_mode=channel_mode, gain_dB=gain_dB):
                    result = self.eq(self.stereo, channel_mode=channel_mode,
                                     gain_dB=gain_dB)
                    self.assertEqual(result.channels, 2)
                    self.assertEqual(result.sample_width,
                                     self.stereo.sample_width)
                    self.assertEqual(result.frame_rate, self.stereo.frame_rate)
                    self.assertEqual(result.frame_count(),
                                     self.stereo.frame_count())
                    self.assertNotEqual(result.raw_data, self.stereo.raw_data)

    def test_single_channel_modes_leave_the_other_channel_alone(self):
        for gain_dB in self.GAINS:
            with self.subTest(gain_dB=gain_dB):
                left, right = self.eq(self.stereo, channel_mode="L",
                                      gain_dB=gain_dB).split_to_mono()
                self.assertNotEqual(left.raw_data, self.left.raw_data)
                self.assertEqual(right.raw_data, self.right.raw_data)

                left, right = self.eq(self.stereo, channel_mode="R",
                                      gain_dB=gain_dB).split_to_mono()
                self.assertEqual(left.raw_data, self.left.raw_data)
                self.assertNotEqual(right.raw_data, self.right.raw_data)

    def test_positive_gain_boosts_the_focus_frequency(self):
        boosted = self.eq(self.stereo, gain_dB=3)
        self.assertGreater(boosted.dBFS, self.stereo.dBFS)

    def test_mono_segments_are_filtered_directly(self):
        for gain_dB in self.GAINS:
            with self.subTest(gain_dB=gain_dB):
                result = self.eq(self.left, channel_mode="M", gain_dB=gain_dB)
                self.assertEqual(result.channels, 1)
                self.assertEqual(result.frame_count(), self.left.frame_count())


if __name__ == "__main__":
    unittest.main()

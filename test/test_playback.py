import os
import unittest
from unittest import mock

from pydub import AudioSegment
from pydub import playback
from pydub.generators import Sine


class FfplayPlaybackTests(unittest.TestCase):

    def setUp(self):
        self.seg = Sine(440).to_audio_segment(duration=50)
        patcher = mock.patch.object(playback, "get_player_name",
                                    return_value="ffplay")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_temp_file_is_closed_while_playing_and_removed_after(self):
        played = []

        def fake_call(command):
            path = command[-1]
            played.append(path)
            self.assertEqual(command[0], "ffplay")
            # The export is complete when ffplay starts ...
            self.assertEqual(AudioSegment.from_wav(path).raw_data,
                             self.seg.raw_data)
            # ... and pydub holds no handle on it (Windows refuses to
            # rename a file that is still open).
            os.rename(path, path + ".moved")
            os.rename(path + ".moved", path)
            return 0

        with mock.patch.object(playback.subprocess, "call",
                               side_effect=fake_call):
            playback._play_with_ffplay(self.seg)

        self.assertEqual(len(played), 1)
        self.assertFalse(os.path.exists(played[0]))

    def test_temp_file_is_removed_when_export_fails(self):
        created = []
        real_factory = playback.NamedTemporaryFile

        def tracking_factory(*args, **kwargs):
            f = real_factory(*args, **kwargs)
            created.append(f.name)
            return f

        with mock.patch.object(playback, "NamedTemporaryFile",
                               side_effect=tracking_factory), \
                mock.patch.object(AudioSegment, "export",
                                  side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                playback._play_with_ffplay(self.seg)

        self.assertEqual(len(created), 1)
        self.assertFalse(os.path.exists(created[0]))


if __name__ == "__main__":
    unittest.main()

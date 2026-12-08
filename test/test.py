from functools import partial
import os
import sys
import unittest
from tempfile import (
    NamedTemporaryFile,
    mkdtemp,
    gettempdir
)
import tempfile
import struct
from io import BytesIO
import uuid

from pydub import AudioSegment
from pydub import audio_segment
from pydub.audio_segment import extract_wav_headers
from pydub.utils import (
    db_to_float,
    ratio_to_db,
    make_chunks,
    mediainfo,
    get_encoder_name,
    get_supported_decoders,
    get_supported_encoders,
)
from pydub.exceptions import (
    InvalidTag,
    InvalidID3TagVersion,
    InvalidDuration,
    CouldntDecodeError,
    CouldntEncodeError,
    MissingAudioParameter,
)
from pydub.silence import (
    detect_silence,
    split_on_silence,
)
from pydub.generators import (
    Sine,
    Square,
    Pulse,
    Triangle,
    Sawtooth,
    WhiteNoise,
)

data_dir = os.path.join(os.path.dirname(__file__), 'data')


class UtilityTests(unittest.TestCase):

    def test_db_float_conversions(self):
        self.assertEqual(db_to_float(20), 10)
        self.assertEqual(db_to_float(10, using_amplitude=False), 10)
        self.assertEqual(db_to_float(0), 1)
        self.assertEqual(ratio_to_db(1), 0)
        self.assertEqual(ratio_to_db(10), 20)
        self.assertEqual(ratio_to_db(10, using_amplitude=False), 10)
        self.assertEqual(3, db_to_float(ratio_to_db(3)))
        self.assertEqual(12, ratio_to_db(db_to_float(12)))
        self.assertEqual(3, db_to_float(ratio_to_db(3, using_amplitude=False), using_amplitude=False))
        self.assertEqual(12, ratio_to_db(db_to_float(12, using_amplitude=False), using_amplitude=False))

    def _mediainfo_stream(self, stream, stderr):
        import json
        from pydub import utils

        class ProbeResult(object):
            def communicate(self, input=None):
                return (json.dumps({'streams': [stream]}).encode('utf-8'),
                        stderr.encode('utf-8'))

        def fake_popen(*args, **kwargs):
            return ProbeResult()

        original_popen = utils.Popen
        utils.Popen = fake_popen
        try:
            return utils.mediainfo_json('unused.flac')['streams'][0]
        finally:
            utils.Popen = original_popen

    def test_mediainfo_json_default_24_bit_stream(self):
        stream = self._mediainfo_stream(
            {'index': 0, 'codec_type': 'audio', 'sample_fmt': 's32',
             'bits_per_sample': 0, 'bits_per_raw_sample': '24'},
            '    Stream #0:0: Audio: flac, 48000 Hz, stereo, '
            's32 (24 bit) (default)\n')
        self.assertEqual(stream['bits_per_sample'], 32)
        self.assertEqual(stream['bits_per_raw_sample'], '24')

    def test_mediainfo_json_structured_sample_formats(self):
        formats = [('u8', 8), ('s16', 16), ('s32', 32), ('s64', 64),
                   ('flt', 32), ('dbl', 64)]
        for sample_fmt, bits in formats:
            for suffix in ('', 'p'):
                stream = self._mediainfo_stream(
                    {'index': 0, 'codec_type': 'audio',
                     'sample_fmt': sample_fmt + suffix, 'bits_per_sample': 0},
                    '    Stream #0:0: Audio: flac\n')
                self.assertEqual(stream['bits_per_sample'], bits)
                self.assertEqual(stream['bits_per_raw_sample'], bits)

    def test_mediainfo_json_preserves_reported_precision(self):
        stream = self._mediainfo_stream(
            {'index': 0, 'codec_type': 'audio', 'sample_fmt': 's32',
             'bits_per_sample': 24, 'bits_per_raw_sample': '20'},
            '    Stream #0:0: Audio: flac, 48000 Hz, stereo\n')
        self.assertEqual(stream['bits_per_sample'], 24)
        self.assertEqual(stream['bits_per_raw_sample'], '20')

    def test_mediainfo_json_prefers_stderr_precision(self):
        stream = self._mediainfo_stream(
            {'index': 0, 'codec_type': 'audio', 'sample_fmt': 's32',
             'bits_per_sample': 0},
            '    Stream #0:0: Audio: flac, 48000 Hz, stereo, s32 (24 bit)\n')
        self.assertEqual(stream['bits_per_sample'], 32)
        self.assertEqual(stream['bits_per_raw_sample'], 24)

    def test_mediainfo_json_without_stderr_stream(self):
        stream = self._mediainfo_stream(
            {'index': 1, 'codec_type': 'audio', 'sample_fmt': 's16'}, '')
        self.assertEqual(stream['bits_per_sample'], 16)
        self.assertEqual(stream['bits_per_raw_sample'], 16)

    def test_from_file_default_flac_in_matroska(self):
        import shutil
        import subprocess
        directory = mkdtemp()
        try:
            path = os.path.join(directory, 'default-flac.mkv')
            source = Sine(440).to_audio_segment(duration=100).set_sample_width(4)
            for channels in (1, 2):
                source.set_channels(channels).export(
                    path, format='matroska', codec='flac',
                    parameters=['-disposition:a', 'default']).close()
                decoded = AudioSegment.from_file(path)
                expected = subprocess.check_output([
                    AudioSegment.converter, '-v', 'error', '-i', path,
                    '-acodec', 'pcm_s32le', '-f', 's32le', '-'])
                self.assertEqual(decoded.sample_width, 4)
                self.assertEqual(decoded.channels, channels)
                self.assertEqual(decoded.frame_rate, source.frame_rate)
                self.assertEqual(decoded.raw_data, expected)
        finally:
            shutil.rmtree(directory)


if sys.version_info >= (3, 6):
    class PathLikeObjectTests(unittest.TestCase):

        class MyPathLike:
            def __init__(self, path):
                self.path = path

            def __fspath__(self):
                return self.path

        def setUp(self):
            self.mp3_path_str = os.path.join(data_dir, 'test1.mp3')

            from pathlib import Path
            self.mp3_pathlib_path = Path(self.mp3_path_str)

            self.mp3_path_like_str = self.MyPathLike(self.mp3_path_str)
            self.mp3_path_like_bytes = self.MyPathLike(bytes(self.mp3_path_str, sys.getdefaultencoding()))

        def test_audio_segment_from_pathlib_path(self):
            seg1 = AudioSegment.from_file(self.mp3_path_str)
            seg2 = AudioSegment.from_file(self.mp3_pathlib_path)

            self.assertEqual(len(seg1), len(seg2))
            self.assertEqual(seg1._data, seg2._data)
            self.assertTrue(len(seg1) > 0)

        def test_audio_segment_from_path_like_str(self):
            seg1 = AudioSegment.from_file(self.mp3_path_str)
            seg2 = AudioSegment.from_file(self.mp3_path_like_str)

            self.assertEqual(len(seg1), len(seg2))
            self.assertEqual(seg1._data, seg2._data)
            self.assertTrue(len(seg1) > 0)

        def test_audio_segment_from_path_like_bytes(self):
            seg1 = AudioSegment.from_file(self.mp3_path_str)
            seg2 = AudioSegment.from_file(self.mp3_path_like_bytes)

            self.assertEqual(len(seg1), len(seg2))
            self.assertEqual(seg1._data, seg2._data)
            self.assertTrue(len(seg1) > 0)

        def test_non_existant_pathlib_path(self):
            from pathlib import Path
            path = Path('this/path/should/not/exist/do/not/make/this/exist')
            with self.assertRaises(FileNotFoundError):
                _ = AudioSegment.from_file(path)

            path = Path('')
            # On Unicies this will raise a IsADirectoryError, on Windows this
            # will result in a PermissionError. Both of these are subclasses of
            # OSError. We aren't so much worried about the specific exception
            # here, just that reading a file from an empty path is an error.
            with self.assertRaises(OSError):
                _ = AudioSegment.from_file(path)

        def test_non_existant_path_like_str(self):
            path = self.MyPathLike('this/path/should/not/exist/do/not/make/this/exist')
            with self.assertRaises(FileNotFoundError):
                _ = AudioSegment.from_file(path)

            path = self.MyPathLike('')
            with self.assertRaises(FileNotFoundError):
                _ = AudioSegment.from_file(path)

        def test_non_existant_path_like_bytes(self):
            path = self.MyPathLike(bytes('this/path/should/not/exist/do/not/make/this/exist', sys.getdefaultencoding()))
            with self.assertRaises(FileNotFoundError):
                _ = AudioSegment.from_file(path)

            path = self.MyPathLike(bytes('', sys.getdefaultencoding()))
            with self.assertRaises(FileNotFoundError):
                _ = AudioSegment.from_file(path)

        def assertWithinRange(self, val, lower_bound, upper_bound):
            self.assertTrue(lower_bound <= val <= upper_bound,
                            "%s is not in the acceptable range: %s - %s" %
                            (val, lower_bound, upper_bound))

        def assertWithinTolerance(self, val, expected, tolerance=None,
                                  percentage=None):
            if percentage is not None:
                tolerance = expected * percentage
            lower_bound = expected - tolerance
            upper_bound = expected + tolerance
            self.assertWithinRange(val, lower_bound, upper_bound)

        def test_export_pathlib_path(self):
            seg1 = AudioSegment.from_file(self.mp3_path_str)
            from pathlib import Path
            path = Path(tempfile.gettempdir()) / 'pydub-test-export-8ajds.mp3'
            try:
                seg1.export(path, format='mp3')
                seg2 = AudioSegment.from_file(path, format='mp3')

                self.assertTrue(len(seg1) > 0)
                self.assertWithinTolerance(len(seg1),
                                           len(seg2),
                                           percentage=0.01)
            finally:
                os.unlink(path)


class ScalarIndexingTests(unittest.TestCase):

    def test_last_negative_index_matches_positive_index(self):
        for frame_rate in (8000, 44100, 48000):
            for sample_width in (1, 2, 4):
                for channels in (1, 2):
                    seg = Sine(440, sample_rate=frame_rate).to_audio_segment(100)
                    seg = seg.set_sample_width(sample_width).set_channels(channels)
                    expected = seg[len(seg) - 1]
                    self.assertEqual(len(seg[-1]), 1)
                    self.assertEqual(seg[-1].raw_data, expected.raw_data)
                    self.assertEqual(seg[-1].frame_rate, frame_rate)
                    self.assertEqual(seg[-1].sample_width, sample_width)
                    self.assertEqual(seg[-1].channels, channels)

    def test_negative_scalar_indices_match_positive_indices(self):
        seg = Sine(440).to_audio_segment(10)
        for offset in range(1, len(seg) + 1):
            self.assertEqual(seg[-offset].raw_data, seg[len(seg) - offset].raw_data)

    def test_last_negative_index_of_empty_segment_stays_empty(self):
        self.assertEqual(AudioSegment.empty()[-1].raw_data, b"")

    def test_last_negative_index_of_one_millisecond_segment(self):
        seg = Sine(440, sample_rate=8000).to_audio_segment(1)
        self.assertEqual(seg[-1].raw_data, seg[0].raw_data)
        self.assertEqual(len(seg[-1]), 1)


class OpenEndedSliceTests(unittest.TestCase):

    def test_open_ended_wav_slices_keep_partial_millisecond(self):
        # 17 stereo frames at 8 kHz: the last frame starts at 2 ms.
        segment = AudioSegment.from_wav(os.path.join(data_dir, 'partial-millisecond.wav'))
        self.assertEqual(segment[:].raw_data, segment.raw_data)
        self.assertEqual(segment[2:].raw_data, struct.pack('<hh', 17, -17))
        self.assertEqual(segment[3:].raw_data, b'')

    def test_open_ended_slice_does_not_pad_to_next_millisecond(self):
        samples = struct.pack('<7h', 1, 2, 3, 4, 5, 6, 7)
        segment = AudioSegment(samples, sample_width=2, channels=1, frame_rate=8000)
        self.assertEqual(segment[:].raw_data, samples)
        self.assertEqual(segment[:1].raw_data, samples + b'\x00\x00')


class FileAccessTests(unittest.TestCase):

    def setUp(self):
        self.mp3_path = os.path.join(data_dir, 'test1.mp3')

    def test_audio_segment_from_mp3(self):
        seg1 = AudioSegment.from_mp3(os.path.join(data_dir, 'test1.mp3'))

        with open(os.path.join(data_dir, 'test1.mp3'), 'rb') as mp3_file:
            seg2 = AudioSegment.from_mp3(mp3_file)

        self.assertEqual(len(seg1), len(seg2))
        self.assertTrue(seg1._data == seg2._data)
        self.assertTrue(len(seg1) > 0)


test1wav = test4wav = test1 = test2 = test3 = testparty = testdcoffset = None


class AudioSegmentTests(unittest.TestCase):

    def setUp(self):
        global test1, test2, test3, testparty, testdcoffset
        if not test1:
            a = os.path.join(data_dir, 'test1.mp3')
            test1 = AudioSegment.from_mp3(os.path.join(data_dir, 'test1.mp3'))
            test2 = AudioSegment.from_mp3(os.path.join(data_dir, 'test2.mp3'))
            test3 = AudioSegment.from_mp3(os.path.join(data_dir, 'test3.mp3'))
            testdcoffset = AudioSegment.from_mp3(
                os.path.join(data_dir, 'test-dc_offset.wav'))
            testparty = AudioSegment.from_mp3(
                os.path.join(data_dir, 'party.mp3'))

        self.seg1 = test1
        self.seg2 = test2
        self.seg3 = test3
        self.mp3_seg_party = testparty
        self.seg_dc_offset = testdcoffset

        self.ogg_file_path = os.path.join(data_dir, 'bach.ogg')
        self.mp4_file_path = os.path.join(data_dir, 'creative_common.mp4')
        self.mp3_file_path = os.path.join(data_dir, 'party.mp3')
        self.webm_file_path = os.path.join(data_dir, 'test5.webm')

        self.jpg_cover_path = os.path.join(data_dir, 'cover.jpg')
        self.png_cover_path = os.path.join(data_dir, 'cover.png')

    def assertWithinRange(self, val, lower_bound, upper_bound):
        self.assertTrue(lower_bound <= val <= upper_bound,
                        "%s is not in the acceptable range: %s - %s" %
                        (val, lower_bound, upper_bound))

    def assertWithinTolerance(self, val, expected, tolerance=None,
                              percentage=None):
        if percentage is not None:
            tolerance = expected * percentage
        lower_bound = expected - tolerance
        upper_bound = expected + tolerance
        self.assertWithinRange(val, lower_bound, upper_bound)

    def test_direct_instantiation_with_bytes(self):
        seg = AudioSegment(
            b'RIFF\x28\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x02\x00\x00}\x00\x00\x00\xf4\x01\x00\x04\x00\x10\x00data\x04\x00\x00\x00\x00\x00\x00\x00')
        self.assertEqual(seg.frame_count(), 1)
        self.assertEqual(seg.channels, 2)
        self.assertEqual(seg.sample_width, 2)
        self.assertEqual(seg.frame_rate, 32000)

    def test_wav_with_odd_sized_chunk_before_data(self):
        fmt = (
            b'fmt ' +
            struct.pack('<I', 16) +
            struct.pack('<HHIIHH', 1, 2, 32000, 128000, 4, 16)
        )
        junk = b'JUNK' + struct.pack('<I', 1) + b'x' + b'\0'
        pcm = b'\0\0\0\0'
        data = b'data' + struct.pack('<I', len(pcm)) + pcm
        riff_payload = b'WAVE' + fmt + junk + data
        wav_data = (
            b'RIFF' +
            struct.pack('<I', len(riff_payload)) +
            riff_payload
        )

        headers = extract_wav_headers(wav_data)

        self.assertEqual([b'fmt ', b'JUNK', b'data'],
                         [header.id for header in headers])
        seg = AudioSegment.from_wav(BytesIO(wav_data))
        self.assertEqual(seg.frame_count(), 1)
        self.assertEqual(seg.channels, 2)
        self.assertEqual(seg.sample_width, 2)
        self.assertEqual(seg.frame_rate, 32000)

    def _wav_header_with(self, offset, replacement):
        wav_data = (
            b'RIFF\x28\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x02\x00'
            b'\x00}\x00\x00\x00\xf4\x01\x00\x04\x00\x10\x00data\x04\x00'
            b'\x00\x00\x00\x00\x00\x00\x00')
        return wav_data[:offset] + replacement + wav_data[offset + len(replacement):]

    def test_wav_with_unreasonable_sample_rate_fails(self):
        wav_data = self._wav_header_with(24, struct.pack('<I', 100000000))

        with self.assertRaises(CouldntDecodeError):
            AudioSegment(wav_data)

    def test_wav_with_unreasonable_channel_count_fails(self):
        wav_data = self._wav_header_with(22, struct.pack('<H', 65535))

        with self.assertRaises(CouldntDecodeError):
            AudioSegment(wav_data)

    def test_wav_with_unreasonable_bit_depth_fails(self):
        wav_data = self._wav_header_with(34, struct.pack('<H', 65535))

        with self.assertRaises(CouldntDecodeError):
            AudioSegment(wav_data)

    def test_wav_with_many_channels_loads(self):
        import wave
        for channels in (16, 64):
            stream = BytesIO()
            writer = wave.open(stream, 'wb')
            writer.setnchannels(channels)
            writer.setsampwidth(2)
            writer.setframerate(8000)
            writer.writeframes(b'\x01\x00' * channels * 3)
            writer.close()

            seg = AudioSegment(stream.getvalue())
            self.assertEqual(seg.channels, channels)
            self.assertEqual(seg.frame_count(), 3)

    def test_wav_with_more_than_64_channels_fails(self):
        wav_data = self._wav_header_with(22, struct.pack('<H', 65))

        with self.assertRaises(CouldntDecodeError):
            AudioSegment(wav_data)

    def test_24_bit_audio(self):
        path24 = os.path.join(data_dir, 'test1-24bit.wav')
        seg24 = AudioSegment._from_safe_wav(path24)
        # The data length lies at bytes 40-44
        with open(path24, 'rb') as f:
            raw24 = f.read()
        len24 = struct.unpack("<L", raw24[40:44])[0]

        # should have been converted to 32 bit
        self.assertEqual(seg24.sample_width, 4)
        # the data length should have grown by exactly 4:3 (24 bits turn into 32 bits)
        self.assertEqual(len(seg24.raw_data) * 3, len24 * 4)

    def test_8_bit_audio(self):
        original_path = os.path.join(data_dir,'test1.wav')
        original_segment = AudioSegment.from_file(original_path)
        target_rms = original_segment.rms//2**8

        path_with_8bits = os.path.join(data_dir,'test1-8bit.wav')

        def check_8bit_segment(segment):
            self.assertWithinTolerance(segment.rms,target_rms,tolerance=0)

        # check reading directly
        check_8bit_segment(AudioSegment.from_file(path_with_8bits))

        # check using ffmpeg on it
        with open(path_with_8bits,'rb') as file_8bit:
            check_8bit_segment(AudioSegment.from_file(file_8bit))

        # check conversion from higher-width sample
        check_8bit_segment(AudioSegment.from_file(original_path).set_sample_width(1))

        # check audio export
        with NamedTemporaryFile('w+b', suffix='.wav') as tmp_file:
            original_segment.set_sample_width(1).export(tmp_file,format='wav')
            tmp_file.seek(0)
            check_8bit_segment(AudioSegment.from_file(tmp_file))

    def test_192khz_audio(self):
        test_files = [('test-192khz-16bit.wav', 16),
                      ('test-192khz-24bit.wav', 32),
                      ('test-192khz-32bit.flac', 32),
                      ('test-192khz-32bit.wav', 32),
                      ('test-192khz-64bit.wav', 64)]
        base_file, bit_depth = test_files[0]
        path = os.path.join(data_dir, base_file)
        base = AudioSegment.from_file(path)

        headers = extract_wav_headers(open(path, 'rb').read())
        data16_size = headers[-1].size
        self.assertEqual(len(base.raw_data), data16_size)
        self.assertEqual(base.frame_rate, 192000)
        self.assertEqual(base.sample_width, bit_depth / 8)

        for test_file, bit_depth in test_files[1:]:
            path = os.path.join(data_dir, test_file)
            seg = AudioSegment.from_file(path)
            self.assertEqual(seg.sample_width, bit_depth / 8)
            self.assertEqual(seg.frame_rate, 192000)
            self.assertEqual(len(seg.raw_data), len(base.raw_data) *
                             seg.sample_width / base.sample_width)
            self.assertEqual(seg.frame_rate, 192000)

    def test_concat(self):
        catted_audio = self.seg1 + self.seg2

        expected = len(self.seg1) + len(self.seg2)
        self.assertWithinTolerance(len(catted_audio), expected, 1)

    def test_append(self):
        merged1 = self.seg3.append(self.seg1, crossfade=100)
        merged2 = self.seg3.append(self.seg2, crossfade=100)

        self.assertEqual(len(merged1), len(self.seg1) + len(self.seg3) - 100)
        self.assertEqual(len(merged2), len(self.seg2) + len(self.seg3) - 100)

    def test_too_long_crossfade(self):
        s1 = self.seg1[:1000]
        s2 = self.seg2[:500]
        self.assertRaises(ValueError, lambda: s1.append(s2, crossfade=len(s1) + 10))

    def test_sum(self):
        def gen():
            yield self.seg1
            yield self.seg2
            yield self.seg3

        try:
            summed = sum(gen())
        except TypeError as e:
            if "unsupported operand" in str(e):
                self.fail("Could not sum() audio segments.")
            else:
                raise

    def test_volume_with_add_sub(self):
        quieter = self.seg1 - 6
        self.assertAlmostEqual(ratio_to_db(quieter.rms, self.seg1.rms),
                               -6,
                               places=2)

        louder = quieter + 2.5
        self.assertAlmostEqual(ratio_to_db(louder.rms, quieter.rms),
                               2.5,
                               places=2)

    def test_repeat_with_multiply(self):
        seg = self.seg1 * 3
        expected = len(self.seg1) * 3
        expected = (expected - 2, expected + 2)
        self.assertTrue(expected[0] < len(seg) < expected[1])

    def test_overlay(self):
        seg_mult = self.seg1[:5000] * self.seg2[:3000]
        seg_over = self.seg1[:5000].overlay(self.seg2[:3000], loop=True)

        self.assertEqual(len(seg_mult), len(seg_over))
        self.assertTrue(seg_mult._data == seg_over._data)

        self.assertEqual(len(seg_mult), 5000)
        self.assertEqual(len(seg_over), 5000)

    def test_overlay_times(self):
        # infinite
        seg_mult = self.seg1[:5000] * self.seg2[:3000]
        seg_over = self.seg1[:5000].overlay(self.seg2[:3000], times=99999999)
        self.assertEqual(len(seg_mult), len(seg_over))
        self.assertEqual(len(seg_over), 5000)
        self.assertTrue(seg_mult._data == seg_over._data)

        # no times, no-op
        piece = self.seg2[:1000]
        seg_manual = self.seg1[:4000]
        seg_over = self.seg1[:4000].overlay(piece, times=0)
        self.assertEqual(len(seg_manual), len(seg_over))
        self.assertEqual(len(seg_over), 4000)
        self.assertFalse(seg_mult._data == seg_over._data)

        # 1 loop
        seg_manual = self.seg1[:4000].overlay(piece, position=500)
        seg_over = self.seg1[:4000].overlay(piece, times=1)
        self.assertEqual(len(seg_manual), len(seg_over))
        self.assertEqual(len(seg_over), 4000)
        self.assertFalse(seg_mult._data == seg_over._data)

        # 2 loops
        seg_manual = self.seg1[:4000].overlay(piece, position=500) \
            .overlay(piece, position=1500)
        seg_over = self.seg1[:4000].overlay(piece, times=2)
        self.assertEqual(len(seg_manual), len(seg_over))
        self.assertEqual(len(seg_over), 4000)
        self.assertFalse(seg_mult._data == seg_over._data)

        # 3 loops
        seg_manual = self.seg1[:4000].overlay(piece, position=500) \
            .overlay(piece, position=1500).overlay(piece, position=2500)
        seg_over = self.seg1[:4000].overlay(piece, times=3)
        self.assertEqual(len(seg_manual), len(seg_over))
        self.assertEqual(len(seg_over), 4000)
        self.assertFalse(seg_mult._data == seg_over._data)

        # 4 loops (last will pass end)
        seg_manual = self.seg1[:4000].overlay(piece, position=500) \
            .overlay(piece, position=1500).overlay(piece, position=2500) \
            .overlay(piece, position=3500)
        seg_over = self.seg1[:4000].overlay(piece, times=4)
        self.assertEqual(len(seg_manual), len(seg_over))
        self.assertEqual(len(seg_over), 4000)
        self.assertFalse(seg_mult._data == seg_over._data)

        # 5 loops (last won't happen b/c past end)
        seg_manual = self.seg1[:4000].overlay(piece, position=500) \
            .overlay(piece, position=1500).overlay(piece, position=2500) \
            .overlay(piece, position=3500).overlay(piece, position=3500)
        seg_over = self.seg1[:4000].overlay(piece, times=5)
        self.assertEqual(len(seg_manual), len(seg_over))
        self.assertEqual(len(seg_over), 4000)
        self.assertFalse(seg_mult._data == seg_over._data)

        # ~infinite, same (as 4 and 5 really)
        seg_over = self.seg1[:4000].overlay(piece, times=999999999)
        self.assertEqual(len(seg_manual), len(seg_over))
        self.assertEqual(len(seg_over), 4000)
        self.assertFalse(seg_mult._data == seg_over._data)

    def test_overlay_empty_segment_does_not_loop(self):
        from pydub import audio_segment

        original_add = audio_segment.audioop.add
        calls = [0]

        def bounded_add(*args):
            calls[0] += 1
            if calls[0] > 10:
                raise AssertionError("empty overlay failed to make progress")
            return original_add(*args)

        audio_segment.audioop.add = bounded_add
        try:
            base = Sine(440).to_audio_segment(duration=10)
            for empty in (AudioSegment.empty(), base[:0], base.set_sample_width(4).set_channels(2)[:0]):
                for options in ({"loop": True}, {"times": -1}, {"times": 1000000}, {}):
                    for position in (0, 3, -3, len(base)):
                        calls[0] = 0
                        result = base.overlay(empty, position=position, **options)
                        expected, _ = AudioSegment._sync(base, empty)
                        self.assertEqual(result.raw_data, expected.raw_data)
                        self.assertEqual(result.frame_rate, expected.frame_rate)
                        self.assertEqual(result.channels, expected.channels)
                        self.assertEqual(result.sample_width, expected.sample_width)
        finally:
            audio_segment.audioop.add = original_add

        # A nonempty segment can still have a rounded millisecond length of zero.
        one_frame = base._spawn(base.raw_data[base.frame_width:2 * base.frame_width])
        self.assertEqual(len(one_frame), 0)
        self.assertNotEqual(base.overlay(one_frame).raw_data, base.raw_data)

    def test_overlay_with_gain_change(self):
        # Use overlay silence with volume change
        seg_one = self.seg1[:5000]
        seg_silent = AudioSegment.silent(duration=2000)
        seg_over = seg_one.overlay(seg_silent, gain_during_overlay=-7)

        # Manually lower first segment
        seg_one_lower = seg_one - 7
        seg_manual = seg_one_lower[:2000] + seg_one[2000:]

        self.assertEqual(len(seg_over), len(seg_manual))
        self.assertAlmostEqual(seg_over.dBFS, seg_manual.dBFS)
        self.assertEqual(len(seg_manual), 5000)
        self.assertEqual(len(seg_over), 5000)

    def test_overlay_gain_uses_synchronized_sample_width(self):
        def set_width(segment, width):
            if width != 3:
                return segment.set_sample_width(width)
            # Python 2's audioop cannot create 24-bit samples. Build packed
            # 24-bit PCM from 32-bit samples, then exercise pydub's promotion.
            data = segment.set_sample_width(4).raw_data
            data = b''.join(data[i + 1:i + 4] for i in range(0, len(data), 4))
            return AudioSegment(data=data, sample_width=3,
                                frame_rate=segment.frame_rate,
                                channels=segment.channels)

        for base_width, overlay_width in ((1, 2), (1, 3), (1, 4),
                                          (2, 3), (2, 4), (3, 4),
                                          (4, 2), (2, 2)):
            for base_channels, overlay_channels in ((1, 1), (2, 2), (1, 2)):
                for base_rate, overlay_rate in ((8000, 8000), (8000, 12000)):
                    for gain in (-6, 3):
                        base = set_width(
                            Sine(440).to_audio_segment(duration=100, volume=-12)
                            .set_frame_rate(base_rate).set_channels(base_channels),
                            base_width)
                        overlay = set_width(
                            Sine(660).to_audio_segment(duration=100, volume=-18)
                            .set_frame_rate(overlay_rate).set_channels(overlay_channels),
                            overlay_width)
                        channels = max(base.channels, overlay.channels)
                        rate = max(base.frame_rate, overlay.frame_rate)
                        width = max(base.sample_width, overlay.sample_width)
                        synced_base = (base.set_channels(channels)
                                       .set_frame_rate(rate)
                                       .set_sample_width(width))
                        synced_overlay = (overlay.set_channels(channels)
                                          .set_frame_rate(rate)
                                          .set_sample_width(width))
                        expected = synced_base.apply_gain(gain).overlay(synced_overlay)
                        actual = base.overlay(overlay, gain_during_overlay=gain)
                        self.assertEqual(actual.raw_data, expected.raw_data)
                        self.assertEqual(actual.sample_width, width)
                        self.assertEqual(actual.channels, channels)
                        self.assertEqual(actual.frame_rate, rate)

    def test_slicing(self):
        empty = self.seg1[:0]
        second_long_slice = self.seg1[:1000]
        remainder = self.seg1[1000:]

        self.assertEqual(len(empty), 0)
        self.assertEqual(len(second_long_slice), 1000)
        self.assertEqual(len(remainder), len(self.seg1) - 1000)

        last_5_seconds = self.seg1[-5000:]
        before = self.seg1[:-5000]

        self.assertEqual(len(last_5_seconds), 5000)
        self.assertEqual(len(before), len(self.seg1) - 5000)

        past_end = second_long_slice[:1500]
        self.assertTrue(second_long_slice._data == past_end._data)

    def test_slicing_by_step(self):
        audio = self.seg1[:10000]
        chunks = audio[:0]

        for chunk in audio[::1000]:
            self.assertTrue(isinstance(chunk, AudioSegment))
            self.assertEqual(len(chunk), 1000)
            chunks += chunk

        self.assertEqual(len(audio), len(chunks))

    def test_indexing(self):
        short = self.seg1[:100]

        rebuilt1 = self.seg1[:0]
        for part in short:
            rebuilt1 += part

        rebuilt2 = sum([part for part in short])

        self.assertTrue(short._data == rebuilt1._data)
        self.assertTrue(short._data == rebuilt2._data)

    def test_set_channels(self):
        mono = self.seg1.set_channels(1)
        stereo = mono.set_channels(2)

        self.assertEqual(len(self.seg1), len(mono))
        self.assertEqual(len(self.seg1), len(stereo))

        mono = self.seg2.set_channels(1)
        mono = mono.set_frame_rate(22050)

        self.assertEqual(len(mono), len(self.seg2))

        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_file:
            if sys.platform == 'win32':
                tmp_file.close()

            mono.export(tmp_file.name, 'mp3')
            monomp3 = AudioSegment.from_mp3(tmp_file.name)

            self.assertWithinTolerance(
                len(monomp3),
                len(self.seg2),
                tolerance=105
            )

            if sys.platform == 'win32':
                os.remove(tmp_file.name)

        merged = mono.append(stereo, crossfade=100)
        self.assertWithinTolerance(len(merged),
                                   len(self.seg1) + len(self.seg2) - 100,
                                   tolerance=1)

    def test_split_to_mono(self):
        seg = self.seg1
        mono_segments = seg.split_to_mono()
        seg_lchannel = mono_segments[0]
        seg_rchannel = mono_segments[1]

        self.assertEqual(len(seg_lchannel), len(seg))
        self.assertEqual(len(seg_rchannel), len(seg))

        self.assertEqual(seg_lchannel.frame_rate, seg.frame_rate)
        self.assertEqual(seg_rchannel.frame_rate, seg.frame_rate)

        self.assertEqual(seg_lchannel.frame_count(), seg.frame_count())
        self.assertEqual(seg_rchannel.frame_count(), seg.frame_count())

    def test_apply_gain_stereo(self):
        seg = self.seg1

        orig_l, orig_r = seg.split_to_mono()
        orig_dbfs_l = orig_l.dBFS
        orig_dbfs_r = orig_r.dBFS

        # for readability: infinity
        inf = float("inf")

        def assertAlmostEqual(v1, v2, **kwargs):
            if v1 in (inf, -inf):
                self.assertEqual(v1, v2)
            else:
                self.assertAlmostEqual(v1, v2, **kwargs)

        def check_stereo_gain(left_dbfs_change, right_dbfs_change):
            panned = seg.apply_gain_stereo(left_dbfs_change, right_dbfs_change)
            self.assertEqual(panned.channels, 2)

            l, r = panned.split_to_mono()
            assertAlmostEqual(l.dBFS, orig_dbfs_l + left_dbfs_change, places=2)
            assertAlmostEqual(r.dBFS, orig_dbfs_r + right_dbfs_change, places=2)

        # hard left
        check_stereo_gain(0.0, -inf)
        check_stereo_gain(0.0, -6.0)
        check_stereo_gain(0.0, 0.0)
        check_stereo_gain(-6.0, 0.0)
        check_stereo_gain(-inf, 0.0)

    def test_pan(self):
        seg = self.seg1

        orig_l, orig_r = seg.split_to_mono()
        orig_dbfs_l = orig_l.dBFS
        orig_dbfs_r = orig_r.dBFS

        # for readability: infinity
        inf = float("inf")

        def assertAlmostEqual(v1, v2, **kwargs):
            if v1 in (inf, -inf):
                self.assertEqual(v1, v2)
            else:
                self.assertAlmostEqual(v1, v2, **kwargs)

        def check_pan(pan, left_dbfs_change, right_dbfs_change):
            panned = seg.pan(pan)

            l, r = panned.split_to_mono()
            assertAlmostEqual(l.dBFS, orig_dbfs_l + left_dbfs_change, places=1)
            assertAlmostEqual(r.dBFS, orig_dbfs_r + right_dbfs_change, places=1)

        check_pan(-1.0, 3.0, -inf)
        check_pan(-0.5, 1.5, -4.65)
        check_pan(0.0, 0.0, 0.0)
        check_pan(0.5, -4.65, 1.5)
        check_pan(1.0, -inf, 3.0)

    def test_export_as_mp3(self):
        seg = self.seg1
        exported_mp3 = seg.export()
        seg_exported_mp3 = AudioSegment.from_mp3(exported_mp3)

        self.assertWithinTolerance(len(seg_exported_mp3),
                                   len(seg),
                                   percentage=0.01)

    def test_export_as_wav(self):
        seg = self.seg1
        exported_wav = seg.export(format='wav')
        seg_exported_wav = AudioSegment.from_wav(exported_wav)

        self.assertWithinTolerance(len(seg_exported_wav),
                                   len(seg),
                                   percentage=0.01)

    def test_export_as_wav_with_codec(self):
        seg = self.seg1
        exported_wav = seg.export(format='wav', codec='pcm_s32le')
        seg_exported_wav = AudioSegment.from_wav(exported_wav)

        self.assertWithinTolerance(len(seg_exported_wav),
                                   len(seg),
                                   percentage=0.01)
        self.assertEqual(seg_exported_wav.sample_width, 4)

    def test_export_as_wav_with_parameters(self):
        seg = self.seg1
        exported_wav = seg.export(format='wav', parameters=['-ar', '16000', '-ac', '1'])
        seg_exported_wav = AudioSegment.from_wav(exported_wav)

        self.assertWithinTolerance(len(seg_exported_wav),
                                   len(seg),
                                   percentage=0.01)
        self.assertEqual(seg_exported_wav.frame_rate, 16000)
        self.assertEqual(seg_exported_wav.channels, 1)

    def test_export_as_raw(self):
        seg = self.seg1
        exported_raw = seg.export(format='raw')
        seg_exported_raw = AudioSegment.from_raw(exported_raw, sample_width=seg.sample_width, frame_rate=seg.frame_rate,
                                                 channels=seg.channels)

        self.assertWithinTolerance(len(seg_exported_raw),
                                   len(seg),
                                   percentage=0.01)

    def test_export_as_raw_with_codec(self):
        seg = self.seg1
        with self.assertRaises(AttributeError):
            seg.export(format='raw', codec='pcm_s32le')

    def test_export_as_raw_with_parameters(self):
        seg = self.seg1
        with self.assertRaises(AttributeError):
            seg.export(format='raw', parameters=['-ar', '16000', '-ac', '1'])

    def test_export_as_ogg(self):
        seg = self.seg1
        exported_ogg = seg.export(format='ogg')
        seg_exported_ogg = AudioSegment.from_ogg(exported_ogg)

        self.assertWithinTolerance(len(seg_exported_ogg),
                                   len(seg),
                                   percentage=0.01)

    def test_export_forced_codec(self):
        seg = self.seg1 + self.seg2

        with NamedTemporaryFile('w+b', suffix='.ogg') as tmp_file:
            if sys.platform == 'win32':
                tmp_file.close()

            seg.export(tmp_file.name, 'ogg', codec='libvorbis')
            exported = AudioSegment.from_ogg(tmp_file.name)
            self.assertWithinTolerance(len(exported),
                                       len(seg),
                                       percentage=0.01)
            if sys.platform == 'win32':
                os.remove(tmp_file.name)

    def test_fades(self):
        seg = self.seg1[:10000]

        # 1 ms difference in the position of the end of the fade out
        inf_end = seg.fade(start=0, end=float('inf'), to_gain=-120)
        negative_end = seg.fade(start=0, end=-1, to_gain=-120)

        self.assertWithinTolerance(inf_end.rms, negative_end.rms,
                                   percentage=0.001)
        self.assertTrue(negative_end.rms <= inf_end.rms)
        self.assertTrue(inf_end.rms < seg.rms)

        self.assertEqual(len(inf_end), len(seg))

        self.assertTrue(-6 < ratio_to_db(inf_end.rms, seg.rms) < -5)

        # use a slice out of the middle to make sure there is audio
        seg = self.seg2[2000:8000]
        fade_out = seg.fade_out(1000)
        fade_in = seg.fade_in(1000)

        self.assertTrue(0 < fade_out.rms < seg.rms)
        self.assertTrue(0 < fade_in.rms < seg.rms)

        self.assertEqual(len(fade_out), len(seg))
        self.assertEqual(len(fade_in), len(seg))

        db_at_beginning = ratio_to_db(fade_in[:1000].rms, seg[:1000].rms)
        db_at_end = ratio_to_db(fade_in[-1000:].rms, seg[-1000:].rms)
        self.assertTrue(db_at_beginning < db_at_end)

        db_at_beginning = ratio_to_db(fade_out[:1000].rms, seg[:1000].rms)
        db_at_end = ratio_to_db(fade_out[-1000:].rms, seg[-1000:].rms)
        self.assertTrue(db_at_end < db_at_beginning)

    def test_reverse(self):
        seg = self.seg1
        rseg = seg.reverse()

        # the reversed audio should be exactly equal in playback duration
        self.assertEqual(len(seg), len(rseg))

        r2seg = rseg.reverse()

        # if you reverse it twice you should get an identical AudioSegment
        self.assertEqual(seg, r2seg)

    def test_normalize(self):
        seg = self.seg1
        normalized = seg.normalize(0.0)

        self.assertEqual(len(normalized), len(seg))
        self.assertTrue(normalized.rms > seg.rms)
        self.assertWithinTolerance(
            normalized.max,
            normalized.max_possible_amplitude,
            percentage=0.0001
        )

    def test_for_accidental_shortening(self):
        seg = self.mp3_seg_party
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            if sys.platform == 'win32':
                tmp_mp3_file.close()

            fd = seg.export(tmp_mp3_file.name)
            fd.close()

            for i in range(3):
                fd = AudioSegment.from_mp3(tmp_mp3_file.name).export(tmp_mp3_file.name, "mp3")
                fd.close()

            tmp_seg = AudioSegment.from_mp3(tmp_mp3_file.name)
            self.assertAlmostEqual(len(tmp_seg), len(seg), places=1)

            if sys.platform == 'win32':
                os.remove(tmp_mp3_file.name)

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_formats(self):
        seg_m4a = AudioSegment.from_file(
            os.path.join(data_dir, 'format_test.m4a'), "m4a")
        self.assertTrue(len(seg_m4a))

    def test_equal_and_not_equal(self):
        wav_file = self.seg1.export(format='wav')
        wav = AudioSegment.from_wav(wav_file)
        self.assertTrue(self.seg1 == wav)
        self.assertFalse(self.seg1 != wav)

    def test_duration(self):
        self.assertEqual(int(self.seg1.duration_seconds), 10)

        wav_file = self.seg1.export(format='wav')
        wav = AudioSegment.from_wav(wav_file)
        self.assertEqual(wav.duration_seconds, self.seg1.duration_seconds)

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_autodetect_format(self):
        aac_path = os.path.join(data_dir, 'wrong_extension.aac')
        fn = partial(AudioSegment.from_file, aac_path, "aac")
        self.assertRaises(CouldntDecodeError, fn)

        # Trying to auto detect input file format
        aac_file = AudioSegment.from_file(
            os.path.join(data_dir, 'wrong_extension.aac'))
        self.assertEqual(int(aac_file.duration_seconds), 9)

    def test_export_ogg_as_mp3(self):
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            AudioSegment.from_file(self.ogg_file_path).export(tmp_mp3_file,
                                                              format="mp3")

    def test_export_mp3_as_ogg(self):
        with NamedTemporaryFile('w+b', suffix='.ogg') as tmp_ogg_file:
            AudioSegment.from_file(self.mp3_file_path).export(tmp_ogg_file,
                                                              format="ogg")

    def test_export_webm_as_mp3(self):
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            AudioSegment.from_file(
                self.webm_file_path,
                codec="opus"
            ).export(tmp_mp3_file, format="mp3")

    def test_export_mp3_as_webm(self):
        with NamedTemporaryFile('w+b', suffix='.webm') as tmp_webm_file:
            AudioSegment.from_file(self.mp3_file_path).export(tmp_webm_file,
                                                              format="webm")

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_export_mp4_as_ogg(self):
        with NamedTemporaryFile('w+b', suffix='.ogg') as tmp_ogg_file:
            AudioSegment.from_file(self.mp4_file_path).export(tmp_ogg_file,
                                                              format="ogg")

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_export_mp4_as_mp3(self):
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            AudioSegment.from_file(self.mp4_file_path).export(tmp_mp3_file,
                                                              format="mp3")

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_export_mp4_as_wav(self):
        with NamedTemporaryFile('w+b', suffix='.wav') as tmp_wav_file:
            AudioSegment.from_file(self.mp4_file_path).export(tmp_wav_file,
                                                              format="mp3")

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_export_mp4_as_mp3_with_tags(self):
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            tags_dict = {
                'title': "The Title You Want",
                'artist': "Artist's name",
                'album': "Name of the Album"
            }
            AudioSegment.from_file(self.mp4_file_path).export(tmp_mp3_file,
                                                              format="mp3",
                                                              tags=tags_dict)

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_export_mp4_as_mp3_with_tags_raises_exception_when_tags_are_not_a_dictionary(self):
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            json = '{"title": "The Title You Want", "album": "Name of the Album", "artist": "Artist\'s name"}'
            func = partial(
                AudioSegment.from_file(self.mp4_file_path).export, tmp_mp3_file,
                format="mp3", tags=json)
            self.assertRaises(InvalidTag, func)

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_export_mp4_as_mp3_with_tags_raises_exception_when_id3version_is_wrong(self):
        tags = {'artist': 'Artist', 'title': 'Title'}
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            func = partial(
                AudioSegment.from_file(self.mp4_file_path).export,
                tmp_mp3_file,
                format="mp3",
                tags=tags,
                id3v2_version='BAD VERSION'
            )
            self.assertRaises(InvalidID3TagVersion, func)

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_export_mp3_with_tags(self):
        tags = {'artist': 'Mozart', 'title': 'The Magic Flute'}

        delete = sys.platform != 'win32'

        with NamedTemporaryFile('w+b', suffix='.mp3', delete=delete) as tmp_mp3_file:
            AudioSegment.from_file(self.mp4_file_path).export(tmp_mp3_file, format="mp3", tags=tags)

            if sys.platform == 'win32':
                tmp_mp3_file.close()

            info = mediainfo(filepath=tmp_mp3_file.name)
            info_tags = info["TAG"]

            self.assertEqual(info_tags["artist"], "Mozart")
            self.assertEqual(info_tags["title"], "The Magic Flute")

            if sys.platform == 'win32':
                os.remove(tmp_mp3_file.name)

    def test_mp3_with_jpg_cover_img(self):
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            outf = self.seg1.export(tmp_mp3_file, format="mp3", cover=self.jpg_cover_path)
            testseg = AudioSegment.from_file(outf, format="mp3")

            # should be within a 150ms and 1.5dB (not perfectly equal due to codecs)
            self.assertWithinTolerance(len(self.seg1), len(testseg), 150)
            self.assertWithinTolerance(self.seg1.dBFS, testseg.dBFS, 1.5)

    def test_mp3_with_png_cover_img(self):
        with NamedTemporaryFile('w+b', suffix='.mp3') as tmp_mp3_file:
            outf = self.seg1.export(tmp_mp3_file, format="mp3", cover=self.png_cover_path)
            testseg = AudioSegment.from_file(outf, format="mp3")

            # should be within a 150ms and 1.5dB (not perfectly equal due to codecs)
            self.assertWithinTolerance(len(self.seg1), len(testseg), 150)
            self.assertWithinTolerance(self.seg1.dBFS, testseg.dBFS, 1.5)

    def test_fade_raises_exception_when_duration_start_end_are_none(self):
        seg = self.seg1
        func = partial(seg.fade, start=1, end=1, duration=1)
        self.assertRaises(TypeError, func)

    def test_silent(self):
        seg = AudioSegment.silent(len(self.seg1))
        self.assertEqual(len(self.seg1), len(seg))
        self.assertEqual(seg.rms, 0)
        self.assertEqual(seg.frame_width, 2)

        seg_8bit = seg.set_sample_width(1)
        self.assertEqual(seg_8bit.sample_width, 1)
        self.assertEqual(seg_8bit.frame_width, 1)
        self.assertEqual(seg_8bit.rms, 0)

        seg *= self.seg1
        self.assertEqual(seg.rms, self.seg1.rms)
        self.assertEqual(len(seg), len(self.seg1))
        self.assertEqual(seg.frame_width, self.seg1.frame_width)
        self.assertEqual(seg.frame_rate, self.seg1.frame_rate)

    def test_from_mono_audiosegments(self):
        monoseg1 = self.seg1.set_channels(1)
        monoseg2 = monoseg1.reverse()
        stereo_sound = AudioSegment.from_mono_audiosegments(monoseg1, monoseg2)

        self.assertEqual(stereo_sound.channels, 2)
        self.assertEqual(stereo_sound.dBFS, monoseg1.dBFS)
        self.assertEqual(len(stereo_sound), len(monoseg1))

    def test_fade_raises_exception_when_duration_is_negative(self):
        seg = self.seg1
        func = partial(seg.fade,
                       to_gain=1,
                       from_gain=1,
                       start=None,
                       end=None,
                       duration=-1)
        self.assertRaises(InvalidDuration, func)

    def test_make_chunks(self):
        seg = self.seg1
        chunks = make_chunks(seg, 100)
        seg2 = chunks[0]
        for chunk in chunks[1:]:
            seg2 += chunk
        self.assertEqual(len(seg), len(seg2))

    def test_empty(self):
        self.assertEqual(len(self.seg1), len(self.seg1 + AudioSegment.empty()))
        self.assertEqual(len(self.seg2), len(self.seg2 + AudioSegment.empty()))
        self.assertEqual(len(self.seg3), len(self.seg3 + AudioSegment.empty()))

    def test_speedup(self):
        speedup_seg = self.seg1.speedup(2.0)

        self.assertWithinTolerance(
            len(self.seg1) / 2, len(speedup_seg), percentage=0.02)

    def test_dBFS(self):
        seg_8bit = self.seg1.set_sample_width(1)
        self.assertWithinTolerance(seg_8bit.dBFS, -18.06, tolerance=1.5)
        self.assertWithinTolerance(self.seg1.dBFS, -17.76, tolerance=1.5)
        self.assertWithinTolerance(self.seg2.dBFS, -20.78, tolerance=1.5)
        self.assertWithinTolerance(self.seg3.dBFS, -12.94, tolerance=1.5)

    def test_compress(self):
        compressed = self.seg1.compress_dynamic_range()
        self.assertWithinTolerance(self.seg1.dBFS - compressed.dBFS,
                                   10.0,
                                   tolerance=10.0)

        # Highest peak should be lower
        self.assertTrue(compressed.max < self.seg1.max)

        # average volume should be reduced
        self.assertTrue(compressed.rms < self.seg1.rms)

    @unittest.skipUnless('aac' in get_supported_decoders(),
                         "Unsupported codecs")
    def test_exporting_to_ogg_uses_default_codec_when_codec_param_is_none(self):
        delete = sys.platform != 'win32'

        with NamedTemporaryFile('w+b', suffix='.ogg', delete=delete) as tmp_ogg_file:
            AudioSegment.from_file(self.mp4_file_path).export(tmp_ogg_file, format="ogg")

            if sys.platform == 'win32':
                tmp_ogg_file.close()

            info = mediainfo(filepath=tmp_ogg_file.name)

            if sys.platform == 'win32':
                os.remove(tmp_ogg_file.name)

        self.assertEqual(info["codec_name"], "vorbis")
        self.assertEqual(info["format_name"], "ogg")

    def test_zero_length_segment(self):
        self.assertEqual(0, len(self.seg1[0:0]))

    def test_invert(self):
        s_mono = Sine(100).to_audio_segment()
        s = s_mono.set_channels(2)

        try:
            s_mono.invert_phase(channels=(1, 0))
        except Exception:
            pass
        else:
            raise Exception("AudioSegment.invert_phase() didn't catch a bad input (mono)")

        s_inv = s.invert_phase()
        self.assertFalse(s == s_inv)
        self.assertTrue(s.rms == s_inv.rms)
        self.assertTrue(s == s_inv.invert_phase())

        s_inv_right = s.invert_phase(channels=(0, 1))
        left, right = s_inv_right.split_to_mono()

        self.assertFalse(s_mono == s_inv_right)
        self.assertFalse(s_inv == s_inv_right)
        self.assertTrue(left == s_mono)
        self.assertFalse(right == s_mono)

        s_inv_left = s.invert_phase(channels=(1, 0))
        left, right = s_inv_left.split_to_mono()

        self.assertFalse(s_mono == s_inv_left)
        self.assertFalse(s_inv == s_inv_left)
        self.assertFalse(left == s_mono)
        self.assertTrue(right == s_mono)

    def test_max_dBFS(self):
        sine_0_dbfs = Sine(1000).to_audio_segment()
        sine_minus_3_dbfs = Sine(1000).to_audio_segment(volume=-3.0)
        self.assertAlmostEqual(-0.0, sine_0_dbfs.max_dBFS, 2)
        self.assertAlmostEqual(-3.0, sine_minus_3_dbfs.max_dBFS, 2)

    def test_array_type(self):
        self.assertEqual(self.seg1.array_type, "h")
        self.assertEqual(self.seg2.array_type, "h")
        self.assertEqual(self.seg3.array_type, "h")
        self.assertEqual(self.mp3_seg_party.array_type, "h")

        silence = AudioSegment.silent(50)
        self.assertEqual(silence.array_type, "h")
        self.assertEqual(silence.set_sample_width(1).array_type, "b")
        self.assertEqual(silence.set_sample_width(4).array_type, "i")

    def test_sample_array(self):
        samples = Sine(450).to_audio_segment().get_array_of_samples()
        self.assertEqual(
            list(samples[:8]),
            [0, 2099, 4190, 6263, 8311, 10325, 12296, 14217]
        )

    def test_get_dc_offset(self):
        seg = self.seg_dc_offset
        self.assertWithinTolerance(seg.get_dc_offset(), -0.16, tolerance=0.01)
        self.assertWithinTolerance(seg.get_dc_offset(1), -0.16, tolerance=0.01)
        self.assertWithinTolerance(seg.get_dc_offset(2), 0.1, tolerance=0.01)

    def test_remove_dc_offset(self):
        seg = self.seg_dc_offset

        seg1 = seg.remove_dc_offset()
        self.assertWithinTolerance(seg1.get_dc_offset(1), 0.0, tolerance=0.0001)
        self.assertWithinTolerance(seg1.get_dc_offset(2), 0.0, tolerance=0.0001)

        seg1 = seg.remove_dc_offset(1)
        self.assertWithinTolerance(seg1.get_dc_offset(1), 0.0, tolerance=0.0001)
        self.assertWithinTolerance(seg1.get_dc_offset(2), 0.1, tolerance=0.01)

        seg1 = seg.remove_dc_offset(2)
        self.assertWithinTolerance(seg1.get_dc_offset(1), -0.16, tolerance=0.01)
        self.assertWithinTolerance(seg1.get_dc_offset(2), 0.0, tolerance=0.0001)

        seg1 = seg.remove_dc_offset(channel=1, offset=(-0.06))
        self.assertWithinTolerance(seg1.get_dc_offset(1), -0.1, tolerance=0.01)

    def test_from_file_clean_fail(self):
        delete = sys.platform != 'win32'
        orig_tmpdir = gettempdir()
        new_tmpdir = mkdtemp()
        tempfile.tempdir = new_tmpdir

        with NamedTemporaryFile('w+b', suffix='.wav', delete=delete) as tmp_wav_file:
            tmp_wav_file.write("not really a wav".encode('utf-8'))
            tmp_wav_file.flush()
            self.assertRaises(CouldntDecodeError, AudioSegment.from_file, tmp_wav_file.name)
            files = os.listdir(tempfile.tempdir)
            self.assertEqual(files, [os.path.basename(tmp_wav_file.name)])

        if sys.platform == 'win32':
            os.remove(tmp_wav_file.name)

        tempfile.tempdir = orig_tmpdir
        os.rmdir(new_tmpdir)


class CompressionReleaseTests(unittest.TestCase):

    def test_release_below_threshold(self):
        for frame_rate in (8000, 44100):
            tone = Sine(440, sample_rate=frame_rate).to_audio_segment(duration=100)
            for sample_width in (1, 2, 4):
                for channels in (1, 2):
                    loud = tone.apply_gain(-6).set_sample_width(sample_width)
                    loud = loud.set_channels(channels)
                    quiet = (tone * 3).apply_gain(-24).set_sample_width(sample_width)
                    quiet = quiet.set_channels(channels)
                    original = loud + quiet
                    for release in (10, 50, 100):
                        compressed = original.compress_dynamic_range(release=release)
                        self.assertEqual(compressed[220:].raw_data, original[220:].raw_data)
                        self.assertEqual(compressed[:100].raw_data,
                                         loud.compress_dynamic_range(release=release).raw_data)
                        self.assertEqual(len(compressed.raw_data), len(original.raw_data))
                        self.assertEqual(compressed.channels, channels)
                        self.assertEqual(compressed.sample_width, sample_width)
                        self.assertEqual(compressed.frame_rate, frame_rate)

    def test_release_duration(self):
        # Constant levels make the RMS and linear release envelope exact.
        loud = AudioSegment(struct.pack('<h', 16000) * 100,
                            sample_width=2, frame_rate=1000, channels=1)
        quiet = AudioSegment(struct.pack('<h', 1000) * 200,
                             sample_width=2, frame_rate=1000, channels=1)
        attenuation = 0.75 * ratio_to_db(16000 / (32768 * db_to_float(-20)))
        for release in (10, 50, 100):
            compressed = (loud + quiet).compress_dynamic_range(attack=1, release=release)
            samples = compressed.get_array_of_samples()
            # The one-frame RMS window sees the quiet level at frame 101.
            for elapsed in (1, release // 2, release):
                remaining = attenuation * (1 - elapsed / float(release))
                expected = 1000 * db_to_float(-remaining)
                self.assertAlmostEqual(samples[100 + elapsed], expected, delta=1)
            self.assertEqual(compressed[release + 102:].raw_data,
                             (loud + quiet)[release + 102:].raw_data)

    def test_release_over_silence_and_retrigger(self):
        tone = Sine(440).to_audio_segment(duration=100)
        loud = tone.apply_gain(-6)
        quiet = tone.apply_gain(-24)
        original = loud + AudioSegment.silent(duration=200) + quiet + loud + quiet * 2
        compressed = original.compress_dynamic_range(release=50)
        self.assertEqual(compressed[300:400].raw_data, original[300:400].raw_data)
        self.assertLess(compressed[500:510].rms, original[500:510].rms)
        self.assertEqual(compressed[570:].raw_data, original[570:].raw_data)

    def test_uncompressed_controls(self):
        tone = Sine(440).to_audio_segment(duration=100)
        quiet = tone.apply_gain(-24)
        for original, ratio in ((quiet, 4), (tone, 1), (tone[:0], 4)):
            self.assertEqual(original.compress_dynamic_range(ratio=ratio).raw_data,
                             original.raw_data)


class SilenceTests(unittest.TestCase):

    def setUp(self):
        global test1wav, test4wav
        if not test1wav:
            test1wav = AudioSegment.from_wav(os.path.join(data_dir, 'test1.wav'))
        if not test4wav:
            test4wav = AudioSegment.from_wav(os.path.join(data_dir, 'test4.wav'))

        self.seg1 = test1wav
        self.seg4 = test4wav

    def test_split_on_silence_complete_silence(self):
        seg = AudioSegment.silent(5000)
        self.assertEqual( split_on_silence(seg), [] )

    def test_split_on_silence_test1(self):
        self.assertEqual(
            len(split_on_silence(self.seg1, min_silence_len=500, silence_thresh=-20)),
            3
        )
    def test_split_on_silence_no_silence(self):
        splits = split_on_silence(self.seg1, min_silence_len=5000, silence_thresh=-200, keep_silence=True)
        lens = [len(split) for split in splits]
        self.assertEqual( lens, [len(self.seg1)] )

    def test_detect_completely_silent_segment(self):
        seg = AudioSegment.silent(5000)
        silent_ranges = detect_silence(seg, min_silence_len=1000, silence_thresh=-20)
        self.assertEqual(silent_ranges, [[0, 5000]])

    def test_detect_tight_silent_segment(self):
        seg = AudioSegment.silent(1000)
        silent_ranges = detect_silence(seg, min_silence_len=1000, silence_thresh=-20)
        self.assertEqual(silent_ranges, [[0, 1000]])

    def test_detect_too_long_silence(self):
        seg = AudioSegment.silent(3000)
        silent_ranges = detect_silence(seg, min_silence_len=5000, silence_thresh=-20)
        self.assertEqual(silent_ranges, [])

    def test_detect_silence_seg1(self):
        silent_ranges = detect_silence(self.seg1, min_silence_len=500, silence_thresh=-20)
        self.assertEqual(silent_ranges, [[0, 775], [3141, 4033], [5516, 6051]])

    def test_detect_silence_seg1_with_seek_split(self):
        silent_ranges = detect_silence(self.seg1, min_silence_len=500, silence_thresh=-20,
                                       seek_step=10)
        self.assertEqual(silent_ranges, [[0, 770], [3150, 4030], [5520, 6050]])

    def test_realistic_audio(self):
        silent_ranges = detect_silence(self.seg4, min_silence_len=1000, silence_thresh=self.seg4.dBFS)

        prev_end = -1
        for start, end in silent_ranges:
            self.assertTrue(start > prev_end)
            prev_end = end


class GeneratorTests(unittest.TestCase):

    def test_with_smoke(self):
        Sine(440).to_audio_segment()
        Square(440).to_audio_segment()
        Triangle(440).to_audio_segment()

        Pulse(440, duty_cycle=0.75).to_audio_segment()
        Sawtooth(440, duty_cycle=0.75).to_audio_segment()

        WhiteNoise().to_audio_segment()

    def test_loudness(self):
        sine_dbfs = Sine(440).to_audio_segment().dBFS
        square_dbfs = Square(440).to_audio_segment().dBFS
        white_noise_dbfs = WhiteNoise().to_audio_segment().dBFS

        self.assertAlmostEqual(sine_dbfs, -3.0, places=1)
        self.assertAlmostEqual(square_dbfs, 0.0, places=1)
        self.assertAlmostEqual(white_noise_dbfs, -5, places=0)

    def test_duration(self):
        one_sec = Sine(440).to_audio_segment(duration=1000)
        five_sec = Sine(440).to_audio_segment(duration=5000)
        half_sec = Sine(440).to_audio_segment(duration=500)

        self.assertAlmostEqual(len(one_sec), 1000)
        self.assertAlmostEqual(len(five_sec), 5000)
        self.assertAlmostEqual(len(half_sec), 500)


class NoConverterTests(unittest.TestCase):

    def setUp(self):
        self.wave_file = os.path.join(data_dir, 'test1.wav')
        self.wave24_file = os.path.join(data_dir, 'test1-24bit.wav')
        self.wave_empty = os.path.join(data_dir, 'test1_empty.wav')
        self.mp3_file = os.path.join(data_dir, 'test1.mp3')
        self.raw_file = os.path.join(data_dir, 'test1.raw')
        AudioSegment.converter = "definitely-not-a-path-to-anything-asdjklqwop"

    def tearDown(self):
        AudioSegment.converter = get_encoder_name()

    def test_opening_wav_file(self):
        seg = AudioSegment.from_wav(self.wave_file)
        self.assertTrue(len(seg) > 1000)

        seg = AudioSegment.from_file(self.wave_file)
        self.assertTrue(len(seg) > 1000)

        seg = AudioSegment.from_file(self.wave_file, "wav")
        self.assertTrue(len(seg) > 1000)

        seg = AudioSegment.from_file(self.wave_file, format="wav")
        self.assertTrue(len(seg) > 1000)

    def test_opening_wav24_file(self):
        seg = AudioSegment.from_wav(self.wave24_file)
        self.assertTrue(len(seg) > 1000)

        seg = AudioSegment.from_file(self.wave24_file)
        self.assertTrue(len(seg) > 1000)

        seg = AudioSegment.from_file(self.wave24_file, "wav")
        self.assertTrue(len(seg) > 1000)

        seg = AudioSegment.from_file(self.wave24_file, format="wav")
        self.assertTrue(len(seg) > 1000)

    def test_opening_raw_file(self):
        seg = AudioSegment.from_raw(self.raw_file, sample_width=2, frame_rate=32000, channels=2)
        self.assertTrue(len(seg) > 1000)

        seg = AudioSegment.from_file(self.raw_file, "raw", sample_width=2, frame_rate=32000, channels=2)
        self.assertTrue(len(seg) > 1000)

        seg = AudioSegment.from_file(self.raw_file, format="raw", sample_width=2, frame_rate=32000, channels=2)
        self.assertTrue(len(seg) > 1000)

    def test_opening_raw_file_with_missing_args_fails(self):
        func = partial(AudioSegment.from_raw, self.raw_file)
        self.assertRaises(KeyError, func)

    def test_opening_mp3_file_fails(self):
        func = partial(AudioSegment.from_mp3, self.mp3_file)
        self.assertRaises(OSError, func)

        func = partial(AudioSegment.from_file, self.mp3_file)
        self.assertRaises(OSError, func)

        func = partial(AudioSegment.from_file, self.mp3_file, "mp3")
        self.assertRaises(OSError, func)

        func = partial(AudioSegment.from_file, self.mp3_file, format="mp3")
        self.assertRaises(OSError, func)

    def test_opening_mp3_file_with_unset_converter_has_context(self):
        AudioSegment.converter = None
        func = partial(AudioSegment.from_file, self.mp3_file, format="mp3")

        with self.assertRaisesRegex(OSError, "AudioSegment.converter is not set"):
            func()

    def test_init_AudioSegment_data_buffer(self):
        seg = AudioSegment(data="\0" * 34, sample_width=2, frame_rate=4, channels=1)

        self.assertEqual(seg.duration_seconds, 4.25)

        self.assertEqual(seg.sample_width, 2)

        self.assertEqual(seg.frame_rate, 4)

    def test_init_AudioSegment_data_buffer_with_missing_args_fails(self):
        func = partial(AudioSegment, data="\0" * 16, sample_width=2, frame_rate=2)
        self.assertRaises(MissingAudioParameter, func)

        func = partial(AudioSegment, data="\0" * 16, sample_width=2, channels=1)
        self.assertRaises(MissingAudioParameter, func)

        func = partial(AudioSegment, data="\0" * 16, frame_rate=2, channels=1)
        self.assertRaises(MissingAudioParameter, func)

    def test_init_AudioSegment_data_buffer_with_bad_values_fails(self):
        func = partial(AudioSegment, data="\0" * 14, sample_width=4, frame_rate=2, channels=1)
        self.assertRaises(ValueError, func)

    def test_exporting(self):
        seg = AudioSegment.from_wav(self.wave_file)
        exported = AudioSegment.from_wav(seg.export(format="wav"))

        self.assertEqual(len(exported), len(seg))

    def test_opening_empty_wav_file(self):
        seg = AudioSegment.from_wav(self.wave_empty)
        self.assertTrue(len(seg) == 0)

        seg = AudioSegment.from_file(self.wave_empty)
        self.assertTrue(len(seg) == 0)

        seg = AudioSegment.from_file(self.wave_empty, "wav")
        self.assertTrue(len(seg) == 0)

        seg = AudioSegment.from_file(self.wave_empty, format="wav")
        self.assertTrue(len(seg) == 0)


class EmptyFilterTests(unittest.TestCase):

    def assert_empty_preserved(self, source, filtered):
        self.assertEqual(filtered.raw_data, b'')
        self.assertEqual(filtered.frame_count(), 0)
        self.assertEqual(filtered.channels, source.channels)
        self.assertEqual(filtered.sample_width, source.sample_width)
        self.assertEqual(filtered.frame_rate, source.frame_rate)

    def empty_segments(self):
        yield AudioSegment.empty()
        for rate in (8000, 44100):
            for width in (1, 2, 4):
                for channels in (1, 2, 6):
                    yield AudioSegment(
                        b'', sample_width=width, frame_rate=rate,
                        channels=channels)
        yield Sine(200).to_audio_segment(duration=10)[5:5]

    def scipy_filters(self):
        # Importing optional effects registers methods globally. Restore them
        # immediately so the rest of the suite still uses the built-in filters.
        missing = object()
        names = ('low_pass_filter', 'high_pass_filter', 'band_pass_filter', '_eq', 'eq')
        original = dict((name, getattr(AudioSegment, name, missing)) for name in names)
        try:
            __import__('scipy')
        except ImportError:
            self.skipTest('scipy is not installed')
        try:
            from pydub import scipy_effects
        finally:
            for name, value in original.items():
                if value is missing:
                    if hasattr(AudioSegment, name):
                        delattr(AudioSegment, name)
                else:
                    setattr(AudioSegment, name, value)
        return (
            partial(scipy_effects.low_pass_filter, cutoff_freq=1000),
            partial(scipy_effects.high_pass_filter, cutoff_freq=1000),
            partial(scipy_effects.band_pass_filter,
                    low_cutoff_freq=100, high_cutoff_freq=2000),
        )

    def test_builtin_empty_filters(self):
        from pydub import effects
        for effect in (effects.low_pass_filter, effects.high_pass_filter):
            for seg in self.empty_segments():
                self.assert_empty_preserved(seg, effect(seg, 1000))

    def test_builtin_empty_filters_still_validate_cutoff(self):
        from pydub import effects
        for effect in (effects.low_pass_filter, effects.high_pass_filter):
            with self.assertRaises(ZeroDivisionError):
                effect(AudioSegment.empty(), 0)

    def test_builtin_submillisecond_filters_are_not_skipped(self):
        from pydub import effects
        seg = AudioSegment(struct.pack('<hh', 1000, 3000),
                           sample_width=2, frame_rate=48000, channels=1)
        self.assertEqual(len(seg), 0)
        for effect in (effects.low_pass_filter, effects.high_pass_filter):
            filtered = effect(seg, 1000)
            self.assertEqual(filtered.frame_count(), 2)
            self.assertNotEqual(filtered.raw_data, seg.raw_data)

    def test_scipy_empty_filters(self):
        for effect in self.scipy_filters():
            for seg in self.empty_segments():
                # Default AudioSegment.empty() has rate 1, so use a valid rate.
                if seg.frame_rate == 1:
                    seg = seg.set_frame_rate(8000)
                self.assert_empty_preserved(seg, effect(seg))

    def test_scipy_empty_filters_still_validate_cutoff(self):
        filters = self.scipy_filters()
        seg = AudioSegment.silent(duration=0, frame_rate=8000)
        for effect in filters:
            invalid = effect.keywords.copy()
            key = 'cutoff_freq' if 'cutoff_freq' in invalid else 'high_cutoff_freq'
            invalid[key] = 5000
            with self.assertRaises(ValueError):
                effect.func(seg, **invalid)

    def test_scipy_submillisecond_filters_are_not_skipped(self):
        seg = AudioSegment(struct.pack('<hh', 1000, 3000),
                           sample_width=2, frame_rate=48000, channels=1)
        self.assertEqual(len(seg), 0)
        for effect in self.scipy_filters():
            filtered = effect(seg)
            self.assertEqual(filtered.frame_count(), 2)
            self.assertNotEqual(filtered.raw_data, seg.raw_data)


class ExtensibleWavTests(unittest.TestCase):
    @staticmethod
    def wav_bytes(raw, channels=1, bits=32, subtype=1, cb_size=22,
                  extension_length=24, extensible=True):
        frame_width = channels * bits // 8
        fmt = struct.pack('<HHIIHH', 0xfffe if extensible else subtype,
                          channels, 8000, 8000 * frame_width, frame_width, bits)
        if extensible:
            guid = uuid.UUID('000000%02x-0000-0010-8000-00aa00389b71' % subtype)
            extension = struct.pack('<HHI', cb_size, bits, 0) + guid.bytes_le
            extension += b'\x00' * max(0, extension_length - len(extension))
            fmt += extension[:extension_length]
        chunks = b'fmt ' + struct.pack('<I', len(fmt)) + fmt
        if subtype == 3:
            chunks += b'fact' + struct.pack('<II', 4, len(raw) // frame_width)
        chunks += b'data' + struct.pack('<I', len(raw)) + raw
        return b'RIFF' + struct.pack('<I', len(chunks) + 4) + b'WAVE' + chunks

    def test_float_subtypes_rejected_by_native_reader(self):
        for bits, sample_format in ((32, 'f'), (64, 'd')):
            raw = struct.pack('<' + sample_format * 6, -0.75, -0.25, 0, 0.25, 0.75, 0.5)
            self.assertRaises(CouldntDecodeError, AudioSegment,
                              self.wav_bytes(raw, bits=bits, subtype=3))

    def test_float_samples_use_decoder(self):
        for channels in (1, 2, 6):
            samples = [-0.75, -0.25, 0, 0.25, 0.75, 0.5] * (20 * channels)
            raw = struct.pack('<' + 'f' * len(samples), *samples)
            for extensible in (False, True):
                wav = self.wav_bytes(raw, channels=channels, subtype=3,
                                     extensible=extensible)
                seg = AudioSegment.from_wav(BytesIO(wav))
                self.assertEqual(list(seg.get_array_of_samples()),
                                 [int(sample * 2**31) for sample in samples])
                self.assertEqual(seg.channels, channels)
                self.assertEqual(seg.sample_width, 4)
                self.assertEqual(seg.frame_rate, 8000)
                self.assertEqual(seg.frame_count(), 120)

    def test_pcm_subtype_stays_on_native_path(self):
        for channels in (1, 2, 6):
            samples = [-50, -7, 0, 1, 32, 49] * channels
            for bits in (8, 16, 24, 32):
                if bits == 8:
                    raw = bytes(bytearray(sample + 128 for sample in samples))
                else:
                    raw = b''.join(struct.pack('<i', sample)[:bits // 8]
                                   for sample in samples)
                seg = AudioSegment(self.wav_bytes(raw, channels=channels, bits=bits))
                standard = AudioSegment(self.wav_bytes(raw, channels=channels,
                                                      bits=bits, extensible=False))
                self.assertEqual(seg.raw_data, standard.raw_data)
                if bits != 24:
                    self.assertEqual(list(seg.get_array_of_samples()), samples)
                self.assertEqual(seg.channels, channels)
                self.assertEqual(seg.frame_count(), 6)

        extended = self.wav_bytes(b'\x00' * 8, cb_size=24, extension_length=26)
        self.assertEqual(AudioSegment(extended).raw_data, b'\x00' * 8)

    def test_entire_subtype_guid_is_checked(self):
        wav = self.wav_bytes(b'\x00' * 8)
        # Keep the PCM format number but change the final GUID byte.
        pcm_guid = uuid.UUID('00000001-0000-0010-8000-00aa00389b71').bytes_le
        changed_guid = uuid.UUID('00000001-0000-0010-8000-00aa00389b72').bytes_le
        self.assertRaises(CouldntDecodeError, AudioSegment,
                          wav.replace(pcm_guid, changed_guid))

    def test_short_extensions_rejected(self):
        for length in (0, 2, 8, 23):
            self.assertRaises(CouldntDecodeError, AudioSegment,
                              self.wav_bytes(b'\x00' * 8, extension_length=length))
        for cb_size in (0, 21, 23):
            self.assertRaises(CouldntDecodeError, AudioSegment,
                              self.wav_bytes(b'\x00' * 8, cb_size=cb_size))
        # The fmt chunk still declares 40 bytes, but its payload is truncated.
        self.assertRaises(CouldntDecodeError, AudioSegment,
                          self.wav_bytes(b'\x00' * 8)[:38])


class PCM24ConversionTests(unittest.TestCase):
    samples = [-8388608, -8388607, -65536, -32768, -257, -256,
               -255, -128, -7, -1, 0, 1, 7, 255, 256, 257, 32767, 8388607]

    def pcm(self, channels):
        values = self.samples * channels
        raw = b''.join(struct.pack('<i', value)[:3] for value in values)
        expected = struct.pack('<' + 'i' * len(values),
                               *[value * 256 for value in values])
        return raw, expected

    def assert_pcm(self, seg, channels, expected):
        self.assertEqual(seg.raw_data, expected)
        self.assertEqual(seg.sample_width, 4)
        self.assertEqual(seg.frame_width, 4 * channels)
        self.assertEqual(seg.channels, channels)
        self.assertEqual(seg.frame_rate, 8000)
        self.assertEqual(seg.frame_count(), len(self.samples))

    def test_raw_samples(self):
        for channels in (1, 2, 6):
            raw, expected = self.pcm(channels)
            seg = AudioSegment(raw, sample_width=3, frame_rate=8000, channels=channels)
            self.assert_pcm(seg, channels, expected)

    def test_wav_samples(self):
        import wave
        for channels in (1, 2, 6):
            raw, expected = self.pcm(channels)
            stream = BytesIO()
            writer = wave.open(stream, 'wb')
            writer.setparams((channels, 3, 8000, 0, 'NONE', 'not compressed'))
            writer.writeframes(raw)
            writer.close()
            self.assert_pcm(AudioSegment.from_wav(BytesIO(stream.getvalue())),
                            channels, expected)

    def test_matches_ffmpeg(self):
        import subprocess
        for channels in (1, 2, 6):
            raw, expected = self.pcm(channels)
            process = subprocess.Popen(
                [AudioSegment.converter, '-v', 'error', '-f', 's24le',
                 '-ar', '8000', '-ac', str(channels), '-i', 'pipe:0',
                 '-f', 's32le', 'pipe:1'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            converted, errors = process.communicate(raw)
            self.assertEqual(process.returncode, 0, errors)
            self.assertEqual(converted, expected)
            seg = AudioSegment(raw, sample_width=3, frame_rate=8000, channels=channels)
            self.assert_pcm(seg, channels, converted)


class WavExportWithTagsTests(unittest.TestCase):

    def test_tags_are_written_and_sample_width_is_kept(self):
        from pydub.utils import mediainfo_json

        base = Sine(440).to_audio_segment(duration=100)
        for sample_width in (1, 2, 4):
            seg = base.set_sample_width(sample_width)
            with NamedTemporaryFile('w+b', suffix='.wav', delete=False) as tmp:
                path = tmp.name
            try:
                seg.export(path, format='wav',
                           tags={'title': 'pydub', 'artist': 'jiaaro'}).close()

                tags = mediainfo_json(path)['format'].get('tags', {})
                tags = dict((key.lower(), value) for key, value in tags.items())
                self.assertEqual(tags.get('title'), 'pydub')
                self.assertEqual(tags.get('artist'), 'jiaaro')

                exported = AudioSegment.from_wav(path)
                self.assertEqual(exported.sample_width, sample_width)
                self.assertEqual(exported.channels, seg.channels)
                self.assertEqual(exported.frame_rate, seg.frame_rate)
                self.assertEqual(exported.raw_data, seg.raw_data)
            finally:
                os.unlink(path)


class NoWindowTests(unittest.TestCase):
    """PYDUB_NO_WINDOW=1 must work on every platform (it only has an
    effect on Windows)."""

    def setUp(self):
        from unittest import mock
        from pydub import audio_segment, utils
        for module in (audio_segment, utils):
            patcher = mock.patch.object(module, 'NO_WINDOW', True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_creation_flag(self):
        from pydub import utils
        if sys.platform == 'win32':
            self.assertEqual(utils.CREATE_NO_WINDOW, 0x08000000)
        else:
            self.assertEqual(utils.CREATE_NO_WINDOW, 0)

    def test_probe_decode_and_export(self):
        from pydub.utils import mediainfo_json
        mp3_file = os.path.join(data_dir, 'test1.mp3')

        info = mediainfo_json(mp3_file)
        self.assertIn('audio', [s['codec_type'] for s in info['streams']])

        seg = AudioSegment.from_file(mp3_file)[:500]
        self.assertEqual(len(seg), 500)
        seg = AudioSegment.from_file_using_temporary_files(mp3_file)[:500]
        self.assertEqual(len(seg), 500)

        exported = seg.export(format='mp3')
        try:
            self.assertGreater(len(exported.read()), 0)
        finally:
            exported.close()


class MidSideTests(unittest.TestCase):
    """stereo_to_ms / ms_to_stereo used to raise NameError (no AudioSegment
    in pydub.utils)."""

    def setUp(self):
        self.left = Sine(440).to_audio_segment(duration=100, volume=-12)
        self.right = Sine(660).to_audio_segment(duration=100, volume=-18)
        self.stereo = AudioSegment.from_mono_audiosegments(self.left,
                                                           self.right)

    def test_stereo_to_ms(self):
        from pydub.utils import stereo_to_ms
        ms = stereo_to_ms(self.stereo)
        self.assertEqual(ms.channels, 2)
        self.assertEqual(ms.frame_count(), self.stereo.frame_count())
        mid, side = ms.split_to_mono()
        self.assertEqual(mid.raw_data, self.left.overlay(self.right).raw_data)
        self.assertEqual(side.raw_data,
                         self.left.overlay(self.right.invert_phase()).raw_data)

    def test_ms_to_stereo_round_trip(self):
        from pydub.utils import ms_to_stereo, stereo_to_ms
        stereo = ms_to_stereo(stereo_to_ms(self.stereo))
        self.assertEqual(stereo.channels, 2)
        self.assertEqual(stereo.frame_count(), self.stereo.frame_count())
        # (L+R) + (L-R) = 2L, then -3 dB: each channel ends up about 3 dB louder
        expected_gain = ratio_to_db(2 * db_to_float(-3))
        left, right = stereo.split_to_mono()
        self.assertAlmostEqual(left.dBFS - self.left.dBFS, expected_gain, delta=0.1)
        self.assertAlmostEqual(right.dBFS - self.right.dBFS, expected_gain, delta=0.1)


class FadeBoundsTests(unittest.TestCase):

    def setUp(self):
        self.seg = Sine(440).to_audio_segment(duration=300, volume=-6)

    def whole_fade(self, **gains):
        return self.seg.fade(start=0, end=len(self.seg), **gains)

    def test_fade_out_longer_than_segment(self):
        # used to return a segment three times as long
        for duration in (len(self.seg) + 1, 5000):
            faded = self.seg.fade_out(duration)
            self.assertEqual(faded.frame_count(), self.seg.frame_count())
            self.assertEqual(faded.raw_data, self.whole_fade(to_gain=-120).raw_data)
            self.assertLess(faded[-20:].rms, faded[:20].rms)

    def test_fade_in_longer_than_segment(self):
        for duration in (len(self.seg) + 1, 5000):
            faded = self.seg.fade_in(duration)
            self.assertEqual(faded.frame_count(), self.seg.frame_count())
            self.assertEqual(faded.raw_data, self.whole_fade(from_gain=-120).raw_data)
            self.assertLess(faded[:20].rms, faded[-20:].rms)

    def test_fade_without_start_and_end_covers_whole_segment(self):
        # used to raise TypeError
        self.assertEqual(self.seg.fade(to_gain=-120).raw_data,
                         self.whole_fade(to_gain=-120).raw_data)
        self.assertEqual(self.seg.fade(from_gain=-120).raw_data,
                         self.whole_fade(from_gain=-120).raw_data)

    def test_fade_with_only_duration_starts_at_beginning(self):
        self.assertEqual(self.seg.fade(to_gain=-120, duration=100).raw_data,
                         self.seg.fade(to_gain=-120, start=0, end=100).raw_data)

    def test_positions_outside_segment_are_clamped(self):
        self.assertEqual(self.seg.fade(to_gain=-120, start=-5000, end=100).raw_data,
                         self.seg.fade(to_gain=-120, start=0, end=100).raw_data)
        self.assertEqual(self.seg.fade(to_gain=-120, start=100, end=5000).raw_data,
                         self.seg.fade(to_gain=-120, start=100).raw_data)
        faded = self.seg.fade(to_gain=-120, end=-5000)
        self.assertEqual(faded.frame_count(), self.seg.frame_count())

    def test_zero_length_fade(self):
        faded = self.seg.fade(to_gain=-6, start=100, duration=0)
        self.assertEqual(faded.frame_count(), self.seg.frame_count())
        self.assertEqual(faded[:100].raw_data, self.seg[:100].raw_data)
        self.assertEqual(faded[100:].raw_data,
                         self.seg[100:].apply_gain(-6).raw_data)


class RemoveDcOffsetClippingTests(unittest.TestCase):

    @staticmethod
    def segment(samples, sample_width, channels=1):
        code = {1: 'b', 2: 'h', 4: 'i'}[sample_width]
        data = struct.pack('<%d%s' % (len(samples), code), *samples)
        return AudioSegment(data, sample_width=sample_width, frame_rate=8000,
                            channels=channels)

    @staticmethod
    def limits(sample_width):
        maximum = (1 << (8 * sample_width - 1)) - 1
        return -maximum - 1, maximum

    def test_given_offset_clips_instead_of_wrapping(self):
        for sample_width in (1, 2, 4):
            minimum, maximum = self.limits(sample_width)
            samples = [maximum, maximum // 2, 0, minimum // 2, minimum]
            seg = self.segment(samples, sample_width)
            shift = int(round(0.5 * seg.max_possible_amplitude))

            result = seg.remove_dc_offset(offset=-0.5)

            self.assertEqual(list(result.get_array_of_samples()),
                             [min(s + shift, maximum) for s in samples])

    def test_measured_offset_clips_instead_of_wrapping(self):
        from pydub.utils import audioop
        for sample_width in (1, 2, 4):
            minimum, maximum = self.limits(sample_width)
            samples = [minimum] * 3 + [maximum]
            seg = self.segment(samples, sample_width)
            shift = -audioop.avg(seg.raw_data, sample_width)

            result = seg.remove_dc_offset()

            values = list(result.get_array_of_samples())
            self.assertEqual(values[-1], maximum)
            self.assertEqual(values[:3], [minimum + shift] * 3)

    def test_one_channel_of_stereo(self):
        minimum, maximum = self.limits(2)
        left = [maximum, 0, minimum]
        right = [1000, -1000, 0]
        stereo = self.segment([v for frame in zip(left, right) for v in frame],
                              2, channels=2)

        result = stereo.remove_dc_offset(channel=1, offset=-0.5)

        values = list(result.get_array_of_samples())
        self.assertEqual(values[0::2], [maximum, 16384, -16384])
        self.assertEqual(values[1::2], right)


class FilterTests(unittest.TestCase):

    def setUp(self):
        global test1wav
        if not test1wav:
            test1wav = AudioSegment.from_wav(os.path.join(data_dir, 'test1.wav'))

        self.seg1 = test1wav

    def test_highpass_works_on_multichannel_segments(self):
        self.assertEqual(self.seg1.channels, 2)
        less_bass = self.seg1.high_pass_filter(800)
        self.assertTrue(less_bass.dBFS < self.seg1.dBFS)

    def test_highpass_filter_reduces_loudness(self):
        s = Square(200).to_audio_segment()
        less_bass = s.high_pass_filter(400)
        self.assertTrue(less_bass.dBFS < s.dBFS)

    def test_highpass_filter_cutoff_frequency(self):
        # A Sine wave should not be affected by a HPF 3 octaves lower
        s = Sine(800).to_audio_segment()
        less_bass = s.high_pass_filter(100)
        self.assertAlmostEqual(less_bass.dBFS, s.dBFS, places=0)

    def test_lowpass_filter_reduces_loudness(self):
        s = Square(200).to_audio_segment()
        less_treble = s.low_pass_filter(400)
        self.assertTrue(less_treble.dBFS < s.dBFS)

    def test_lowpass_filter_cutoff_frequency(self):
        # A Sine wave should not be affected by a LPF 3 octaves Higher
        s = Sine(100).to_audio_segment()
        less_treble = s.low_pass_filter(800)
        self.assertAlmostEqual(less_treble.dBFS, s.dBFS, places=0)


class PartialAudioSegmentLoadTests(unittest.TestCase):

    def setUp(self):
        self.wave_path_str = os.path.join(data_dir, 'test1.wav')
        self.mp3_path_str = os.path.join(data_dir, 'test1.mp3')
        self.raw_path_str = os.path.join(data_dir, 'test1.raw')

    def tearDown(self):
        AudioSegment.converter = get_encoder_name()

    def test_partial_load_duration_equals_cropped_mp3_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.mp3_path_str)[:1000]
        partial_seg2 = AudioSegment.from_file(self.mp3_path_str, duration=1.)
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)

    def test_partial_load_start_second_equals_cropped_mp3_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.mp3_path_str)[1000:]
        partial_seg2 = AudioSegment.from_file(self.mp3_path_str, start_second=1.)[0:]
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)

    def test_partial_load_start_second_and_duration_equals_cropped_mp3_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.mp3_path_str)[1000:2000]
        partial_seg2 = AudioSegment.from_file(self.mp3_path_str, start_second=1., duration=1.)
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)

    def test_partial_load_duration_equals_cropped_wav_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.wave_path_str)[:1000]
        partial_seg2 = AudioSegment.from_file(self.wave_path_str, duration=1.)
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)

    def test_partial_load_start_second_equals_cropped_wav_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.wave_path_str)[1000:]
        partial_seg2 = AudioSegment.from_file(self.wave_path_str, start_second=1.)[0:]
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)

    def test_partial_load_start_second_and_duration_equals_cropped_wav_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.wave_path_str)[1000:2000]
        partial_seg2 = AudioSegment.from_file(self.wave_path_str, start_second=1., duration=1.)
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)

    def test_partial_load_duration_equals_cropped_raw_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.raw_path_str, format="raw", sample_width=2, frame_rate=32000, channels=2)[:1000]
        partial_seg2 = AudioSegment.from_file(self.raw_path_str, format="raw", sample_width=2, frame_rate=32000, channels=2, duration=1.)
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)

    def test_partial_load_start_second_equals_cropped_raw_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.raw_path_str, format="raw", sample_width=2, frame_rate=32000, channels=2)[1000:]
        partial_seg2 = AudioSegment.from_file(self.raw_path_str, format="raw", sample_width=2, frame_rate=32000, channels=2, start_second=1.)[0:]
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)

    def test_partial_load_start_second_and_duration_equals_cropped_raw_audio_segment(self):
        partial_seg1 = AudioSegment.from_file(self.raw_path_str, format="raw", sample_width=2, frame_rate=32000, channels=2)[1000:2000]
        partial_seg2 = AudioSegment.from_file(self.raw_path_str, format="raw", sample_width=2, frame_rate=32000, channels=2, start_second=1., duration=1.)
        self.assertEqual(len(partial_seg1), len(partial_seg2))
        self.assertEqual(partial_seg1._data, partial_seg2._data)


class MultiChannelToMonoTests(unittest.TestCase):

    def check_downmix(self, sample_width, channels):
        minimum = -(1 << (sample_width * 8 - 1))
        maximum = -minimum - 1
        frames = [
            [minimum] * channels,
            [maximum] * channels,
            [-1] * (channels - 1) + [channels - 1],
            [1] * channels,
            [0] * channels,
        ]
        samples = [sample for frame in frames for sample in frame]
        format = '<' + {1: 'b', 2: 'h', 4: 'i'}[sample_width] * len(samples)
        raw_data = struct.pack(format, *samples)
        source = AudioSegment(raw_data, sample_width=sample_width,
                              frame_rate=8000, channels=channels)

        mono = source.set_channels(1)

        self.assertEqual(list(mono.get_array_of_samples()),
                         [sum(frame) // channels for frame in frames])
        self.assertEqual(mono.channels, 1)
        self.assertEqual(mono.sample_width, sample_width)
        self.assertEqual(mono.frame_width, sample_width)
        self.assertEqual(mono.frame_rate, source.frame_rate)
        self.assertEqual(mono.frame_count(), source.frame_count())
        self.assertEqual(source.raw_data, raw_data)

    def test_downmix_8_bit(self):
        for channels in (3, 4, 6):
            self.check_downmix(1, channels)

    def test_downmix_16_bit(self):
        for channels in (3, 4, 6):
            self.check_downmix(2, channels)

    def test_downmix_32_bit(self):
        for channels in (3, 4, 6):
            self.check_downmix(4, channels)

    def test_empty_downmix(self):
        for sample_width in (1, 2, 4):
            for channels in (3, 4, 6):
                source = AudioSegment(b'', sample_width=sample_width,
                                      frame_rate=8000, channels=channels)
                mono = source.set_channels(1)
                self.assertEqual(mono.raw_data, b'')
                self.assertEqual(mono.channels, 1)
                self.assertEqual(mono.sample_width, sample_width)
                self.assertEqual(mono.frame_rate, source.frame_rate)


class NeutralSpeedupTests(unittest.TestCase):
    def assert_unchanged(self, seg, **kwargs):
        original_data = seg.raw_data
        for speed in (1, 1.0):
            result = seg.speedup(playback_speed=speed, **kwargs)
            self.assertEqual(result.raw_data, original_data)
            self.assertEqual(result.frame_count(), seg.frame_count())
            self.assertEqual(result.frame_rate, seg.frame_rate)
            self.assertEqual(result.sample_width, seg.sample_width)
            self.assertEqual(result.channels, seg.channels)
            self.assertEqual(seg.raw_data, original_data)

    def test_empty_audio(self):
        self.assert_unchanged(AudioSegment.empty())

    def test_short_audio(self):
        for frame_count in (1, 400, 1200):
            data = struct.pack('<' + 'h' * frame_count, *range(frame_count))
            seg = AudioSegment(data, sample_width=2, frame_rate=8000, channels=1)
            self.assert_unchanged(seg)

    def test_sample_formats_and_channels(self):
        for sample_width, sample_format in ((1, 'b'), (2, 'h'), (4, 'i')):
            for channels in (1, 2, 6):
                samples = [i % 101 - 50 for i in range(8000 * channels)]
                data = struct.pack('<' + sample_format * len(samples), *samples)
                seg = AudioSegment(data, sample_width=sample_width,
                                   frame_rate=8000, channels=channels)
                self.assert_unchanged(seg)

    def test_chunk_and_crossfade_settings(self):
        data = struct.pack('<' + 'h' * 22050, *range(22050))
        seg = AudioSegment(data, sample_width=2, frame_rate=22050, channels=1)
        for chunk_size, crossfade in ((25, 0), (150, 25), (2000, 100)):
            self.assert_unchanged(seg, chunk_size=chunk_size, crossfade=crossfade)


class ExportCleanupTests(unittest.TestCase):

    def setUp(self):
        self.directory = mkdtemp()
        self.files = []
        self.segment = AudioSegment.silent(duration=10)
        self.destination = BytesIO()
        self.original_factory = audio_segment.NamedTemporaryFile
        self.original_popen = audio_segment.subprocess.Popen
        self.original_wave_open = audio_segment.wave.open
        self.fail_creation_at = None

        def create_file(*args, **kwargs):
            if len(self.files) == self.fail_creation_at:
                raise IOError('temporary file creation failed')
            kwargs['dir'] = self.directory
            file = self.original_factory(*args, **kwargs)
            self.files.append(file)
            return file

        audio_segment.NamedTemporaryFile = create_file
        self.addCleanup(self.cleanup)

    def cleanup(self):
        audio_segment.NamedTemporaryFile = self.original_factory
        audio_segment.subprocess.Popen = self.original_popen
        audio_segment.wave.open = self.original_wave_open
        self.destination.close()
        for file in self.files:
            file.close()
            if os.path.exists(file.name):
                os.unlink(file.name)
        os.rmdir(self.directory)

    def assert_temporary_files_removed(self, count):
        self.assertEqual(len(self.files), count)
        for file in self.files:
            self.assertTrue(file.closed)
            self.assertFalse(os.path.exists(file.name))
        self.assertFalse(self.destination.closed)

    def test_invalid_cover(self):
        with self.assertRaises(AttributeError):
            self.segment.export(self.destination, cover='cover.gif')
        self.assert_temporary_files_removed(2)

    def test_invalid_tags(self):
        with self.assertRaises(InvalidTag):
            self.segment.export(self.destination, tags=['title'])
        self.assert_temporary_files_removed(2)

    def test_invalid_id3_version(self):
        with self.assertRaises(InvalidID3TagVersion):
            self.segment.export(self.destination, tags={'title': 'test'},
                                id3v2_version='5')
        self.assert_temporary_files_removed(2)

    def test_missing_converter(self):
        self.segment.converter = os.path.join(self.directory, 'missing-converter')
        with self.assertRaises(OSError):
            self.segment.export(self.destination)
        self.assert_temporary_files_removed(2)

    def test_output_creation_failure(self):
        self.fail_creation_at = 1
        with self.assertRaises(IOError):
            self.segment.export(self.destination)
        self.assert_temporary_files_removed(1)

    def test_wav_writer_failure(self):
        class BrokenWriter(object):
            def setnchannels(self, channels):
                raise IOError('WAV write failed')

        audio_segment.wave.open = lambda *args: BrokenWriter()
        with self.assertRaises(IOError):
            self.segment.export(self.destination)
        self.assert_temporary_files_removed(1)

    def test_communicate_failure(self):
        class BrokenProcess(object):
            def communicate(self):
                raise IOError('communicate failed')

        audio_segment.subprocess.Popen = lambda *args, **kwargs: BrokenProcess()
        with self.assertRaises(IOError):
            self.segment.export(self.destination)
        self.assert_temporary_files_removed(2)

    def test_converter_error(self):
        class FailedProcess(object):
            returncode = 1

            def communicate(self):
                return b'', b'encoding failed'

        audio_segment.subprocess.Popen = lambda *args, **kwargs: FailedProcess()
        with self.assertRaises(CouldntEncodeError):
            self.segment.export(self.destination)
        self.assert_temporary_files_removed(2)

    def test_direct_exports_preserve_caller_stream(self):
        for format in ('raw', 'wav'):
            result = self.segment.export(self.destination, format=format)
            self.assertIs(result, self.destination)
            self.assertEqual(result.tell(), 0)
            self.assert_temporary_files_removed(0)


if __name__ == "__main__":
    import sys

    if sys.version_info >= (3, 1):
        unittest.main(warnings="ignore")
    else:
        unittest.main()

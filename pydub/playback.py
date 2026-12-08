"""
Support for playing AudioSegments. Pyaudio will be used if it's installed,
otherwise will fallback to ffplay. Pyaudio is a *much* nicer solution, but
is tricky to install. See my notes on installing pyaudio in a virtualenv (on
OSX 10.10): https://gist.github.com/jiaaro/9767512210a1d80a8a0d
"""

import os
import subprocess
from tempfile import NamedTemporaryFile
from .utils import audioop, get_player_name, make_chunks

def _play_with_ffplay(seg):
    PLAYER = get_player_name()
    # Only reserve the name here and close the file again. No handle may
    # stay open (also not the one export() returns): Windows cannot remove
    # a file that is still open.
    with NamedTemporaryFile("w+b", suffix=".wav", delete=False) as f:
        temp_file_name = f.name
    try:
        seg.export(temp_file_name, "wav").close()
        subprocess.call([PLAYER, "-nodisp", "-autoexit", "-hide_banner", temp_file_name])
    finally:
        if os.path.exists(temp_file_name):
            os.remove(temp_file_name)

def _play_with_pyaudio(seg):
    import pyaudio

    p = pyaudio.PyAudio()
    if seg.sample_width != 4:
        format = p.get_format_from_width(seg.sample_width)
    else:
        # get_format_from_width(4) means paFloat32, but pydub's 32-bit
        # samples are integers
        format = pyaudio.paInt32
    stream = p.open(format=format,
                    channels=seg.channels,
                    rate=seg.frame_rate,
                    output=True)

    # Just in case there were any exceptions/interrupts, we release the resource
    # So as not to raise OSError: Device Unavailable should play() be used again
    try:
        # break audio into half-second chunks (to allows keyboard interrupts)
        for chunk in make_chunks(seg, 500):
            data = chunk._data
            if seg.sample_width == 1:
                # the stream format is paUInt8, but pydub's 8-bit samples
                # are signed: move them into the unsigned range
                data = audioop.bias(data, 1, 128)
            stream.write(data)
    finally:
        stream.stop_stream()
        stream.close()

        p.terminate()


def _play_with_simpleaudio(seg):
    import simpleaudio
    return simpleaudio.play_buffer(
        seg.raw_data,
        num_channels=seg.channels,
        bytes_per_sample=seg.sample_width,
        sample_rate=seg.frame_rate
    )


def play(audio_segment):
    try:
        playback = _play_with_simpleaudio(audio_segment)
        try:
            playback.wait_done()
        except KeyboardInterrupt:
            playback.stop()
    except ImportError:
        pass
    else:
        return

    try:
        _play_with_pyaudio(audio_segment)
        return
    except ImportError:
        pass
    else:
        return

    _play_with_ffplay(audio_segment)

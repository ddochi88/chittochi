import wave

import sound


def test_fanfare_is_about_one_second(tmp_path):
    path = tmp_path / "fanfare.wav"
    sound.make_fanfare(path)
    with wave.open(str(path)) as file:
        seconds = file.getnframes() / file.getframerate()
    assert 0.7 <= seconds <= 1.2


def test_bell_file(tmp_path):
    path = tmp_path / "bell.wav"
    sound.make_bell(path)
    assert path.stat().st_size > 1000

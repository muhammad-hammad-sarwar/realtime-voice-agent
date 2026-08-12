from app.audio.pcm import FRAME_BYTES, PCMFramer, SAMPLES_PER_FRAME

def test_arbitrary_boundaries_preserve_all_full_pcm_bytes():
    source = bytes(range(256)) * 4
    framer = PCMFramer()
    frames = []
    for part in (source[:13], source[13:600], source[600:]):
        frames.extend(framer.push(part))
    assert b"".join(frames) == source[:FRAME_BYTES * 2]
    assert framer.pending_bytes == len(source) - FRAME_BYTES * 2

def test_even_partial_is_padded_on_finalization():
    framer = PCMFramer()
    framer.push(b"\x01\x02\x03\x04")
    assert framer.finalize() == [b"\x01\x02\x03\x04" + b"\0" * (FRAME_BYTES - 4)]

def test_odd_final_byte_is_dropped_not_interpreted_as_silence(caplog):
    framer = PCMFramer()
    framer.push(b"\x01\x02\xff")
    frames = framer.finalize()
    assert frames[0][:2] == b"\x01\x02"
    assert "pcm_odd_trailing_byte_dropped" in caplog.text
    assert len(frames[0]) == FRAME_BYTES
    assert SAMPLES_PER_FRAME == 240

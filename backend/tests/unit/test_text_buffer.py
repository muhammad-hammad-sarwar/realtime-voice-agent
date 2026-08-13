from app.audio.text_buffer import SentenceBuffer

def test_sentence_split_across_tokens_preserves_whitespace():
    buffer = SentenceBuffer()
    assert buffer.push("Hello") == []
    assert buffer.push(" world. Next") == ["Hello world."]
    assert buffer.flush() == [" Next"]

def test_abbreviation_decimal_unicode_and_unfinished_word_are_safe():
    buffer = SentenceBuffer(character_cap=8, time_cap_seconds=100)
    assert buffer.push("Dr. Ada has 3.14 apples. 你好世界", now=0) == ["Dr. Ada has 3.14 apples."]
    assert buffer.flush() == [" 你好世界"]
    assert buffer.push("averylongunfinishedword", now=200) == []
    assert buffer.flush() == ["averylongunfinishedword"]

def test_character_cap_uses_latest_whitespace_without_word_split():
    buffer = SentenceBuffer(character_cap=10, time_cap_seconds=100)
    assert buffer.push("one two three four", now=0) == ["one two ", "three "]

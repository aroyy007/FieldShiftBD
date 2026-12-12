from app.services.chat_engine import _gemini_reply_text


def test_joins_answer_parts_and_skips_thoughts():
    candidate = {"finishReason": "STOP", "content": {"parts": [
        {"text": "thinking...", "thought": True}, {"text": "Boro rice "}, {"text": "suits it."}]}}
    assert _gemini_reply_text(candidate) == "Boro rice suits it."


def test_truncated_reply_is_discarded_not_shown():
    candidate = {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "Wheat is an ideal"}]}}
    assert _gemini_reply_text(candidate) is None


def test_empty_parts_gives_none():
    assert _gemini_reply_text({"finishReason": "STOP", "content": {"parts": []}}) is None

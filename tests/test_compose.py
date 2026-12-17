from emoemo.compose import append_emoji


def test_appends_at_end():
    assert append_emoji("ありがとうございます！", "🙏") == "ありがとうございます！🙏"


def test_keeps_trailing_whitespace_after_emoji():
    assert append_emoji("了解です。\n", "👍") == "了解です。👍\n"
    assert append_emoji("了解です  ", "👍") == "了解です👍  "


def test_does_not_duplicate():
    assert append_emoji("おめでとう🎉", "🎉") == "おめでとう🎉"
    assert append_emoji("おめでとう🎉\n", "🎉") == "おめでとう🎉\n"


def test_empty_text_unchanged():
    assert append_emoji("", "🎉") == ""
    assert append_emoji("  \n", "🎉") == "  \n"

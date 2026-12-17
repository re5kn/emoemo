from emoemo.text import TriggerState, ends_sentence, last_sentence


def test_last_sentence_picks_last_nonempty():
    assert last_sentence("了解です。ありがとうございます！") == "ありがとうございます！"
    assert last_sentence("了解です。") == "了解です。"
    assert last_sentence("一行目\n二行目") == "二行目"
    assert last_sentence("") == ""


def test_last_sentence_ignores_trailing_emoji_and_space():
    assert last_sentence("おめでとう！🎉 ") == "おめでとう！"
    assert last_sentence("了解です👍️") == "了解です"


def test_last_sentence_merges_symbol_only_tail():
    assert last_sentence("すごい！！") == "すごい！！"


def test_ends_sentence():
    assert ends_sentence("了解です。")
    assert ends_sentence("本当？ ")
    assert not ends_sentence("了解です")


def test_trigger_on_punctuation():
    t = TriggerState(pause=1.0)
    assert not t.update("", 0.0)
    assert not t.update("了解で", 0.1)
    assert t.update("了解です。", 0.2)
    # 同じ文字列では二度発火しない
    assert not t.update("了解です。", 5.0)


def test_trigger_on_pause():
    t = TriggerState(pause=1.0)
    t.update("", 0.0)
    assert not t.update("ありがとう", 0.1)
    assert not t.update("ありがとう", 0.8)
    assert t.update("ありがとう", 1.2)
    assert not t.update("ありがとう", 3.0)


def test_trigger_ignores_deletion_and_too_short():
    t = TriggerState(pause=1.0)
    t.update("了解です。よろしく", 0.0)
    assert not t.update("了解です。", 0.1)  # 消して文末記号で終わっても発火しない
    t2 = TriggerState(pause=1.0)
    t2.update("", 0.0)
    assert not t2.update("あ。", 0.1)  # 短すぎる

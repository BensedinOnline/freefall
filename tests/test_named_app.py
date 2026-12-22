"""A ChatGPT task with no scope chip binds to the open app its words name."""

from freefall.mcp.apps import named_app

OPEN = [dict(app="brave", title="New Tab - Brave"), dict(app="WINWORD", title="Report.docx - Word"),
        dict(app="Notepad", title="notes.txt - Notepad"), dict(app="explorer", title="Downloads")]


def test_the_named_browser():
    assert named_app("open an online drawing tool in Brave and draw me a santa", OPEN) == "brave"
    assert named_app("v brave odpri kleki.com", OPEN) == "brave"


def test_everyday_names_of_open_apps():
    assert named_app("In Word, make the title bold", OPEN) == "WINWORD"
    assert named_app("type hi into notepad", OPEN) == "Notepad"


def test_ordinary_words_are_not_apps():
    assert named_app("write a word about files and settings", OPEN) is None
    assert named_app("draw a santa", OPEN) is None


def test_two_apps_or_a_closed_app_bind_nothing():
    assert named_app("copy the text from Notepad into Brave", OPEN) is None
    assert named_app("open Excel", OPEN) is None

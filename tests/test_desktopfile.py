import random
import pytest
from appwright.desktopfile import DesktopFile, escape, unescape, locale_candidates

SAMPLE = "# comment\r\n[Desktop Entry]\r\nName=Foo\r\nName[ar]=فو\r\nExec=foo %U\r\nX-Custom=1\r\n\r\n[Desktop Action a]\r\nName=A\r\n"


def test_roundtrip_is_lossless():
    assert DesktopFile(SAMPLE).dumps() == SAMPLE


def test_edit_touches_only_target_and_keeps_eol():
    df = DesktopFile(SAMPLE)
    df.set_string("Name", "Bar")
    out = df.dumps()
    assert "Name=Bar\r\n" in out and "X-Custom=1" in out and "# comment" in out and "Name[ar]=فو" in out
    assert "\n" not in out.replace("\r\n", "")


def test_localized_lookup_and_drop():
    df = DesktopFile(SAMPLE)
    assert df.get_localized("Name", ["ar_SY.UTF-8"]) == "فو"
    assert df.get_localized("Name", ["fr"]) == "Foo"
    df.drop_localized("Name")
    assert "Name[ar]" not in df.dumps()


def test_bom_preserved():
    df = DesktopFile("﻿[Desktop Entry]\nName=x\n")
    assert df.dumps().startswith("﻿")


@pytest.mark.parametrize("bad", ["a\nb", "a\x00b", "a\rb", "a\x1fb"])
def test_control_characters_rejected(bad):
    df = DesktopFile("[Desktop Entry]\nName=x\n")
    with pytest.raises(ValueError):
        df.set_string("Name", bad)
    with pytest.raises(ValueError):
        df.set("Exec", bad)


def test_invalid_key_rejected():
    with pytest.raises(ValueError):
        DesktopFile("[Desktop Entry]\n").set("Bad Key\nInjected", "x")


def test_bool_and_list():
    df = DesktopFile("[Desktop Entry]\nNoDisplay=true\nOnlyShowIn=GNOME;KDE;\nTerminal=false\n")
    assert df.get_bool("NoDisplay") and not df.get_bool("Terminal") and not df.get_bool("Missing")
    assert df.get_list("OnlyShowIn") == ["GNOME", "KDE"]


def test_escape_roundtrip():
    for s in ["a b", "back\\slash", "tab\there".replace("\t", " ")]:
        assert unescape(escape(s)) == s
    assert unescape(r"a\sb\\c") == "a b\\c"


def test_locale_candidates_order():
    assert locale_candidates("ar_SY.UTF-8@x") == ["ar_SY@x", "ar_SY", "ar@x", "ar"]
    assert locale_candidates("C") == [] and locale_candidates("") == []


def test_fuzz_never_crashes_and_stays_lossless():
    rnd = random.Random(1234)
    alphabet = "[]=#\n\r aZ09-;\\é"
    for _ in range(400):
        text = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 80)))
        assert DesktopFile(text).dumps() == text

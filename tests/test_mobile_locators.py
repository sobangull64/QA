"""Mobile `text` locator mapping and quoting (no device needed)."""

from pathlib import Path

import pytest

from backend.drivers.mobile_driver import MobileDriver, _ios_predicate_literal, _xpath_literal
from backend.models import LocatorStrategy

AppiumBy = pytest.importorskip("appium.webdriver.common.appiumby").AppiumBy


@pytest.mark.parametrize("raw, expected", [
    ("Login", "'Login'"),
    ("Don't", '"Don\'t"'),
    ("""a'b"c""", """concat('a', "'", 'b"c')"""),
])
def test_xpath_literal(raw, expected):
    assert _xpath_literal(raw) == expected


def test_ios_predicate_literal_escapes_quotes_and_backslashes():
    assert _ios_predicate_literal('say "hi" \\') == '"say \\"hi\\" \\\\"'


def test_android_text_uses_text_content_desc_and_hint():
    by, value = MobileDriver("android", {}, Path("."))._map_locator(LocatorStrategy.TEXT, "Sign In")
    assert by == AppiumBy.XPATH
    assert value == "//*[@text='Sign In' or @content-desc='Sign In' or @hint='Sign In']"


def test_ios_text_uses_label_name_value():
    by, value = MobileDriver("ios", {}, Path("."))._map_locator(LocatorStrategy.TEXT, "Sign In")
    assert by == AppiumBy.IOS_PREDICATE
    assert value == 'label == "Sign In" OR name == "Sign In" OR value == "Sign In"'

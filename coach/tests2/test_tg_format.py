"""The model's Markdown as Telegram HTML."""

from fa_coach2.tg_format import to_html


def test_headings_bold_and_lists():
    md = "## Today\n**Target:** 2,400 kcal\n- protein 160 g\n* carbs *about* 300 g"
    assert to_html(md) == ("<b>Today</b>\n<b>Target:</b> 2,400 kcal\n"
                           "• protein 160 g\n• carbs <i>about</i> 300 g")


def test_html_is_escaped_and_code_kept_verbatim():
    assert to_html("a < b & `x**2 < y`") == "a &lt; b &amp; <code>x**2 &lt; y</code>"


def test_underscores_inside_words_stay():
    assert to_html("set daily_message to off, _really_") == "set daily_message to off, <i>really</i>"


def test_links_and_strikethrough():
    assert to_html("[MFP](https://myfitnesspal.com/a_b) ~~old~~") == \
        '<a href="https://myfitnesspal.com/a_b">MFP</a> <s>old</s>'


def test_tables_become_aligned_monospace():
    md = "| Day | kcal |\n|---|---:|\n| Mon | 2,400 |\n| **Tue** | 2,550 |"
    assert to_html(md) == "<pre>Day  kcal\nMon  2,400\nTue  2,550</pre>"


def test_code_blocks_and_rules():
    assert to_html("```\na < b\n```\n---\nend") == "<pre>a &lt; b</pre>\n\nend"

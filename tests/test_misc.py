import datetime as dt

from eeclass_cli import api, fmt
from eeclass_cli.session import _page_errors


def test_width_and_truncate():
    assert fmt.width("ab") == 2
    assert fmt.width("平行") == 4
    assert fmt.truncate("平行程式設計", 7) == "平行程…"
    assert fmt.truncate("short", 10) == "short"


def test_relative():
    now = dt.datetime(2026, 12, 12, 12, 0)
    assert fmt.relative(dt.datetime(2026, 12, 13, 14, 0), now) == "in 1d 2h"
    assert fmt.relative(dt.datetime(2026, 12, 12, 17, 0), now) == "in 5h"
    assert fmt.relative(dt.datetime(2026, 12, 12, 12, 20), now) == "in 20m"
    assert fmt.relative(dt.datetime(2026, 12, 2, 12, 0), now) == "10d ago"


def test_filename_from_headers():
    url = "https://eeclass.nthu.edu.tw/filedownload/1"
    utf8 = "報告.pdf".encode().decode("latin-1")  # how requests exposes raw UTF-8 header bytes
    assert api.filename_from({"Content-Disposition": f'attachment; filename="{utf8}"'}, url) == "報告.pdf"
    assert api.filename_from({"Content-Disposition": "attachment; filename*=UTF-8''%E5%A0%B1.pdf"}, url) == "報.pdf"
    assert api.filename_from({}, url, "Spec.pdf") == "Spec.pdf"
    assert api.filename_from({"Content-Disposition": 'attachment; filename="a/b:c.pdf"'}, url) == "a_b_c.pdf"


def test_captcha_label_is_not_an_error():
    # A failed login page shows the captcha field label; only the real error line may count.
    page = "<form><label>驗證碼</label><div class='err'>帳號或密碼錯誤</div></form>"
    errors = _page_errors(page)
    assert errors == ["帳號或密碼錯誤"]
    assert not any("驗證碼" in e for e in errors)
    assert any("驗證碼" in e for e in _page_errors("<div>驗證碼錯誤</div>"))

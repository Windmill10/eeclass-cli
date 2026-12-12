import datetime as dt

from eeclass_cli import parse

TODAY = dt.date(2026, 12, 12)

DASHBOARD = """
<div class='fs-thumblist'><ul>
<li><div class="fs-label"><a href="/course/111">平行程式Parallel Programming</a></div>
<div class='fs-hint'><div>老師: 王老師</div><div></div><div>班級: 碩士班</div><div>代碼: 11510CS542200</div></div></li>
<li><div class="fs-label"><a href="/course/222">進階C++：物件導向與大型專案Advanced C++: Large-Scale Projects and Object-Oriented Design</a></div>
<div class='fs-hint'><div>老師: 李老師</div><div>代碼: 11510CS445100</div></div></li>
<li><div class="fs-label"><a href="/course/333">羽球進階Badminton(advance)</a></div>
<div class='fs-hint'><div>老師: 陳老師</div></div></li>
<li><div class="fs-label"><a href="/course/444">繪圖程式設計與應用Introduction to Graphics Programming and Applications</a></div>
<div class='fs-hint'><div>老師: 林老師</div></div></li>
</ul></div>
"""


def row(*cells):
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


HOMEWORK = """
<table id="homeworkListTable">
<tr class="fs-th"><th class="th text-center col-no">項次</th><th class="th">名稱</th><th class="th col-icon"></th>
<th class="th text-center col-char4">分組作業</th><th class="th text-center col-date">開放繳交</th>
<th class="th text-center col-date">期限</th><th class="th text-center col-char2">繳交</th>
<th class="th text-center col-char4">分數</th><th class="th text-center col-char4">評語</th></tr>
""" + row("1", '<a href="/course/homework/501" title="HW1 - Sort"><span class="text">HW1 - Sort</span></a>',
          "", "", "09-21 05:05", "10-11 23:59", '<span class="fas fa-check"></span>', "89.21", "") + \
    row("2", '<a href="/course/homework/502" title="Final Project">Final Project</a>',
        "", "是", "11-01 00:00", "12-20 23:59", "", "", "") + \
    "<tr><td colspan='9'>no data</td></tr></table>"

EVENTS = """
<table id="recentEventTable">
<tr class="fs-th"><th class="th">標題</th><th class="th col-char7">來源</th><th class="th text-center col-date">期限</th></tr>
""" + row('<a href="/course/homework/502"><span class="text">Final Project</span></a>',
          '<a href="/course/111"><span class="text">平行程式Parallel Programming</span></a>',
          '<div class="text-overflow" title="2026-12-20 23:59:59">2026-12-20</div>') + \
    row('<a href="/course/exam/9">Quiz</a>', '<a href="/course/222">X</a>',
        '<div title="2026-12-15 10:00:00">2026-12-15</div>') + "</table>"

BULLETINS = """
<table id="bulletinMgrTable">
<tr class="fs-th"><th class="th hidden-xs text-center col-num">項次</th><th class="th">標題</th>
<th class="th text-center col-char7">課程</th><th class="th hidden-xs text-center col-date">公告日期</th></tr>
""" + row("1", '<a class="fs-bulletin-item" href="####" data-modal-title="Lab7 &amp; more" '
               'data-url="/bulletin/content/?id=9&amp;pageId=course.111&amp;ajaxAuth=abc"><span class="text">Lab7</span></a>',
          '<a href="/course/111"><span class="text">平行程式Parallel Programming</span></a>', "2026-11-26") + """
</table>
<div class='fs-pagination'><ul class="pagination"><li class='active'><span>1</span></li>
<li><a href='?page=2&pageSize=20'>2</a></li><li><a href='?page=2&pageSize=20'><span>&gt;</span></a></li></ul></div>
"""

MATERIALS = """
<table id="materialListTable">
<tr class="fs-th"><th class="th text-center col-no">項次</th><th class="th">標題</th><th class="th col-name">發表人</th>
<th class="th text-center col-num">人氣</th><th class="th text-center col-num">討論</th><th class="th text-center col-date">更新時間</th></tr>
""" + row("1", '<a href="/media/doc/77"><span class="fs-iconfont far fa-file-pdf"></span> <span class="text">Chap1</span></a>',
          "王老師", "10", "0", "11-10") + "</table>"


def test_split_name():
    assert parse.split_name("平行程式Parallel Programming") == ("平行程式", "Parallel Programming")
    assert parse.split_name("進階C++：物件導向與大型專案Advanced C++: Large-Scale") == \
        ("進階C++：物件導向與大型專案", "Advanced C++: Large-Scale")
    assert parse.split_name("Only English") == ("", "Only English")
    assert parse.split_name("只有中文") == ("只有中文", "")


def test_parse_date_infers_year_nearest_today():
    assert parse.parse_date("12-20 23:59", TODAY) == dt.datetime(2026, 12, 20, 23, 59)
    assert parse.parse_date("01-05 12:00", TODAY) == dt.datetime(2027, 1, 5, 12, 0)
    assert parse.parse_date("09-21", TODAY) == dt.datetime(2026, 9, 21, 23, 59, 59)
    assert parse.parse_date("2026-12-13 23:59:59") == dt.datetime(2026, 12, 13, 23, 59, 59)
    assert parse.parse_date("no date") is None


def test_courses_and_matching():
    cs = parse.courses(DASHBOARD)
    assert [c.id for c in cs] == [111, 222, 333, 444]
    assert cs[0].code == "11510CS542200" and cs[0].teacher == "王老師"
    assert cs[2].code == ""
    assert parse.match_course(cs, "111") == [cs[0]]
    assert parse.match_course(cs, "CS445100") == [cs[1]]
    assert parse.match_course(cs, "parallel") == [cs[0]]
    # 'pp' is also a substring of 'Applications'; initials must win
    assert parse.match_course(cs, "pp") == [cs[0]]
    assert parse.match_course(cs, "igpa") == [cs[3]]
    assert parse.match_course(cs, "programming") == [cs[0], cs[3]]
    assert parse.match_course(cs, "羽球") == [cs[2]]
    assert parse.match_course(cs, "zzz") == []


def test_homework_list():
    hs = parse.homework_list(HOMEWORK, TODAY)
    assert [h.id for h in hs] == [501, 502]
    assert hs[0].submitted and hs[0].score == "89.21" and not hs[0].group
    assert hs[0].due == dt.datetime(2026, 10, 11, 23, 59)
    assert not hs[1].submitted and hs[1].group and hs[1].score == ""


def test_events():
    es = parse.events(EVENTS, TODAY)
    assert es[0].homework_id == 502 and es[0].kind == "homework" and es[0].course_id == 111
    assert es[0].due == dt.datetime(2026, 12, 20, 23, 59, 59)
    assert es[1].kind == "exam" and es[1].homework_id is None


def test_bulletins_and_pagination():
    bs = parse.bulletins(BULLETINS)
    assert len(bs) == 1
    assert bs[0].title == "Lab7 & more" and bs[0].course_id == 111 and bs[0].date == "2026-11-26"
    assert bs[0].content_url.startswith("https://eeclass.nthu.edu.tw/bulletin/content/?id=9&pageId=")
    nxt = parse.next_page(parse.soup(BULLETINS), "https://eeclass.nthu.edu.tw/course/bulletin/111")
    assert nxt == "https://eeclass.nthu.edu.tw/course/bulletin/111?page=2&pageSize=20"


def test_materials():
    ms = parse.materials(MATERIALS)
    assert ms[0].kind == "pdf" and ms[0].url.endswith("/media/doc/77") and ms[0].author == "王老師"


def test_attachments():
    html = ("<a href='/filedownload/42'><span class='text'>Spec.pdf <span class='fs-hint'>(4 MB)</span></span></a>"
            "<a href='/media/docDownload/77/?auth=x'>下載</a><a href='/course/1'>no</a>")
    att = parse.attachments(html)
    assert [(a.name, a.size) for a in att] == [("Spec.pdf", "4 MB"), ("下載", "")]
    assert att[1].url == "https://eeclass.nthu.edu.tw/media/docDownload/77/?auth=x"


def test_submit_form():
    form = ("<form id='media-edit-form' action='/homework/editReport/?id=&amp;homeworkId=5&amp;tempPath=t'>"
            "<input name='title' class='form-control' value='HW &amp; 5'>"
            "<input name='anticsrf' value='tok'>"
            '<script>x = {"uploadUrl\\":\\"\\/ajax\\/sys.modules.mod_fileUpload2\\/upload\\/?tempPath=t&amp;a=1\\",'
            '"fetchUrl\\":\\"\\/ajax\\/sys.pages.attach_get\\/tempItems\\/?tempPath=t\\"};'
            'url: "/ajax/sys.pages.homework_report/checkSubmitTime/?homeworkId=5"</script></form>')
    f = parse.submit_form(form)
    assert f.action == "/homework/editReport/?id=&homeworkId=5&tempPath=t"
    assert f.csrf == "tok" and f.title == "HW & 5"
    assert f.upload_url == "/ajax/sys.modules.mod_fileUpload2/upload/?tempPath=t&a=1"
    assert f.fetch_url == "/ajax/sys.pages.attach_get/tempItems/?tempPath=t"
    assert f.check_url == "/ajax/sys.pages.homework_report/checkSubmitTime/?homeworkId=5"


def test_definition_list_and_title():
    html = "<title>HW5 | eeclass</title><dl><dt>繳交期限</dt><dd><span>2026-12-20</span></dd></dl>"
    assert parse.page_title(html) == "HW5"
    assert parse.definition_list(html) == {"繳交期限": "2026-12-20"}


def test_html_to_text():
    html = ("<div><h3>HW 1</h3><h3>HW 1</h3><dl><dt>期限</dt> <dd><span>2026-12-20</span></dd>"
            "<dt>說明</dt><dd><div>See <a href='/x'>spec</a> and "
            "<a href='https://a.b/c'>https://a.b/c</a></div></dd></dl>"
            "<ul><li><div>first</div></li><li>second</li></ul></div>")
    text = parse.html_to_text(parse.soup(html), "https://eeclass.nthu.edu.tw/course/1")
    assert text == ("HW 1\n\n期限: 2026-12-20\n說明:\nSee spec <https://eeclass.nthu.edu.tw/x> and https://a.b/c\n\n"
                    "- first\n- second\n")

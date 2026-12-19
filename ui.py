import subprocess, os, json, shutil
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

os.environ["OFFICE_LONG_TEST"] = "1"
requests = []
proc = subprocess.Popen(
    [os.environ["HERMES_PY"], "bridge.py"],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    text=True,
)
profile = proc.stdout.readline().strip()
assert profile


def api(path, args={}):
    proc.stdin.write(json.dumps([path, args]) + "\n")
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())


def serve(route):
    req = route.request
    assert req.url.startswith("http://localhost:9595/")
    path = req.url.split(":9595")[-1]
    if path == "/":
        return route.fulfill(
            content_type="text/html",
            body="""<meta charset=utf-8><style>body{--ui-accent:teal;--ui-stroke-secondary:gray;--ui-text-secondary:gray;font:14px sans-serif}main{height:620px;width:340px}</style><textarea>Черновик </textarea><main></main><script type=importmap>{"imports":{"react":"/qa.js","@hermes/plugin-sdk":"/qa.js"}}</script><script type=module>import '/qa.js';import p from '/desktop/plugin.js';window.start(p)</script>""",
        )
    if path in ["/qa.js", "/desktop/plugin.js"]:
        return route.fulfill(path=path[1:], content_type="text/javascript")
    if path in ["/index", "/open"]:
        if path == "/open":
            requests.append(req.post_data_json)
        status, data = api(path, req.post_data_json)
        return route.fulfill(status=status, json=data)
    route.abort()


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=shutil.which("chromium"), args=["--no-sandbox"]
        )
        p = browser.new_page()
        p.add_init_script("window.testProfile=" + json.dumps(profile))
        p.route("**/*", serve)
        errors = []
        workers = []
        p.on("worker", lambda w: workers.append(w.url.startswith("blob:")))
        p.on("console", lambda msg: print(msg.text[:240]))
        p.on("pageerror", lambda e: (errors.append(e), print(e)))
        p.goto("http://localhost:9595/")
        p.set_default_timeout(10000)
        expect.set_options(timeout=12000)
        txt = lambda s: p.get_by_text(s, exact=True).first
        btn = lambda s: p.get_by_role("button", name=s, exact=True).first
        expect(txt("report.docx")).to_be_visible()
        p.evaluate("window.palette()")
        p.wait_for_timeout(1200)
        assert any(r.get("prepare") for r in requests)
        txt("long.pdf").click()
        expect(txt("Number1")).to_be_visible()
        expect(txt("Number2")).to_be_visible()
        assert [r.get("local") for r in requests if not r.get("prepare")] == [True]
        count = lambda: len([r for r in requests if not r.get("prepare")])
        assert p.locator('[data-leaf="0"] canvas').evaluate(
            'e=>e.width>0 && e.getContext("2d").getImageData(0,0,e.width,e.height).data.some(x=>x<170)'
        )
        area = p.locator(".hof .scroll")
        area.hover()
        height = area.evaluate("a=>a.scrollHeight")
        p.mouse.wheel(0, height)
        expect(txt("Number60")).to_be_visible()
        expect(p.get_by_label("Номер")).to_have_value("60")
        assert count() == 1
        p.mouse.wheel(0, -height)
        expect(p.get_by_label("Номер")).to_have_value("1")
        expect(txt("Number1")).to_be_visible()
        area.focus()
        area.press("ArrowRight")
        expect(p.get_by_label("Номер")).to_have_value("2")
        p.get_by_placeholder("Найти").fill("Number44")
        p.get_by_placeholder("Найти").press("Enter")
        expect(txt("Number44")).to_be_visible()
        expect(p.get_by_label("Номер")).to_have_value("44")
        assert count() == 1
        assert any(workers)
        print("60 pages, vertical scroll, search: 1 PDF, zero page fetches")
        btn("Документы").click()
        before = count()
        txt("sixty.docx").click()
        expect(txt("Лист1")).to_be_visible()
        area.hover()
        height = area.evaluate("a=>a.scrollHeight")
        p.mouse.wheel(0, height)
        expect(txt("Лист60")).to_be_visible()
        expect(p.locator('[data-leaf="59"] canvas')).to_be_in_viewport()
        expect(p.get_by_label("Номер")).to_have_value("60")
        p.mouse.wheel(0, -height)
        expect(p.get_by_label("Номер")).to_have_value("1")
        assert count() == before + 1
        print("60-page Word: 1 open, vertical 1->60->1")
        btn("Документы").click()
        txt("report.docx").click()
        expect(p.locator("canvas").first).to_be_visible()
        area = p.locator(".hof .scroll")
        area.hover()
        p.mouse.wheel(0, 350)
        expect(p.get_by_label("Номер")).to_have_value("2", timeout=2000)
        expect(txt("Проверка")).to_be_visible()
        p.wait_for_timeout(350)
        p.mouse.wheel(0, -600)
        expect(p.get_by_label("Номер")).to_have_value("1")
        p.wait_for_timeout(350)
        p.mouse.wheel(4, 110)
        p.wait_for_timeout(120)
        expect(p.get_by_label("Номер")).to_have_value("1")
        p.get_by_placeholder("Найти").fill("Проверка")
        p.get_by_placeholder("Найти").press("Enter")
        expect(txt("Проверка")).to_be_visible()
        expect(p.get_by_label("Номер")).to_have_value("2")
        expect(p.locator('canvas[aria-label="Страница 2"]')).to_be_visible()
        p.locator("main").screenshot(path="page.png")
        btn("Увеличить").click()
        btn("Развернуть").click()
        expect(txt("Проверка")).to_be_visible()
        btn("К чату").click()
        expect(txt("Проверка")).to_be_visible()
        print("page, search, workspace OK")
        p.evaluate("change('B')")
        expect(txt("Документов пока нет")).to_be_visible()
        expect(p.locator("canvas,img")).to_have_count(0)
        p.evaluate("change('A')")
        expect(txt("Проверка")).to_be_visible()
        btn("Документы").click()
        txt("book.xlsx").click()
        btn("Итоги").press("Enter")
        expect(txt("Всего")).to_be_visible()
        txt("Всего").dblclick()
        btn("Вставить в чат").click()
        expect(p.locator("textarea")).to_have_value(
            __import__("re").compile("Черновик .*Всего", __import__("re").S)
        )
        print("scope, selection, draft OK")
        p.evaluate(
            "document.body.style.cssText='color:white;background:#202020';document.querySelector('main').style.width='280px'"
        )
        btn("Документы").click()
        txt("Мой файл.csv").click()
        expect(txt("Книга")).to_be_visible()
        p.locator("main").screenshot(path="grid.png")
        api("change")
        btn("Обновить список").click()
        btn("Открыть новую версию").click()
        expect(txt("Журнал")).to_be_visible()
        with p.expect_download() as result:
            btn("Скачать").click()
        assert "Журнал" in result.value.path().read_text()
        btn("Версии").click()
        btn("Предыдущая версия 1").click()
        expect(txt("Книга")).to_be_visible()
        btn("Открыть новую версию").click()
        expect(txt("Журнал")).to_be_visible()
        assert p.locator("main").evaluate("e=>e.scrollWidth<=e.clientWidth")
        print("refresh download narrow dark OK")
        btn("Документы").click()
        txt("slides.pptx").click()
        btn("Миниатюры").click()
        expect(p.locator('img[alt="Слайд 2"]')).to_be_visible()
        btn("Далее").click()
        expect(txt("Слайд")).to_be_visible()
        btn("Документы").click()
        txt("paper.pdf").click()
        expect(txt("Hello")).to_be_visible()
        btn("Документы").click()
        txt("out.pdf").click()
        expect(txt("Не удалось открыть документ")).to_be_visible()
        assert not errors
        print("PPTX PDF malformed OK")
        browser.close()
finally:
    proc.stdin.close()
    proc.wait()

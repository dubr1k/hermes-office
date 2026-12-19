from test import Office
import json, sys

case = Office("test_docs")
try:
    case.setUp()
    case.docs()
    print(case.profile, flush=True)
    for line in sys.stdin:
        path, args = json.loads(line)
        if path == "change":
            (case.a / "Мой файл.csv").write_text("Имя;Цена\nЖурнал;95")
            print("[200,{}]", flush=True)
            continue
        res = case.c.post(path, json=args)
        print(json.dumps([res.status_code, res.json()]), flush=True)
finally:
    case.doCleanups()

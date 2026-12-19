import React, {
  useState,
  useRef,
  useEffect,
  useLayoutEffect,
  useMemo,
} from "react";
import { host, useValue, useQuery, PALETTE_AREA } from "@hermes/plugin-sdk";
import { Surface, receive, disposePDF } from "./local.jsx";
const ID = "hermes-office",
  S = host.state;
const css = `.hof{display:flex;flex-direction:column;min-width:0;height:100%;overflow:hidden;font-size:13px;--line:var(--ui-stroke-secondary);--wash:color-mix(in srgb,var(--ui-accent) 12%,transparent)}
.hof *{box-sizing:border-box}.hof .bar{display:flex;gap:4px;align-items:center;padding:6px;flex-wrap:wrap;border-bottom:1px solid var(--line)}.hof :is(button,input){font:inherit;color:inherit;padding:5px 7px;min-height:28px;max-width:100%;background:transparent;border:1px solid transparent;border-radius:6px}.hof button{cursor:pointer;overflow-wrap:anywhere}.hof button:disabled{opacity:.42;cursor:default}.hof button:hover:not(:disabled),.hof [aria-pressed=true],.hof .hit{background:var(--wash);color:var(--ui-accent)}.hof :focus-visible{outline:2px solid var(--ui-accent)}.hof input{border-color:var(--line);min-width:48px}.hof .grow{flex:1;min-width:0}.hof .trim{text-overflow:ellipsis;overflow:hidden;white-space:nowrap}.hof small{font-size:11px;color:var(--ui-text-secondary)}.hof .item{display:flex;align-items:center;gap:10px;text-align:left;width:100%;padding:11px}.hof .tag{font-weight:700;font-size:11px;letter-spacing:.04em;color:var(--ui-accent);padding:6px;background:var(--wash);border-radius:5px}.hof .scroll{overflow:auto;overscroll-behavior:contain;min-height:0;flex:1;user-select:text;position:relative}.hof table{border-collapse:separate;border-spacing:0;font:inherit;white-space:pre}.hof td,.hof th{padding:5px 9px;border-right:1px solid var(--line);border-bottom:1px solid var(--line);max-width:35em;white-space:pre-wrap;overflow-wrap:anywhere;min-width:4em}.hof th{color:var(--ui-text-secondary);background:var(--wash)}.hof .notice{padding:16px;overflow-wrap:anywhere}.hof .page{position:relative;container-type:inline-size;box-shadow:0 2px 9px var(--line);margin:auto}.hof .page img{width:100%;display:block;user-select:none;pointer-events:none}.hof .word{position:absolute;color:transparent;white-space:pre;line-height:1;transform-origin:left top;cursor:text}.hof .word.hit{background:color-mix(in srgb,var(--ui-accent) 40%,transparent);color:transparent}.hof .word::selection{background:color-mix(in srgb,var(--ui-accent) 35%,transparent);color:transparent}.hof .quote{max-height:105px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;padding:7px;border-left:3px solid var(--ui-accent)}.hof .tabs{display:flex;gap:4px;overflow-x:auto;flex:none}.hof .tabs button{white-space:nowrap}.hof .paper{padding:16px;line-height:1.75;overflow-wrap:anywhere}.hof .body{display:flex;flex:1;flex-direction:column;min-height:0;overflow:auto}.hof .body>*:not(.scroll){flex-shrink:0}`;
const B = ({ name, children, ...rest }) => (
  <button type="button" title={name} aria-label={name} {...rest}>
    {children || name}
  </button>
);
const notice = (message) => host.notify({ kind: "info", message });
const scope = (owner, sid, runtime, connection, profile) =>
  JSON.stringify([
    owner?.connectionId,
    owner?.profile,
    sid,
    runtime,
    connection,
    profile,
  ]);
const live = () =>
  scope(
    S.focusedSessionOwner.get(),
    S.focusedStoredSessionId.get(),
    S.focusedSessionId.get(),
    S.connectionId.get(),
    S.profile.get(),
  );
function column(n) {
  let out = "";
  for (n++; n; n = Math.floor((n - 1) / 26))
    out = String.fromCharCode(65 + ((n - 1) % 26)) + out;
  return out;
}
function Pane({ api, wide }) {
  const owner = useValue(S.focusedSessionOwner),
    sid = useValue(S.focusedStoredSessionId),
    runtime = useValue(S.focusedSessionId),
    connection = useValue(S.connectionId),
    profile = useValue(S.profile);
  const token = scope(owner, sid, runtime, connection, profile);
  if (
    !sid?.trim() ||
    sid === "new" ||
    !owner?.connectionId ||
    owner.profile !== profile
  )
    return <div style={{ padding: 14 }}>Выберите сохранённый чат</div>;
  const id = JSON.stringify([owner.connectionId, profile, sid]);
  let cache = api.memory.get(id);
  if (!cache) {
    if (api.memory.size >= 40)
      api.memory.delete(api.memory.keys().next().value);
    cache = { views: new Map() };
    api.memory.set(id, cache);
  }
  const active = () => api.alive && live() === token;
  async function post(url, body = {}) {
    if (!active()) throw Error("Смена чата");
    let result = await api.ctx.rest(url, {
      method: "POST",
      body: { ...body, profile, sid },
      timeoutMs: 65000,
    });
    if (!active()) throw Error("Смена чата");
    return result;
  }
  return (
    <section className="hof" key={token}>
      <style>{css}</style>
      <Library {...{ api, wide, sid, cache, post, token, active }} />
    </section>
  );
}
const opts = { retry: false, refetchOnWindowFocus: false, gcTime: 0 };
function Library(props) {
  const { cache, api, wide, post, token } = props;
  const list = useQuery({
    ...opts,
    queryKey: [ID, token, "index"],
    queryFn: () => post("/index"),
    refetchInterval: 15000,
  });
  const [chosen, set] = useState(cache.chosen),
    [filter, search] = useState("");
  const files = list.data?.items || [],
    item = files.find((f) => f.key === chosen?.key);
  useEffect(() => {
    const f = files.find(
      (x) => /\.(docx?|pptx?)$/i.test(x.name) && x.size <= 8 * 1024 * 1024,
    );
    if (!f || chosen || document.hidden || cache.prepared === f.key + f.rev)
      return;
    const timer = setTimeout(() => {
      if (!props.active() || document.hidden) return;
      cache.prepared = f.key + f.rev;
      post("/open", {
        key: f.key,
        rev: f.rev,
        local: true,
        prepare: true,
      }).catch(() => {
        cache.prepared = null;
      });
    }, 800);
    return () => clearTimeout(timer);
  }, [files, chosen]);
  function select(f) {
    cache.chosen = f;
    set(f);
  }
  return (
    <>
      <div className="bar">
        <B name="Документы" onClick={() => select(null)}>
          ☰ Документы · {files.length}
        </B>
        <span className="grow" />
        <B name="Обновить список" onClick={() => list.refetch()}>
          ↻
        </B>
        <B
          name={wide ? "К чату" : "Развернуть"}
          onClick={wide ? api.back : api.expand}
        >
          {wide ? "К чату" : "⤢"}
        </B>
      </div>
      {list.isError ? (
        <div className="notice">
          Список недоступен. Проверьте подключение и серверный модуль Office.{" "}
          <B name="Повторить" onClick={() => list.refetch()} />
        </div>
      ) : list.isPending ? (
        <div className="notice">Читаю список…</div>
      ) : item ? (
        <Reader
          key={chosen.key + chosen.rev}
          {...props}
          file={chosen}
          current={item}
          select={select}
          update={item.rev !== chosen.rev ? () => select(item) : null}
        />
      ) : (
        <>
          <div className="bar">
            <input
              className="grow"
              value={filter}
              onChange={(e) => search(e.target.value)}
              placeholder="Название документа"
            />
          </div>
          <div className="scroll">
            {!files.length && <div className="notice">Документов пока нет</div>}
            {files
              .filter((f) =>
                f.name.toLowerCase().includes(filter.toLowerCase()),
              )
              .map((f) => (
                <button
                  type="button"
                  className="item"
                  key={f.key}
                  title={f.location}
                  onClick={() => select(f)}
                >
                  <span className="tag">
                    {f.name.split(".").pop().toUpperCase()}
                  </span>
                  <span className="grow">
                    <div className="trim">{f.name}</div>
                    <small>
                      {f.source === "user" ? "Вы" : "Агент"} ·{" "}
                      {Math.ceil(f.size / 1024)} КБ ·{" "}
                      {new Date(f.time * 1000).toLocaleString("ru", {
                        dateStyle: "short",
                        timeStyle: "short",
                      })}
                    </small>
                    <div className="trim">
                      <small>{f.location}</small>
                    </div>
                  </span>
                </button>
              ))}
            {!!list.data.missing && (
              <div className="notice">Недоступно: {list.data.missing}</div>
            )}
            <div className="notice">
              <small>
                Только ссылки @file и MEDIA из этого чата в разрешённых папках.
                Файл загружается по нажатию. До 24 МиБ.
              </small>
            </div>
          </div>
        </>
      )}
    </>
  );
}
function Reader(props) {
  const { file, token, post, update, current, select } = props;
  const [history, toggle] = useState(false),
    old = current.versions.filter((x) => x.rev !== current.rev);
  const load = (extra) =>
    post("/open", {
      key: file.key,
      rev: file.rev,
      history: !!update,
      ...extra,
    });
  const [remote, setRemote] = useState(false);
  const start = props.cache.views.get(file.key)?.position || 0;
  const group = [ID, "v2", token, file.key, file.rev, remote];
  const doc = useQuery({
    ...opts,
    queryKey: [...group, "document"],
    queryFn: () =>
      remote ? load({ fast: true, start }) : receive(load, start),
    staleTime: Infinity,
    gcTime: 60000,
  });
  async function save() {
    try {
      const data = await load({ original: true });
      if (!props.active()) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(
        new Blob([Uint8Array.from(atob(data.bytes), (c) => c.charCodeAt(0))], {
          type: "application/octet-stream",
        }),
      );
      a.download = file.name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 30000);
    } catch {
      notice("Загрузка не удалась. Проверьте версию файла.");
    }
  }
  return (
    <>
      <div className="bar">
        <strong className="grow trim" title={file.location}>
          {file.name}
        </strong>
        <B
          name="Версии"
          aria-pressed={history}
          onClick={() => toggle(!history)}
        />
        <B name="Скачать" onClick={save}>
          ↓ Скачать
        </B>
      </div>
      {history && (
        <div style={{ maxHeight: 125, overflow: "auto" }}>
          <div className="bar">
            <small>Просмотренные версии · до 30 мин в памяти сервера</small>
            {old.length ? (
              old.map((x, j) => (
                <B
                  key={x.rev}
                  name={"Предыдущая версия " + (j + 1)}
                  aria-pressed={file.rev === x.rev}
                  onClick={() => select({ ...current, rev: x.rev })}
                >
                  {new Date(x.time * 1000).toLocaleTimeString("ru")} ·{" "}
                  {x.rev.slice(0, 6)}
                </B>
              ))
            ) : (
              <small>Пока нет предыдущих версий</small>
            )}
          </div>
        </div>
      )}
      {update && (
        <div className="bar">
          Открыта старая версия{" "}
          <B name="Открыть новую версию" onClick={update} />
        </div>
      )}
      {doc.isError ? (
        <div className="notice">
          <div>Не удалось открыть документ</div>
          <small>Проверьте размер, защиту, формат и конвертер.</small>
          <B name="Повторить" onClick={() => doc.refetch()} />
          {!remote && (
            <B name="Открыть через сервер" onClick={() => setRemote(true)} />
          )}
        </div>
      ) : !doc.data ? (
        <div className="notice">Подготовка документа…</div>
      ) : doc.data.buffer ? (
        <Surface
          buffer={doc.data.buffer}
          start={start}
          fallback={
            <B name="Открыть через сервер" onClick={() => setRemote(true)} />
          }
        >
          {({ data, load }) => <View {...props} {...{ load, group, data }} />}
        </Surface>
      ) : (
        <View {...props} {...{ load, group, data: doc.data }} />
      )}
    </>
  );
}
// Limit the bursts from inertial scrolling. Discard queued work for unmounted pages.
const waiters = [];
let running = 0;
function pump() {
  while (running < 2 && waiters.length) {
    const job = waiters.pop();
    if (job.signal.aborted) {
      job.reject(new DOMException("Cancelled", "AbortError"));
      continue;
    }
    running++;
    Promise.resolve()
      .then(job.work)
      .then(job.resolve, job.reject)
      .finally(() => {
        running--;
        pump();
      });
  }
}
function fetchLeaf(signal, work) {
  return new Promise((resolve, reject) => {
    waiters.push({ signal, work, resolve, reject });
    pump();
  });
}
function Paint({ source, number }) {
  const node = useRef();
  useLayoutEffect(() => {
    const canvas = node.current;
    canvas.getContext("2d").drawImage(source, 0, 0);
  }, [source]);
  return (
    <canvas
      aria-label={"Страница " + number}
      ref={node}
      width={source.width}
      height={source.height}
      style={{
        width: "100%",
        height: "100%",
        display: "block",
        pointerEvents: "none",
      }}
    />
  );
}
// Only visible sheets and their immediate neighbours fetch raster data.
function Leaf({ n, group, load, first, hd, dimensions: page, target, root }) {
  const image = useQuery({
    ...opts,
    queryKey: [...group, "leaf", n, hd],
    initialData:
      !first.local && !hd && first.position === n ? first : undefined,
    queryFn: ({ signal }) =>
      fetchLeaf(signal, () => load({ fast: true, page: n, hd })),
    staleTime: Infinity,
    gcTime: first.local ? 0 : 45000,
    retry: 1,
    retryDelay: 350,
  });
  const words = image.data?.words || page.words || [];
  useLayoutEffect(() => {
    if (target < 0 || !image.data) return;
    const a = root.current,
      el = a?.querySelector(".word.hit");
    if (el) {
      const b = el.getBoundingClientRect(),
        r = a.getBoundingClientRect();
      a.scrollBy(
        b.left - r.left - a.clientWidth / 3,
        b.top - r.top - a.clientHeight / 3,
      );
    }
  }, [target, image.data]);
  if (image.isError)
    return (
      <div className="notice">
        Страница недоступна{" "}
        <B name="Повторить" onClick={() => image.refetch()} />
      </div>
    );
  if (!image.data) return <div className="notice">Стр. {n + 1}…</div>;
  return (
    <>
      {image.data.canvas ? (
        <Paint source={image.data.canvas} number={n + 1} />
      ) : (
        <img
          alt={"Страница " + (n + 1)}
          draggable={false}
          src={"data:image/png;base64," + image.data.bytes}
        />
      )}
      {words.map(([w, x, y, x2, y2], j) => (
        <span
          key={j}
          className={"word " + (target === j ? "hit" : "")}
          style={{
            left: x + "%",
            top: y + "%",
            width: x2 - x + "%",
            height: y2 - y + "%",
            fontSize: ((y2 - y) * page.height) / page.width + "cqw",
          }}
        >
          {w}{" "}
        </span>
      ))}
    </>
  );
}
function View({
  data,
  cache,
  file,
  group,
  load,
  sid,
  active,
  wide,
  api,
  update,
}) {
  const pages = data.pages || data.sheets,
    grid = !!data.sheets,
    slide = /\.pptx?$/i.test(file.name);
  let view = cache.views.get(file.key);
  if (!view) {
    view = { position: 0, zoom: 100, q: "", x: 0, y: 0, text: false };
    cache.views.set(file.key, view);
  }
  const [v, set] = useState({
      ...view,
      position: Math.min(view.position, pages.length - 1),
    }),
    [quote, choose] = useState(""),
    [sending, busy] = useState(false),
    [limit, more] = useState(150);
  const [film, showFilm] = useState(false);
  const quotePage = useRef(0);
  const area = useRef(),
    i = v.position,
    page = pages[i],
    q = v.q.toLocaleLowerCase().trim();
  const full = useQuery({
    ...opts,
    queryKey: [...group, "search"],
    queryFn: () => load({}),
    enabled: !grid && data.position !== undefined && (!!q || v.text),
    staleTime: Infinity,
    gcTime: 60000,
    retry: 1,
  });
  const searchable = full.data?.pages || pages,
    pending = useRef(null),
    [jump, setJump] = useState(0);
  const [band, setBand] = useState([i, i + 1]);
  const [origin, setOrigin] = useState(i);
  const scheduled = useRef(0);
  function syncScroll() {
    const a = area.current;
    if (!a || grid || v.text) return;
    const leaves = a.children;
    if (!leaves.length) return;
    const y = a.scrollTop,
      h = a.clientHeight;
    function locate(y) {
      let l = 0,
        r = leaves.length;
      while (l + 1 < r) {
        let m = (l + r) >> 1;
        if (leaves[m].offsetTop <= y) l = m;
        else r = m;
      }
      return l;
    }
    const top = locate(y),
      bottom = locate(y + h - 1);
    let n = locate(y + Math.min(h * 0.4, leaves[top].offsetHeight * 0.55));
    if (y < 1) n = 0;
    else if (y + h >= a.scrollHeight - 1) n = bottom;
    view.y = y;
    view.x = a.scrollLeft;
    view.fraction =
      (y - leaves[n].offsetTop) / Math.max(1, leaves[n].offsetHeight);
    setBand((prev) =>
      prev[0] === top && prev[1] === bottom ? prev : [top, bottom],
    );
    if (n !== view.position) change({ position: n });
  }
  useLayoutEffect(() => {
    const a = area.current;
    if (!a || grid || v.text) return;
    const restore = () => {
      const el = a.children[view.position];
      if (el)
        a.scrollTo(
          view.x,
          el.offsetTop + (view.fraction || 0) * el.offsetHeight,
        );
      syncScroll();
    };
    restore();
    let width = a.clientWidth;
    const ro = new ResizeObserver(() => {
      if (width !== a.clientWidth) {
        width = a.clientWidth;
        restore();
      } else syncScroll();
    });
    ro.observe(a);
    return () => {
      ro.disconnect();
      cancelAnimationFrame(scheduled.current);
    };
  }, [jump, v.zoom, v.text, grid]);
  useEffect(() => {
    if (grid || v.text) return;
    const timer = setTimeout(() => setOrigin(i), 90);
    return () => clearTimeout(timer);
  }, [i, grid, v.text]);
  const preview = useQuery({
    ...opts,
    queryKey: [...group, "strip", Math.floor(i / 5)],
    enabled: slide && film,
    staleTime: Infinity,
    gcTime: 30000,
    queryFn: async () => {
      const result = [];
      for (
        let n = Math.floor(i / 5) * 5;
        n < Math.min(pages.length, Math.floor(i / 5) * 5 + 5);
        n++
      ) {
        if (!active()) throw Error("Смена чата");
        result.push({ n, src: (await load({ page: n, thumb: true })).bytes });
      }
      return result;
    },
  });
  const hits = useMemo(() => {
    let found = [];
    if (q)
      searchable.forEach((p, k) => {
        if (grid) {
          p.rows.forEach((r, j) => {
            if (r.some((t) => t.toLocaleLowerCase().includes(q)))
              found.push([k, j]);
          });
        } else {
          let str = "",
            starts = [];
          for (const [j, w] of (p.words || []).entries()) {
            starts.push(str.length);
            str += w[0].toLocaleLowerCase() + " ";
          }
          let j = 0;
          for (
            let n = str.indexOf(q);
            n >= 0;
            n = str.indexOf(q, n + q.length)
          ) {
            while (j + 1 < starts.length && starts[j + 1] <= n) j++;
            found.push([k, j]);
          }
        }
      });
    return found;
  }, [q, searchable, grid]);
  const [hit, mark] = useState(-1);
  function change(p) {
    Object.assign(view, p);
    set((prev) => ({ ...prev, ...p }));
  }
  function go(n, row = 0) {
    if (n < 0 || n >= pages.length) return;
    choose("");
    more(Math.max(150, row + 50));
    change({ position: n, x: 0, y: 0 });
    view.fraction = 0;
    setJump((j) => j + 1);
    setOrigin(n);
    setBand([n, n]);
    if ((grid || v.text) && area.current) area.current.scrollTo(0, 0);
  }
  function find(step) {
    if (full.isFetching && !full.data) {
      pending.current = step;
      return;
    }
    if (!hits.length) return;
    const n =
      hit < 0
        ? step > 0
          ? 0
          : hits.length - 1
        : (hit + step + hits.length) % hits.length;
    mark(n);
    go(...hits[n]);
  }
  useEffect(() => {
    if (full.data && pending.current) {
      const step = pending.current;
      pending.current = null;
      find(step);
    }
  }, [full.data]);
  const target = hits[hit]?.[0] === i ? hits[hit][1] : -1;
  useLayoutEffect(() => {
    const a = area.current;
    if (!a || (!grid && !v.text)) return;
    a.scrollTo(view.x, view.y);
    if (target >= 0) {
      const el = a.querySelector(".hit");
      if (el) {
        let b = el.getBoundingClientRect(),
          r = a.getBoundingClientRect();
        a.scrollBy(
          b.left - r.left - a.clientWidth / 3,
          b.top - r.top - a.clientHeight / 3,
        );
      }
    }
  }, [i, hit, full.data, v.text, v.zoom]);
  useEffect(() => {
    function selection() {
      const s = window.getSelection();
      if (
        !s ||
        s.isCollapsed ||
        s.rangeCount !== 1 ||
        !area.current?.contains(s.getRangeAt(0).commonAncestorContainer)
      )
        return;
      quotePage.current = Number(
        s.getRangeAt(0).startContainer.parentElement?.closest("[data-leaf]")
          ?.dataset.leaf ?? i,
      );
      choose(s.toString().trim().slice(0, 6000));
    }
    document.addEventListener("selectionchange", selection);
    return () => document.removeEventListener("selectionchange", selection);
  }, [i]);
  async function insert(action) {
    if (!active() || !quote || sending || update) return;
    busy(true);
    const text = `${action} (${file.name}, ${grid ? page.name : (slide ? "слайд " : "стр. ") + (quotePage.current + 1)}):\n> ${quote.replaceAll("\n", "\n> ")}`;
    try {
      if (wide) api.back();
      await new Promise((r) =>
        requestAnimationFrame(() => requestAnimationFrame(r)),
      );
      if (
        !active() ||
        !(await host.composer.insertText(sid, text, { mode: "block" }))
      )
        notice("Чат недоступен. Цитата не вставлена.");
      else choose("");
    } catch {
      notice("Проверьте черновик перед повтором");
    } finally {
      busy(false);
    }
  }
  const width = grid
    ? page.rows.slice(0, limit).reduce((m, r) => Math.max(m, r.length), 0)
    : 0;
  return (
    <div className="body">
      <div className="bar">
        <input
          className="grow"
          placeholder="Найти"
          value={v.q}
          onChange={(e) => {
            mark(-1);
            pending.current = null;
            change({ q: e.target.value });
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              find(e.shiftKey ? -1 : 1);
            }
          }}
        />
        {q && (
          <>
            <small>
              {full.isFetching
                ? "Поиск…"
                : full.isError
                  ? "Ошибка поиска"
                  : `${hit + 1}/${hits.length}`}
            </small>
            <B name="Предыдущее совпадение" onClick={() => find(-1)}>
              ↑
            </B>
            <B name="Следующее совпадение" onClick={() => find(1)}>
              ↓
            </B>
          </>
        )}
        <B
          name="Уменьшить"
          disabled={v.zoom <= 50}
          onClick={() => change({ zoom: v.zoom - 25 })}
        >
          −
        </B>
        <B name="По ширине" onClick={() => change({ zoom: 100 })}>
          {v.zoom}%
        </B>
        <B
          name="Увеличить"
          disabled={v.zoom >= 300}
          onClick={() => change({ zoom: v.zoom + 25 })}
        >
          +
        </B>
      </div>
      {grid ? (
        <div className="tabs">
          {pages.map((s, n) => (
            <B
              key={n}
              name={s.name}
              aria-pressed={i === n}
              onClick={() => {
                mark(-1);
                go(n);
              }}
            />
          ))}
        </div>
      ) : (
        <div className="bar">
          <B name="Назад" disabled={!i} onClick={() => go(i - 1)}>
            ‹
          </B>
          {slide ? "Слайд" : "Стр."}{" "}
          <input
            aria-label="Номер"
            style={{ width: 56 }}
            key={i}
            defaultValue={i + 1}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.target.blur();
            }}
            onBlur={(e) => {
              let n = Number(e.target.value);
              if (Number.isInteger(n) && n > 0 && n <= pages.length && n !== i)
                go(n - 1);
              else e.target.value = i + 1;
            }}
          />{" "}
          / {pages.length}
          <B
            name="Далее"
            disabled={i === pages.length - 1}
            onClick={() => go(i + 1)}
          >
            ›
          </B>
          {slide && (
            <B
              name="Миниатюры"
              aria-pressed={film}
              onClick={() => showFilm(!film)}
            />
          )}
          <B
            name={v.text ? "Страница" : "Текст"}
            onClick={() => change({ text: !v.text })}
          />
        </div>
      )}
      {film && slide && (
        <div className="tabs">
          {preview.data?.map(({ n, src }) => (
            <B
              key={n}
              name={"Слайд " + (n + 1)}
              aria-pressed={i === n}
              onClick={() => go(n)}
            >
              <img
                width="88"
                alt={"Слайд " + (n + 1)}
                src={"data:image/png;base64," + src}
              />
              {n + 1}
            </B>
          )) ||
            (preview.isError ? (
              <B name="Повторить" onClick={() => preview.refetch()} />
            ) : (
              <small>Миниатюры…</small>
            ))}
        </div>
      )}
      <div
        ref={area}
        style={{
          overflowAnchor: "none",
          touchAction: "pan-x pan-y pinch-zoom",
        }}
        className="scroll"
        tabIndex={0}
        onScroll={(e) => {
          if (!grid && !v.text) {
            cancelAnimationFrame(scheduled.current);
            scheduled.current = requestAnimationFrame(syncScroll);
            return;
          }
          view.y = e.currentTarget.scrollTop;
          view.x = e.currentTarget.scrollLeft;
        }}
        onKeyDown={(e) => {
          if (!grid && ["ArrowLeft", "ArrowRight"].includes(e.key)) {
            e.preventDefault();
            go(i + (e.key === "ArrowRight" ? 1 : -1));
          }
        }}
      >
        {grid ? (
          <>
            <table style={{ fontSize: v.zoom + "%" }}>
              <thead>
                <tr>
                  <th />
                  {Array.from({ length: width }, (_, n) => (
                    <th key={n}>{column(n)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {page.rows.slice(0, limit).map((row, j) => (
                  <tr key={j}>
                    <th>{j + 1}</th>
                    {row.map((cell, k) => (
                      <td
                        key={k}
                        className={
                          j === target && cell.toLocaleLowerCase().includes(q)
                            ? "hit"
                            : ""
                        }
                      >
                        {cell}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            {limit < page.rows.length && (
              <B name="Ещё строки" onClick={() => more(limit + 150)} />
            )}
          </>
        ) : v.text ? (
          <div className="paper" style={{ fontSize: v.zoom + "%" }}>
            {(searchable[i].words || []).map(([w], j) => (
              <span className={target === j ? "hit" : ""} key={j}>
                {w}{" "}
              </span>
            ))}
            {!searchable[i].words?.length &&
              (full.isFetching ? "Загрузка…" : "Нет текстового слоя")}
          </div>
        ) : (
          pages.map((p, n) => (
            <div
              className="page"
              data-leaf={n}
              key={n}
              style={{
                width: v.zoom + "%",
                aspectRatio: p.width + "/" + p.height,
                marginBottom: 12,
                overflow: "hidden",
                background: "#fff",
                color: "#444",
              }}
            >
              {((n >= band[0] && n <= band[1]) ||
                Math.abs(n - origin) <= 1) && (
                <Leaf
                  n={n}
                  first={data}
                  group={group}
                  load={load}
                  hd={v.zoom > 125}
                  dimensions={p}
                  root={area}
                  target={hits[hit]?.[0] === n ? hits[hit][1] : -1}
                />
              )}
            </div>
          ))
        )}
      </div>
      {quote ? (
        <>
          <div className="quote">{quote}</div>
          <div className="bar">
            <B
              name="Вставить в чат"
              disabled={sending || !!update}
              onClick={() => insert("Цитата")}
            />
            {["Спросить", "Проверить", "Переформулировать"].map((label) => (
              <B
                key={label}
                name={label}
                disabled={sending || !!update}
                onClick={() =>
                  insert(label === "Спросить" ? "Объясни этот фрагмент" : label)
                }
              />
            ))}
            <B
              name="Копировать"
              onClick={async () =>
                notice(
                  (await api.ctx.os.writeClipboard(quote))
                    ? "Скопировано"
                    : "Буфер недоступен",
                )
              }
            />
            <B
              name="Снять выделение"
              onClick={() => {
                window.getSelection()?.removeAllRanges();
                choose("");
              }}
            >
              ×
            </B>
          </div>
        </>
      ) : (
        <small style={{ padding: 8 }}>
          Выделите текст, чтобы добавить цитату в черновик
        </small>
      )}
    </div>
  );
}
export default {
  id: ID,
  name: "Hermes Office",
  register(ctx) {
    let dock,
      close,
      tool = false;
    const api = {
      ctx,
      memory: new Map(),
      alive: true,
      expand() {
        if (close) return;
        dock?.();
        dock = null;
        try {
          close = host.openWorkspace(ID, {
            title: "Office",
            render: () => <Pane api={api} wide />,
            onClose() {
              close = null;
              if (api.alive) mount();
            },
          });
        } catch {
          mount();
          notice("Не удалось развернуть");
        }
      },
      back() {
        close?.();
      },
    };
    function showTool() {
      if (close) {
        api.back();
        return;
      }
      dock?.();
      dock = host.openWorkspace(ID + "-side", {
        surface: "tool-panel",
        title: "Office",
        render: () => <Pane api={api} />,
        onClose() {
          dock = null;
        },
      });
      tool = true;
    }
    ctx.register({
      area: PALETTE_AREA,
      id: "show",
      data: {
        id: "hermes-office.show",
        label: "Office — документы чата",
        keywords: ["office", "word", "excel", "pdf", "файлы"],
        run: showTool,
      },
    });
    function mount() {
      if (tool) return showTool();
      if (!dock)
        dock = ctx.register({
          id: "office",
          area: "panes",
          title: "Office",
          data: { placement: "right", width: "430px" },
          render: () => <Pane api={api} />,
        });
    }
    mount();
    ctx.onDispose(() => {
      api.alive = false;
      disposePDF();
      close?.();
      dock?.();
      api.memory.clear();
    });
  },
};

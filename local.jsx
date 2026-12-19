import React, { useEffect, useState } from "react";
import {
  getDocument,
  GlobalWorkerOptions,
  Util,
} from "pdfjs-dist/build/pdf.mjs";
import source from "./worker.txt";
let url;
export function disposePDF() {
  if (url) URL.revokeObjectURL(url);
  url = null;
}
export async function receive(load, start) {
  const first = await load({ local: true, fast: true, start });
  if (!first.pdf) return first;
  const total = first.size;
  if (!Number.isSafeInteger(total) || total < 1 || total > 24 * 1024 * 1024)
    throw Error("Размер PDF");
  let offset = 0,
    part = first;
  const buffer = new Uint8Array(total);
  for (;;) {
    if (
      part.identity !== first.identity ||
      part.offset !== offset ||
      part.size !== total ||
      !part.pdf
    )
      throw Error("Изменилась версия");
    const chunk = Uint8Array.from(atob(part.pdf), (c) => c.charCodeAt(0));
    buffer.set(chunk, offset);
    offset += chunk.length;
    if (offset === total) break;
    part = await load({ local: true, offset });
  }
  return { buffer, identity: first.identity };
}
function textLayer(page) {
  return page.getTextContent().then(({ items }) => {
    const words = [],
      vp = page.getViewport({ scale: 1 });
    for (const t of items) {
      if (!t.str?.trim()) continue;
      const m = Util.transform(vp.transform, t.transform);
      const h = Math.max(1, Math.hypot(m[2], m[3])),
        w = t.width || 1;
      for (const part of t.str.matchAll(/\S+/gu)) {
        const x = m[4] + (part.index * w) / t.str.length,
          y = m[5] - h * 0.82;
        words.push([
          part[0],
          (x * 100) / vp.width,
          (y * 100) / vp.height,
          ((x + (part[0].length * w) / t.str.length) * 100) / vp.width,
          ((y + h) * 100) / vp.height,
        ]);
      }
    }
    return words;
  });
}
async function open(bytes, start, life) {
  if (!url)
    url = URL.createObjectURL(new Blob([source], { type: "text/javascript" }));
  GlobalWorkerOptions.workerSrc = url;
  const task = (life.task = getDocument({
    data: bytes.slice(),
    isEvalSupported: false,
    useWorkerFetch: false,
    useWasm: false,
    enableXfa: false,
    disableAutoFetch: true,
    disableStream: true,
    disableRange: true,
    maxImageSize: 25000000,
    canvasMaxAreaInBytes: 64000000,
  }));
  task.onPassword = () => {
    task.destroy().catch(() => {});
    life.fail();
  };
  const pdf = await task.promise;
  if (!pdf.numPages || pdf.numPages > 5000)
    throw Error("Слишком много страниц");
  const position = Math.min(start, pdf.numPages - 1),
    first = await pdf.getPage(position + 1);
  function size(p) {
    const { width, height } = p.getViewport({ scale: 1 });
    if (!Number.isFinite(width + height) || Math.min(width, height) <= 0)
      throw Error("Геометрия");
    return { width, height };
  }
  const pages = Array.from({ length: pdf.numPages }, () => size(first));
  const texts = new Map();
  async function pageAt(n) {
    if (life.dead) throw Error("Закрыто");
    return pdf.getPage(n + 1);
  }
  async function words(n) {
    if (!texts.has(n)) texts.set(n, pageAt(n).then(textLayer));
    return texts.get(n);
  }
  const load = async ({ page: n, thumb, hd }) => {
    if (n === undefined) {
      const list = [];
      for (let i = 0; i < pages.length; i++) {
        if (life.dead) throw Error("Закрыто");
        list.push({ words: await words(i) });
        if (i % 8 === 7) await new Promise((r) => setTimeout(r, 0));
      }
      return { pages: list };
    }
    const p = await pageAt(n),
      s = size(p),
      scale = (thumb ? 200 : hd ? 1900 : 1100) / Math.max(s.width, s.height);
    const viewport = p.getViewport({ scale }),
      canvas = document.createElement("canvas");
    canvas.width = Math.ceil(viewport.width);
    canvas.height = Math.ceil(viewport.height);
    try {
      await p.render({ canvas, viewport, annotationMode: 0 }).promise;
      if (life.dead) throw Error("Закрыто");
      if (thumb) return { bytes: canvas.toDataURL("image/png").split(",")[1] };
      return { canvas, words: await words(n) };
    } finally {
      p.cleanup();
    }
  };
  return {
    data: { pages, position, local: true },
    load,
    async geometry(apply) {
      for (let i = 0; i < pages.length && !life.dead; i += 10) {
        const batch = await Promise.all(
          pages.slice(i, i + 10).map((_, k) => pageAt(i + k).then(size)),
        );
        let changed = false;
        batch.forEach((s, j) => {
          if (
            s.height !== pages[i + j].height ||
            s.width !== pages[i + j].width
          ) {
            pages[i + j] = s;
            changed = true;
          }
        });
        if (changed && !life.dead) apply(pages.slice());
        await new Promise((r) => setTimeout(r, 0));
      }
    },
  };
}
export function Surface({ buffer, start, children, fallback }) {
  const [state, set] = useState(null);
  useEffect(() => {
    const life = {
      dead: false,
      fail() {
        if (!life.dead) set(false);
      },
    };
    open(buffer, start, life)
      .then((v) => {
        if (!life.dead) {
          set(v);
          v.geometry((pages) =>
            set((old) => old && { ...old, data: { ...old.data, pages } }),
          ).catch(life.fail);
        }
      })
      .catch(life.fail);
    return () => {
      life.dead = true;
      life.task?.destroy().catch(() => {});
    };
  }, [buffer]);
  if (state === false) return fallback;
  if (!state) return <div className="notice">Открываю PDF…</div>;
  return children(state);
}

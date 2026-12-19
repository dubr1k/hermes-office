import React from "react";
import { createRoot } from "react-dom/client";
import { atom } from "nanostores";
import { useStore as useValue } from "@nanostores/react";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
const client = new QueryClient(),
  root = createRoot(document.querySelector("main"));
let dock, wide;
const state = {
  focusedStoredSessionId: atom("A"),
  focusedSessionOwner: atom({
    connectionId: "test",
    profile: window.testProfile,
  }),
  focusedSessionId: atom("liveA"),
  profile: atom(window.testProfile),
  connectionId: atom("test"),
  busy: atom(false),
};
function paint() {
  root.render(
    <QueryClientProvider client={client}>
      {(wide || dock)?.render()}
    </QueryClientProvider>,
  );
}
const host = {
  state,
  openWorkspace: (id, spec) => {
    wide = spec;
    paint();
    return () => {
      wide = null;
      spec.onClose();
      paint();
    };
  },
  composer: {
    insertText: async (id, text) => {
      if (id !== "A") throw Error("wrong chat");
      document.querySelector("textarea").value += text;
      return true;
    },
  },
  notify: (o) => console.log(o.message),
};
window.change = (id) => {
  state.focusedStoredSessionId.set(id);
  state.focusedSessionId.set("live" + id);
};
window.start = (p) =>
  p.register({
    register: (c) => {
      if (c.area === "palette") window.palette = c.data.run;
      if (c.area === "panes" && c.data.placement === "right") {
        dock = c;
        paint();
      }
      return () => {
        if (dock === c) dock = null;
        paint();
      };
    },
    onDispose: () => {},
    rest: async (path, { body }) => {
      let res = await fetch(path, {
        method: "POST",
        body: JSON.stringify(body),
      });
      if (!res.ok) throw Error("HTTP " + res.status);
      return res.json();
    },
    os: { writeClipboard: async () => true },
  });
export const PALETTE_AREA = "palette";
export { React as default, host, useValue, useQuery, atom };
export const { useState, useRef, useEffect, useLayoutEffect, useMemo } = React;

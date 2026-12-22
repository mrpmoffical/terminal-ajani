import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, type ReactNode } from "react";
import { toast } from "sonner";
import { b64e } from "./crypto";
import { connect, loadLink, pairWithQr, saveLink, LinkError, type Conn as LinkConn, type LinkInfo } from "./link";
import type { ApprovalRequest, ChatMessage, Conn, Grant, Hardware, Policy, TerminalInfo } from "./types";

const DEVICE_KEY = "ajan.device";
const CHAT_KEY = "ajan.chat";
const MAX_LINES = 600;

interface State {
  token: string | null;
  deviceName: string;
  conn: Conn;
  messages: ChatMessage[];
  approvals: ApprovalRequest[];
  terminals: Record<string, TerminalInfo>;
  hardware: Hardware | null;
  policies: Policy[];
  grants: Grant[];
  locked: boolean;
  systemOff: boolean;
  voice: boolean;
  machine: { model?: string; gpu?: string; ram_gb?: number };
}

type Action =
  | { t: "token"; token: string | null; deviceName?: string }
  | { t: "conn"; conn: Conn }
  | { t: "off"; off: boolean }
  | { t: "state"; data: any }
  | { t: "add"; msg: ChatMessage }
  | { t: "patch"; id: string; patch: Partial<ChatMessage> }
  | { t: "step"; label: string; ok?: boolean; tool?: string }
  | { t: "reply"; id: string; text: string }
  | { t: "clear" }
  | { t: "approval"; req: ApprovalRequest }
  | { t: "approval_done"; id: string }
  | { t: "term_new"; info: any }
  | { t: "term_close"; id: string }
  | { t: "term_line"; id: string; line: string }
  | { t: "hardware"; data: Hardware }
  | { t: "grants"; grants: Grant[] };

function loadChat(): ChatMessage[] {
  try {
    return (JSON.parse(localStorage.getItem(CHAT_KEY) || "[]") as ChatMessage[]).map((m) =>
      m.pending ? { ...m, pending: false, text: m.text || "Bağlantı koptuğu için yanıt alınamadı." } : m,
    );
  } catch {
    return [];
  }
}

const initial: State = {
  token: loadLink()?.dev ?? null,
  deviceName: localStorage.getItem(DEVICE_KEY) || "",
  conn: "connecting",
  messages: loadChat(),
  approvals: [],
  terminals: {},
  hardware: null,
  policies: [],
  grants: [],
  locked: false,
  systemOff: false,
  voice: false,
  machine: {},
};

function toTerminal(t: any): TerminalInfo {
  return { id: t.id, name: t.name, shell: t.shell, cwd: t.cwd, busy_with: t.busy_with ?? null,
    lines: t.tail ? String(t.tail).split("\n").slice(-MAX_LINES) : [] };
}

function reducer(s: State, a: Action): State {
  switch (a.t) {
    case "token":
      return { ...s, token: a.token, deviceName: a.deviceName ?? s.deviceName };
    case "conn":
      return { ...s, conn: a.conn };
    case "off":
      return { ...s, systemOff: a.off };
    case "state": {
      const d = a.data;
      const next: State = { ...s, policies: d.policies ?? s.policies, grants: d.grants ?? s.grants,
        locked: d.locked ?? s.locked, voice: d.voice ?? s.voice, machine: d.machine ?? s.machine };
      if (d.terminals) {
        next.terminals = Object.fromEntries(d.terminals.map((t: any) => [t.id, toTerminal(t)]));
      }
      if (d.approvals) {
        const now = Date.now();
        next.approvals = d.approvals.map((r: any) => ({ ...r, receivedAt: now - Math.max(0, (Date.now() / 1000 - r.created) * 1000) }));
      }
      if (d.recent_replies) {
        let msgs = next.messages;
        for (const r of d.recent_replies) {
          msgs = msgs.map((m) => (m.id === `a-${r.id}` && m.pending ? { ...m, pending: false, text: r.text } : m));
        }
        next.messages = msgs;
      }
      return next;
    }
    case "add":
      return { ...s, messages: [...s.messages, a.msg].slice(-150) };
    case "patch":
      return { ...s, messages: s.messages.map((m) => (m.id === a.id ? { ...m, ...a.patch } : m)) };
    case "step": {
      const idx = [...s.messages].reverse().findIndex((m) => m.pending);
      if (idx < 0) return s;
      const i = s.messages.length - 1 - idx;
      const m = s.messages[i];
      let steps = m.steps ?? [];
      if (a.ok !== undefined) {
        // son açık adımı kapat
        const j = [...steps].reverse().findIndex((x) => x.ok === undefined);
        if (j >= 0) {
          const k = steps.length - 1 - j;
          steps = steps.map((x, n) => (n === k ? { ...x, ok: a.ok } : x));
        }
      } else {
        steps = [...steps, { label: a.label }].slice(-8);
      }
      const msgs = s.messages.slice();
      msgs[i] = { ...m, steps };
      return { ...s, messages: msgs };
    }
    case "reply":
      if (s.messages.some((m) => m.id === `a-${a.id}`)) {
        return { ...s, messages: s.messages.map((m) => (m.id === `a-${a.id}` ? { ...m, pending: false, text: a.text } : m)) };
      }
      return { ...s, messages: [...s.messages, { id: `a-${a.id}`, role: "agent", text: a.text, ts: Date.now() }] };
    case "clear":
      return { ...s, messages: [] };
    case "approval":
      if (s.approvals.some((x) => x.id === a.req.id)) return s;
      return { ...s, approvals: [...s.approvals, a.req] };
    case "approval_done":
      return { ...s, approvals: s.approvals.filter((x) => x.id !== a.id) };
    case "term_new":
      return { ...s, terminals: { ...s.terminals, [a.info.id]: toTerminal(a.info) } };
    case "term_close": {
      const { [a.id]: _gone, ...rest } = s.terminals;
      return { ...s, terminals: rest };
    }
    case "term_line": {
      const t = s.terminals[a.id];
      if (!t) return s;
      const lines = t.lines.length >= MAX_LINES ? [...t.lines.slice(-MAX_LINES + 1), a.line] : [...t.lines, a.line];
      return { ...s, terminals: { ...s.terminals, [a.id]: { ...t, lines } } };
    }
    case "hardware":
      return { ...s, hardware: a.data };
    case "grants":
      return { ...s, grants: a.grants };
  }
}

interface Api {
  state: State;
  pair: (qrText: string, name: string) => Promise<void>;
  link: () => LinkInfo | null;
  shutdownSystem: () => void;
  send: (obj: any) => void;
  prompt: (text: string, voice?: boolean) => void;
  decide: (id: string, decision: "once" | "session" | "deny") => void;
  command: (text: string) => void;
  transcribe: (blob: Blob) => Promise<string>;
  setHardware: (on: boolean) => void;
  clearChat: () => void;
  logout: (revoke: boolean) => void;
}

const Ctx = createContext<Api | null>(null);
export const useAgent = () => useContext(Ctx)!;

const uid = () => Math.random().toString(36).slice(2, 10);

export function AgentProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initial);
  const connRef = useRef<LinkConn | null>(null);
  const freshConn = useRef<LinkConn | null>(null);  // eşleşmeden hemen sonra açık gelen bağlantı
  const hwRef = useRef(false);
  const retry = useRef(0);
  const voiceWait = useRef(new Map<string, { ok: (t: string) => void; fail: (e: Error) => void }>());
  const rawSend = (obj: any): boolean => {
    const c = connRef.current;
    if (!c || c.ws.readyState !== WebSocket.OPEN) return false;
    c.ws.send(c.session.seal(obj));
    return true;
  };

  useEffect(() => {
    localStorage.setItem(CHAT_KEY, JSON.stringify(state.messages.filter((m) => !m.image).slice(-80)));
  }, [state.messages]);

  const handle = useCallback((msg: any) => {
    switch (msg.type) {
      case "hello":
        retry.current = 0;
        dispatch({ t: "conn", conn: "online" });
        dispatch({ t: "off", off: false });
        dispatch({ t: "state", data: msg });
        if (msg.device?.name) localStorage.setItem(DEVICE_KEY, msg.device.name);
        if (hwRef.current) rawSend({ type: "hardware", on: true });
        break;
      case "state":
        dispatch({ t: "state", data: msg });
        break;
      case "unauthorized":
        saveLink(null);
        dispatch({ t: "token", token: null });
        toast.error("Bu telefonun eşleşmesi kaldırılmış. Yeniden eşleştirin.");
        break;
      case "voice_text": {
        const w = voiceWait.current.get(msg.id);
        voiceWait.current.delete(msg.id);
        if (w) msg.error ? w.fail(new Error(msg.error)) : w.ok(msg.text);
        break;
      }
      case "reply":
        dispatch({ t: "reply", id: msg.id, text: msg.text });
        break;
      case "shutdown":
        dispatch({ t: "off", off: true });
        break;
      case "notice":
        toast(msg.text);
        break;
      case "image":
        dispatch({ t: "add", msg: { id: uid(), role: "agent", text: msg.caption || "", image: msg.data, ts: Date.now() } });
        break;
      case "approval_request":
        dispatch({ t: "approval", req: { ...msg.request, receivedAt: Date.now() } });
        navigator.vibrate?.([60, 40, 60]);
        break;
      case "approval_closed":
        dispatch({ t: "approval_done", id: msg.id });
        break;
      case "hardware":
        dispatch({ t: "hardware", data: msg.data });
        break;
      case "event": {
        const { type, data } = msg.event;
        if (type === "tool_call" && data.conversation === "mobile") dispatch({ t: "step", label: data.summary });
        else if (type === "tool_result" && data.conversation === "mobile") dispatch({ t: "step", label: "", ok: !data.is_error });
        else if (type === "terminal_created") dispatch({ t: "term_new", info: data });
        else if (type === "terminal_closed") dispatch({ t: "term_close", id: data.terminal_id });
        else if (type === "terminal_output") dispatch({ t: "term_line", id: data.terminal_id, line: data.line });
        else if (type === "terminal_command") dispatch({ t: "term_line", id: data.terminal_id, line: `❯ ${data.command}` });
        else if (type === "grants_changed") dispatch({ t: "grants", grants: data.grants });
        else if (type === "user_message" || type === "assistant_message") {
          const src = data.channel === "cli" ? "Terminal" : data.channel === "desktop" ? "Masaüstü" : data.channel;
          dispatch({ t: "add", msg: { id: uid(), role: "remote", text: data.text, ts: Date.now(),
            source: `${src} · ${type === "user_message" ? "siz" : "ajan"}` } });
        }
        break;
      }
    }
  }, []);

  // Bağlantı: Wi-Fi -> tünel -> buluşma noktası; kopunca artan aralıklarla yeniden dener
  useEffect(() => {
    if (!state.token) return;
    let stopped = false;
    let busy = false;
    let timer: number | undefined;
    const attach = (c: LinkConn) => {
      connRef.current = c;
      retry.current = 0;
      c.ws.onmessage = (e) => {
        let msg: any;
        try { msg = c.session.open(e.data); } catch { c.ws.close(); return; }
        handle(msg);
      };
      c.ws.onclose = () => {
        if (connRef.current === c) connRef.current = null;
        if (stopped) return;
        dispatch({ t: "conn", conn: "offline" });
        schedule();
      };
      handle(c.hello);
    };
    const schedule = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(open, Math.min(20000, 1000 * 2 ** retry.current++));
    };
    const open = async () => {
      if (stopped || busy || connRef.current) return;
      const link = loadLink();
      if (!link) { dispatch({ t: "token", token: null }); return; }
      busy = true;
      dispatch({ t: "conn", conn: "connecting" });
      try {
        const { conn } = await connect(link);
        if (stopped) { conn.ws.close(); return; }
        attach(conn);
      } catch (e) {
        if (e instanceof LinkError && e.code === "unknown_device") {
          saveLink(null);
          dispatch({ t: "token", token: null });
          toast.error("Bu telefonun eşleşmesi bilgisayarda kaldırılmış. Yeniden QR okutun.");
          return;
        }
        if (!stopped) { dispatch({ t: "conn", conn: "offline" }); schedule(); }
      } finally {
        busy = false;
      }
    };
    if (freshConn.current) {
      const c = freshConn.current;
      freshConn.current = null;
      attach(c);
    } else open();
    const onVisible = () => {
      if (document.visibilityState === "visible" && !connRef.current) { retry.current = 0; window.clearTimeout(timer); open(); }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
      connRef.current?.ws.close();
      connRef.current = null;
    };
  }, [state.token, handle]);

  const send = useCallback((obj: any) => {
    if (!rawSend(obj)) toast.error("Bilgisayara bağlı değil");
  }, []);

  const api = useMemo<Api>(() => ({
    state,
    send,
    async pair(qrText, name) {
      const { conn, link } = await pairWithQr(qrText, name);
      freshConn.current = conn;
      localStorage.setItem(DEVICE_KEY, conn.hello.device?.name || name);
      dispatch({ t: "token", token: link.dev, deviceName: conn.hello.device?.name || name });
    },
    link: loadLink,
    prompt(text, voice) {
      const id = uid();
      if (!connRef.current || connRef.current.ws.readyState !== WebSocket.OPEN) {
        toast.error("Bilgisayara bağlı değil");
        return;
      }
      dispatch({ t: "add", msg: { id: `u-${id}`, role: "user", text, ts: Date.now(), voice } });
      if (!text.startsWith("/")) dispatch({ t: "add", msg: { id: `a-${id}`, role: "agent", text: "", ts: Date.now(), pending: true, steps: [] } });
      else dispatch({ t: "add", msg: { id: `a-${id}`, role: "agent", text: "", ts: Date.now(), pending: true } });
      rawSend({ type: "prompt", id, text });
    },
    decide(id, decision) {
      send({ type: "approval_response", id, decision });
      dispatch({ t: "approval_done", id });
    },
    command(text) { send({ type: "command", text }); },
    shutdownSystem() { send({ type: "shutdown" }); },
    async transcribe(blob) {
      const data = b64e(new Uint8Array(await blob.arrayBuffer()));
      const id = uid();
      return await new Promise<string>((ok, fail) => {
        voiceWait.current.set(id, { ok, fail });
        if (!rawSend({ type: "voice", id, mime: blob.type || "audio/webm", data })) {
          voiceWait.current.delete(id);
          fail(new Error("Bilgisayara bağlı değil"));
        }
        setTimeout(() => {
          if (voiceWait.current.delete(id)) fail(new Error("Ses çözme zaman aşımına uğradı"));
        }, 90000);
      });
    },
    setHardware(on) {
      hwRef.current = on;
      rawSend({ type: "hardware", on });
    },
    clearChat() { dispatch({ t: "clear" }); },
    logout(revoke) {
      if (revoke) send({ type: "unpair" });
      saveLink(null);
      localStorage.removeItem(CHAT_KEY);
      dispatch({ t: "clear" });
      dispatch({ t: "token", token: null });
    },
  }), [state, send]);

  return <Ctx.Provider value={api}>{children}</Ctx.Provider>;
}

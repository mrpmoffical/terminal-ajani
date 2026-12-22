// Bilgisayara bağlanma: önce aynı Wi-Fi adresleri, sonra internet tüneli; adresler değiştiyse
// buluşma noktasından (ntfy) şifreli güncel adresleri okur. Tüm trafik crypto.ts ile uçtan uca şifreli.
import { Capacitor, CapacitorHttp } from "@capacitor/core";
import { b64d, b64e, decodeQr, openRendezvous, randomBytes, rendezvousTopic, Session, type PairQr } from "./crypto";

const LINK_KEY = "ajan.link";

export interface LinkInfo {
  dev: string;        // cihaz kimliği (bilgisayarın verdiği)
  k: string;          // 256 bit anahtar (QR'dan); yalnızca bu telefonda saklanır
  lan: string[];      // http://192.168.x.x:47822
  tunnel: string;     // https://xxx.trycloudflare.com
  rdv: string;        // https://ntfy.sh
  last?: string;      // en son başarılı adres
  pc?: string;        // bilgisayar adı
}

export function loadLink(): LinkInfo | null {
  try {
    const l = JSON.parse(localStorage.getItem(LINK_KEY) || "null");
    return l && l.dev && l.k ? l : null;
  } catch {
    return null;
  }
}

export function saveLink(l: LinkInfo | null) {
  if (l) localStorage.setItem(LINK_KEY, JSON.stringify(l));
  else localStorage.removeItem(LINK_KEY);
}

export class LinkError extends Error {
  constructor(public code: string, message: string) { super(message); }
}

function wsFor(base: string): string {
  return base.replace(/^http/i, "ws").replace(/\/+$/, "") + "/api/ws";
}

export interface Conn {
  ws: WebSocket;
  session: Session;
  hello: any;
  url: string;
}

/** Tek adres dener: selamlaşma + şifreli ilk mesaj. Başarılıysa ilk "hello" mesajıyla birlikte döner. */
function attempt(base: string, key: Uint8Array, first: object, sealed: object, timeoutMs: number): Promise<Conn> {
  return new Promise((resolve, reject) => {
    let ws: WebSocket;
    try {
      ws = new WebSocket(wsFor(base));
    } catch (e) {
      reject(e);
      return;
    }
    let session: Session | null = null;
    let done = false;
    const finish = (err: Error | null, conn?: Conn) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      if (err) {
        ws.onclose = null;
        try { ws.close(); } catch { /* yoksay */ }
        reject(err);
      } else resolve(conn!);
    };
    const timer = setTimeout(() => finish(new Error("zaman aşımı")), timeoutMs);
    const cn = randomBytes(16);
    ws.onopen = () => ws.send(JSON.stringify({ ...first, t: "hello", v: 1, cn: b64e(cn) }));
    ws.onerror = () => finish(new Error("bağlanılamadı"));
    ws.onclose = () => finish(new Error("bağlantı kapandı"));
    ws.onmessage = (e) => {
      try {
        if (!session) {
          const msg = JSON.parse(e.data);
          if (msg.t === "error") return finish(new LinkError(msg.code, msg.message || msg.code));
          if (msg.t !== "challenge") return finish(new Error("beklenmeyen yanıt"));
          session = new Session(key, cn, b64d(msg.sn));
          ws.send(session.seal(sealed));
          return;
        }
        const hello = session.open(e.data);
        if (hello.type !== "hello") return finish(new Error("beklenmeyen yanıt"));
        ws.onmessage = null;
        ws.onerror = null;
        ws.onclose = null;
        finish(null, { ws, session, hello, url: base });
      } catch (err) {
        finish(err as Error);
      }
    };
  });
}

async function tryAll(bases: string[], key: Uint8Array, first: object, sealed: object, stopOnFirst: boolean) {
  let fatal: LinkError | null = null;
  for (const base of bases) {
    try {
      return await attempt(base, key, first, sealed, base.startsWith("https") ? 12000 : 3500);
    } catch (e) {
      if (e instanceof LinkError) {
        fatal = e;
        if (stopOnFirst || e.code === "unknown_device") throw e;
      }
    }
  }
  if (fatal) throw fatal;
  return null;
}

function candidates(l: { lan: string[]; tunnel: string; last?: string }): string[] {
  const list = [l.last, ...l.lan, l.tunnel].filter((x): x is string => !!x);
  return [...new Set(list)];
}

/** Buluşma noktasından güncel adresleri okur (şifreli; yalnızca bu telefonun anahtarı açar). */
async function fetchRendezvous(rdv: string, key: Uint8Array): Promise<{ lan: string[]; tunnel: string } | null> {
  if (!rdv) return null;
  const url = `${rdv.replace(/\/+$/, "")}/${rendezvousTopic(key)}/json?poll=1&since=latest`;
  let text = "";
  try {
    if (Capacitor.isNativePlatform()) {
      const r = await CapacitorHttp.get({ url, responseType: "text" });
      text = typeof r.data === "string" ? r.data : JSON.stringify(r.data);
    } else {
      text = await (await fetch(url)).text();
    }
  } catch {
    return null;
  }
  let best: any = null;
  for (const line of text.split("\n")) {
    try {
      const m = JSON.parse(line);
      if (m.event !== "message" || !m.message) continue;
      const data = openRendezvous(key, m.message);
      if (!best || (data.ts ?? 0) >= (best.ts ?? 0)) best = data;
    } catch { /* başka/bozuk mesaj */ }
  }
  return best ? { lan: best.lan || [], tunnel: best.tunnel || "" } : null;
}

/** Kayıtlı cihaz olarak bağlanır. Adresler eskiyse buluşma noktasından yenilerini alır. */
export async function connect(link: LinkInfo): Promise<{ conn: Conn; link: LinkInfo }> {
  const key = b64d(link.k);
  const first = { dev: link.dev };
  let conn = await tryAll(candidates(link), key, first, { t: "auth" }, false);
  let updated = link;
  if (!conn) {
    const fresh = await fetchRendezvous(link.rdv, key);
    if (fresh) {
      updated = { ...link, ...fresh };
      conn = await tryAll(candidates({ ...fresh }), key, first, { t: "auth" }, false);
    }
  }
  if (!conn) throw new Error("Bilgisayara ulaşılamadı");
  const addr = conn.hello.addresses;
  updated = { ...updated, last: conn.url, ...(addr ? { lan: addr.lan || updated.lan, tunnel: addr.tunnel || updated.tunnel } : {}) };
  saveLink(updated);
  return { conn, link: updated };
}

/** QR içeriğiyle eşleşir ve bağlantıyı açık döndürür. */
export async function pairWithQr(text: string, name: string): Promise<{ conn: Conn; link: LinkInfo }> {
  const qr: PairQr | null = decodeQr(text);
  if (!qr) throw new Error("Bu QR, Terminal Ajanı eşleştirme kodu değil.");
  const key = b64d(qr.k);
  let conn = await tryAll(candidates({ lan: qr.l || [], tunnel: qr.t || "" }), key, { pid: qr.p },
    { t: "pair", name }, true).catch((e) => {
    if (e instanceof LinkError && e.code === "pairing_expired") {
      throw new Error("QR'ın süresi dolmuş veya kullanılmış. Bilgisayarda yeni QR oluşturun.");
    }
    throw e;
  });
  if (!conn) {
    // Telefon ev ağında değil ve tünel QR'a henüz girmemişse: adresi buluşma noktasından bekle
    for (let i = 0; i < 6 && !conn; i++) {
      const fresh = await fetchRendezvous(qr.r, key);
      if (fresh?.tunnel) conn = await tryAll([fresh.tunnel], key, { pid: qr.p }, { t: "pair", name }, true);
      if (!conn) await new Promise((r) => setTimeout(r, 2500));
    }
  }
  if (!conn) {
    throw new Error("Bilgisayara ulaşılamadı. Aynı Wi-Fi'da olun ya da bilgisayarda internet tünelinin açılmasını bekleyin.");
  }
  const addr = conn.hello.addresses || {};
  const link: LinkInfo = {
    dev: conn.hello.device.id, k: qr.k, lan: addr.lan || qr.l || [], tunnel: addr.tunnel || qr.t || "",
    rdv: qr.r || "", last: conn.url, pc: qr.n,
  };
  saveLink(link);
  return { conn, link };
}

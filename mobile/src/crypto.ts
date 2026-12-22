// Bilgisayarla uçtan uca şifreli kanal (sunucudaki securechannel.py ile birebir aynı).
// AES-256-GCM, oturum anahtarları HKDF-SHA256(K, cn||sn). Saf JS (noble): her ortamda çalışır.
import { gcm } from "@noble/ciphers/aes.js";
import { hkdf } from "@noble/hashes/hkdf.js";
import { hmac } from "@noble/hashes/hmac.js";
import { sha256 } from "@noble/hashes/sha2.js";

const enc = new TextEncoder();
const dec = new TextDecoder();

export function randomBytes(n: number): Uint8Array {
  const b = new Uint8Array(n);
  crypto.getRandomValues(b);
  return b;
}

export function b64e(b: Uint8Array): string {
  let s = "";
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return btoa(s);
}

export function b64d(s: string): Uint8Array {
  const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function concat(a: Uint8Array, b: Uint8Array): Uint8Array {
  const out = new Uint8Array(a.length + b.length);
  out.set(a);
  out.set(b, a.length);
  return out;
}

function counterNonce(ctr: number): Uint8Array {
  const n = new Uint8Array(12);
  new DataView(n.buffer).setBigUint64(4, BigInt(ctr));
  return n;
}

export class Session {
  private send: Uint8Array;
  private recv: Uint8Array;
  private sendCtr = 0;
  private recvCtr = 0;

  constructor(key: Uint8Array, cn: Uint8Array, sn: Uint8Array) {
    const salt = concat(cn, sn);
    this.send = hkdf(sha256, key, salt, enc.encode("ta1 c2s"), 32);
    this.recv = hkdf(sha256, key, salt, enc.encode("ta1 s2c"), 32);
  }

  seal(obj: unknown): string {
    const nonce = counterNonce(this.sendCtr++);
    const ct = gcm(this.send, nonce).encrypt(enc.encode(JSON.stringify(obj)));
    return b64e(concat(nonce, ct));
  }

  open(frame: string): any {
    const raw = b64d(frame);
    const nonce = raw.subarray(0, 12);
    const expected = counterNonce(this.recvCtr);
    if (nonce.length !== 12 || nonce.some((v, i) => v !== expected[i])) throw new Error("sıra dışı mesaj");
    const pt = gcm(this.recv, nonce).decrypt(raw.subarray(12));
    this.recvCtr++;
    return JSON.parse(dec.decode(pt));
  }
}

export function rendezvousTopic(key: Uint8Array): string {
  const h = hmac(sha256, key, enc.encode("ta1 rendezvous topic"));
  return "ta1-" + Array.from(h, (b) => b.toString(16).padStart(2, "0")).join("").slice(0, 40);
}

export function openRendezvous(key: Uint8Array, text: string): any {
  const raw = b64d(text);
  const k = hkdf(sha256, key, undefined, enc.encode("ta1 rendezvous"), 32);
  const pt = gcm(k, raw.subarray(0, 12), enc.encode("ta1-rdv")).decrypt(raw.subarray(12));
  return JSON.parse(dec.decode(pt));
}

export interface PairQr { v: number; p: string; k: string; l: string[]; t: string; r: string; n?: string }

export function decodeQr(text: string): PairQr | null {
  if (!text.startsWith("TA1.")) return null;
  try {
    const obj = JSON.parse(dec.decode(b64d(text.slice(4))));
    return obj && obj.v === 1 && obj.p && obj.k ? obj : null;
  } catch {
    return null;
  }
}

"""Dosya araçları. Yalnızca config'teki izinli kök klasörlerin içinde çalışır."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from .base import Describe, ToolOutput, ToolRegistry, ToolSpec, obj_schema, truncate_middle

BLOCKED_NAMES = {".ssh", ".gnupg", ".aws", ".azure", "credentials", ".env", "id_rsa", "id_ed25519",
                 "login data", "cookies", "web data", "local state"}


class PathPolicy:
    def __init__(self, roots: list[str]) -> None:
        self.roots = [Path(os.path.expandvars(r)).expanduser().resolve() for r in roots]

    def check(self, raw: str) -> Path:
        path = Path(os.path.expandvars(raw)).expanduser()
        if not path.is_absolute():
            path = Path.home() / path
        path = path.resolve()
        if not any(path == r or r in path.parents for r in self.roots):
            raise PermissionError(f"{path} izinli klasörlerin dışında ({', '.join(map(str, self.roots))}).")
        if any(part.lower() in BLOCKED_NAMES for part in path.parts):
            raise PermissionError(f"{path} hassas bir konum (anahtar/parola/çerez); erişim kapalı.")
        return path


def register_file_tools(registry: ToolRegistry, config) -> None:
    policy = PathPolicy(config.get("files.allowed_roots", ["~"]))
    max_bytes = int(config.get("files.max_read_bytes", 200_000))

    def _describe(verb: str, risk: str):
        def inner(args) -> Describe:
            path = policy.check(args["path"])  # izin dışı yol: onaya bile gelmeden hata
            scope = str(path if path.is_dir() else path.parent)
            return Describe(f"{verb}: {path}", scope=scope, risk=risk)
        return inner

    async def list_directory(args):
        path = policy.check(args["path"])
        entries = []
        for entry in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:500]:
            try:
                size = "" if entry.is_dir() else f" {entry.stat().st_size:,} B"
            except OSError:
                size = ""
            entries.append(("📁 " if entry.is_dir() else "   ") + entry.name + size)
        return ToolOutput(f"{path}\n" + ("\n".join(entries) or "(boş)"))

    registry.register(ToolSpec(
        name="list_directory",
        description="Bir klasörün içeriğini listeler.",
        input_schema=obj_schema({"path": {"type": "string"}}, ["path"]),
        category="files.read",
        handler=list_directory,
        describe=_describe("Klasörü listele", "low"),
        tags={"files"},
    ))

    async def read_text_file(args):
        path = policy.check(args["path"])
        if path.stat().st_size > max_bytes * 5:
            return ToolOutput(f"Dosya çok büyük ({path.stat().st_size:,} B).", is_error=True)
        text = await asyncio.to_thread(path.read_text, encoding="utf-8", errors="replace")
        return ToolOutput(truncate_middle(text, max_bytes))

    registry.register(ToolSpec(
        name="read_text_file",
        description="Bir metin dosyasını okur.",
        input_schema=obj_schema({"path": {"type": "string"}}, ["path"]),
        category="files.read",
        handler=read_text_file,
        describe=_describe("Dosyayı oku", "low"),
        tags={"files"},
    ))

    async def write_text_file(args):
        path = policy.check(args["path"])
        if path.exists() and not args.get("overwrite", False):
            return ToolOutput(f"{path} zaten var; üzerine yazmak için overwrite=true verin.", is_error=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_text, args["content"], encoding="utf-8")
        return ToolOutput(f"Yazıldı: {path} ({len(args['content'])} karakter)")

    def describe_write(args) -> Describe:
        path = policy.check(args["path"])
        verb = "Dosyanın ÜZERİNE YAZ" if path.exists() else "Yeni dosya oluştur"
        preview = args["content"][:300]
        return Describe(f"{verb}: {path}", scope=str(path.parent), risk="high" if path.exists() else "medium",
                        details=f"İçerik önizleme:\n{preview}")

    registry.register(ToolSpec(
        name="write_text_file",
        description="Metin dosyası oluşturur ya da (overwrite=true ile) üzerine yazar.",
        input_schema=obj_schema({
            "path": {"type": "string"}, "content": {"type": "string"}, "overwrite": {"type": "boolean"},
        }, ["path", "content"]),
        category="files.write",
        handler=write_text_file,
        describe=describe_write,
        tags={"files"},
    ))

    async def find_files(args):
        root = policy.check(args["path"])
        pattern = args["pattern"]
        hits = []
        for p in root.rglob(pattern):
            hits.append(str(p))
            if len(hits) >= 200:
                break
        return ToolOutput("\n".join(hits) or "Eşleşme yok.")

    registry.register(ToolSpec(
        name="find_files",
        description="Bir klasör altında glob desenine uyan dosyaları bulur (ör. '*.pdf', '**/rapor*').",
        input_schema=obj_schema({"path": {"type": "string"}, "pattern": {"type": "string"}}, ["path", "pattern"]),
        category="files.read",
        handler=find_files,
        describe=_describe("Dosya ara", "low"),
        tags={"files"},
    ))

"""Masaüstü uygulaması (PySide6).

Yapı: Qt arayüzü ana iş parçacığında; ajan çekirdeği, yerel sunucu ve telefon sunucusu ayrı bir
iş parçacığındaki asyncio döngüsünde çalışır. İki taraf Qt sinyalleri ve
`asyncio.run_coroutine_threadsafe` ile haberleşir.
"""

from __future__ import annotations

import asyncio
import html
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, QThreadPool, QRunnable, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QComboBox, QMessageBox, QDialog, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QMainWindow, QMenu, QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QSystemTrayIcon,
    QTableWidget, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from ..config import CATEGORIES, Config
from ..context import Channel
from ..permissions import ActionRequest, FutureApprover
from ..runtime import Runtime
from ..tools import hardware

RISK_COLOR = {"low": "#3fb950", "medium": "#d29922", "high": "#f85149", "critical": "#ff0000"}
STYLE = """
QWidget { background: #0d1117; color: #e6edf3; font-family: 'Segoe UI', sans-serif; font-size: 10pt; }
QLineEdit, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget, QComboBox {
  background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 4px; }
QPushButton { background: #21262d; border: 1px solid #30363d; border-radius: 6px; padding: 6px 12px; }
QPushButton:hover { background: #30363d; }
QPushButton:disabled { color: #6e7681; background: #161b22; border-color: #21262d; }
QPushButton#primary:enabled { background: #238636; border-color: #2ea043; }
QPushButton#danger:enabled { background: #8b1a1a; border-color: #f85149; }
QTabBar::tab { background: #161b22; padding: 6px 14px; border: 1px solid #30363d; border-bottom: none; }
QTabBar::tab:selected { background: #1f6feb; }
QProgressBar { border: 1px solid #30363d; border-radius: 5px; text-align: center; background: #161b22; }
QProgressBar::chunk { background: #1f6feb; border-radius: 5px; }
QGroupBox { border: 1px solid #30363d; border-radius: 6px; margin-top: 12px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
"""


def make_icon() -> QIcon:
    from pathlib import Path

    png = Path(__file__).resolve().parent.parent / "assets" / "icon-192.png"
    if png.exists():
        return QIcon(str(png))
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#1f6feb"))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 12, 12)
    p.setPen(QColor("white"))
    p.setFont(QFont("Consolas", 22, QFont.Bold))
    p.drawText(pix.rect(), Qt.AlignCenter, ">_")
    p.end()
    return QIcon(pix)


class Bridge(QObject):
    event = Signal(dict)
    approval = Signal(dict)
    reply = Signal(str)
    started = Signal(dict)
    shutdown = Signal()


class CoreThread(threading.Thread):
    """Ajan çekirdeğini kendi asyncio döngüsünde çalıştırır."""

    def __init__(self, config: Config, bridge: Bridge) -> None:
        super().__init__(daemon=True, name="ajan-core")
        self.config = config
        self.bridge = bridge
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.runtime: Runtime | None = None
        self.approver: FutureApprover | None = None
        self.channel: Channel | None = None

    def run(self) -> None:
        asyncio.set_event_loop(self.loop)

        async def on_request(req: ActionRequest):
            self.bridge.approval.emit(req.to_dict())

        self.approver = FutureApprover(on_request)
        self.runtime = Runtime(self.config, desktop_approver=self.approver, on_shutdown=self.bridge.shutdown.emit)
        self.channel = Channel("desktop", self.approver, conversation_id="desktop")
        self.loop.run_until_complete(self.runtime.start())
        self._fwd = self.loop.create_task(self._forward_events())
        self.bridge.started.emit(dict(self.runtime.status))
        self.ready.set()
        self.loop.run_forever()

    async def _forward_events(self) -> None:
        q = self.runtime.core.bus.subscribe()
        while True:
            ev = await q.get()
            self.bridge.event.emit(ev.to_dict())

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def call(self, fn, *args):
        self.loop.call_soon_threadsafe(fn, *args)

    def stop(self) -> None:
        if not self.loop.is_running():
            return
        if self.runtime:
            async def shutdown():
                self._fwd.cancel()
                await self.runtime.stop()

            fut = self.submit(shutdown())
            try:
                fut.result(timeout=8)
            except Exception:
                pass
        self.loop.call_soon_threadsafe(self.loop.stop)


class ApprovalDialog(QDialog):
    def __init__(self, req: dict, on_decide, timeout_s: int, parent=None) -> None:
        super().__init__(parent)
        self.req = req
        self.on_decide = on_decide
        self.remaining = timeout_s
        self.decided = False
        self.setWindowTitle("Onay gerekiyor — Terminal Ajanı")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setMinimumWidth(520)
        color = RISK_COLOR.get(req.get("risk"), "#d29922")
        lay = QVBoxLayout(self)
        head = QLabel(f"<span style='color:{color};font-weight:bold'>● {req.get('risk_label', '').upper()} RİSK</span>"
                      f" &nbsp; {html.escape(req.get('category_label', ''))} &nbsp; <i>{html.escape(req.get('agent', ''))}</i>")
        lay.addWidget(head)
        summary = QLabel(html.escape(req.get("summary", "")))
        summary.setWordWrap(True)
        summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        summary.setStyleSheet("font-size: 11pt; font-family: Consolas, monospace; padding: 8px; background:#161b22;")
        lay.addWidget(summary)
        if req.get("details"):
            det = QPlainTextEdit(req["details"])
            det.setReadOnly(True)
            det.setMaximumHeight(140)
            lay.addWidget(det)
        self.timer_label = QLabel()
        lay.addWidget(self.timer_label)
        row = QHBoxLayout()
        yes = QPushButton("Evet (bir kez)")
        yes.setObjectName("primary")
        yes.clicked.connect(lambda: self._decide("once"))
        row.addWidget(yes)
        if req.get("risk") != "critical" and req.get("scope"):
            sess = QPushButton(f"Oturum boyunca: {req.get('scope')[:30]}")
            sess.clicked.connect(lambda: self._decide("session"))
            row.addWidget(sess)
        no = QPushButton("Hayır")
        no.setObjectName("danger")
        no.clicked.connect(lambda: self._decide("deny"))
        no.setDefault(True)
        row.addWidget(no)
        lay.addLayout(row)
        self._tick()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)

    def _tick(self) -> None:
        self.timer_label.setText(f"<span style='color:#8b949e'>{self.remaining} sn içinde cevap verilmezse reddedilir.</span>")
        self.remaining -= 1
        if self.remaining < 0:
            self._decide("deny")

    def _decide(self, decision: str) -> None:
        if self.decided:
            return
        self.decided = True
        self.timer.stop()
        self.on_decide(self.req["id"], decision)
        self.accept()

    def closeEvent(self, event) -> None:  # pencere kapatılırsa: hayır
        self._decide("deny")
        super().closeEvent(event)


class _Worker(QRunnable):
    def __init__(self, fn, done) -> None:
        super().__init__()
        self.fn, self.done = fn, done

    def run(self) -> None:
        try:
            self.done(self.fn())
        except Exception:
            pass


class HardwareSignals(QObject):
    ready = Signal(dict)


class PhoneSignals(QObject):
    pairing = Signal(dict)


def qr_pixmap(text: str, size: int = 280) -> QPixmap:
    """Metni QR koda çevirir (qrcode paketinin matrisinden çizer; Pillow gerekmez)."""
    import qrcode

    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(text)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)
    cell = max(1, size // n)
    pix = QPixmap(n * cell, n * cell)
    pix.fill(QColor("white"))
    p = QPainter(pix)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("black"))
    for y, row in enumerate(matrix):
        for x, on in enumerate(row):
            if on:
                p.drawRect(x * cell, y * cell, cell, cell)
    p.end()
    return pix


class MainWindow(QMainWindow):
    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self.setWindowTitle("Terminal Ajanı")
        self.setWindowIcon(make_icon())
        self.resize(1280, 820)
        self.bridge = Bridge()
        self.core_thread = CoreThread(config, self.bridge)
        self.terminal_views: dict[str, QPlainTextEdit] = {}
        self.dialogs: dict[str, ApprovalDialog] = {}
        self.busy = 0

        self._build_ui()
        self._build_tray()
        self.bridge.event.connect(self.on_event)
        self.bridge.approval.connect(self.on_approval)
        self.bridge.reply.connect(self.on_reply)
        self.bridge.started.connect(self.on_started)
        self.bridge.shutdown.connect(self.quit_app)
        self.core_thread.start()

        self.hw_signals = HardwareSignals()
        self.hw_signals.ready.connect(self.update_hardware)
        self.hw_timer = QTimer(self)
        self.hw_timer.timeout.connect(self.refresh_hardware)
        self.hw_timer.start(int(config.get("ui.hardware_refresh_ms", 2000)))

        self.phone_signals = PhoneSignals()
        self.phone_signals.pairing.connect(self.show_pairing)

    # ---- arayüz kurulumu ------------------------------------------------------
    def _build_ui(self) -> None:
        tabs = QTabWidget()
        tabs.addTab(self._chat_tab(), "Sohbet")
        self.term_tabs = QTabWidget()
        self.term_tabs.setTabsClosable(False)
        tabs.addTab(self.term_tabs, "Terminaller")
        tabs.addTab(self._hardware_tab(), "Donanım")
        tabs.addTab(self._permissions_tab(), "İzinler")
        tabs.addTab(self._phone_tab(), "Telefon")
        self.setCentralWidget(tabs)
        self.status = self.statusBar()
        self.status.showMessage("Başlatılıyor…")

    def _chat_tab(self) -> QWidget:
        w = QWidget()
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        self.chat = QTextBrowser()
        self.chat.setOpenExternalLinks(False)
        lv.addWidget(self.chat)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Ne yapayım? ör. 'chrome aç', 'projeyi derle ve aynı anda GPU sıcaklığını söyle'")
        self.input.returnPressed.connect(self.send)
        send = QPushButton("Gönder")
        send.setObjectName("primary")
        send.clicked.connect(self.send)
        stop = QPushButton("Durdur")
        stop.clicked.connect(lambda: self._run_command("/dur"))
        self.lock_btn = QPushButton("Acil kilit")
        self.lock_btn.setObjectName("danger")
        self.lock_btn.setCheckable(True)
        self.lock_btn.toggled.connect(lambda on: self._run_command("/kilit" if on else "/kilitac"))
        new = QPushButton("Yeni konuşma")
        new.clicked.connect(lambda: self._run_command("/yeni"))
        power = QPushButton("⏻  Tüm sistemi kapat")
        power.setObjectName("danger")
        power.setToolTip("Görevleri iptal eder, ajanın terminallerini ve telefon bağlantısını kapatır, uygulamadan çıkar")
        power.clicked.connect(self.confirm_shutdown)
        for b in (self.input, send, stop, new, self.lock_btn, power):
            row.addWidget(b)
        lv.addLayout(row)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.addWidget(QLabel("Ajan etkinliği"))
        self.activity = QListWidget()
        rv.addWidget(self.activity)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([800, 450])
        QVBoxLayout(w).addWidget(split)
        self._chat_append("sistem", "Hazırlanıyor… /yardim ile komutları görebilirsiniz.", "#8b949e")
        return w

    def _hardware_tab(self) -> QWidget:
        w = QWidget()
        grid = QGridLayout(w)
        self.hw_bars: dict[str, QProgressBar] = {}
        self.hw_labels: dict[str, QLabel] = {}
        rows = [("cpu", "CPU kullanımı"), ("ram", "RAM"), ("gpu", "GPU kullanımı"), ("vram", "VRAM"),
                ("gtemp", "GPU sıcaklığı"), ("power", "GPU gücü"), ("battery", "Pil")]
        for i, (key, label) in enumerate(rows):
            grid.addWidget(QLabel(label), i, 0)
            bar = QProgressBar()
            bar.setRange(0, 100)
            grid.addWidget(bar, i, 1)
            lab = QLabel("-")
            lab.setMinimumWidth(220)
            grid.addWidget(lab, i, 2)
            self.hw_bars[key], self.hw_labels[key] = bar, lab
        self.gpu_name = QLabel("")
        grid.addWidget(self.gpu_name, len(rows), 0, 1, 3)
        note = QLabel("<i>Bu pano sizin görüntülemeniz içindir; ajanların donanım bilgisi okuması ayrıca onay ister.</i>")
        note.setWordWrap(True)
        grid.addWidget(note, len(rows) + 1, 0, 1, 3)
        grid.setRowStretch(len(rows) + 2, 1)
        return w

    def _permissions_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox("Kategori izinleri (her seferinde sor = önerilen)")
        bl = QVBoxLayout(box)
        self.perm_table = QTableWidget(len(CATEGORIES), 2)
        self.perm_table.setHorizontalHeaderLabels(["İşlem", "Politika"])
        self.perm_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.perm_table.setColumnWidth(1, 200)
        self.perm_table.setMinimumHeight(300)
        self.perm_table.verticalHeader().setVisible(False)
        names = [("ask", "Her seferinde sor"), ("allow", "İzinli"), ("deny", "Kapalı")]
        for i, (cat, label) in enumerate(CATEGORIES.items()):
            self.perm_table.setItem(i, 0, _item(f"{label}  ({cat})"))
            combo = QComboBox()
            for val, text in names:
                combo.addItem(text, val)
            current = (self.config.get("permissions.categories") or {}).get(cat, "ask")
            combo.setCurrentIndex([n[0] for n in names].index(current) if current in ("ask", "allow", "deny") else 0)
            combo.currentIndexChanged.connect(lambda _i, c=cat, cb=combo: self.set_policy(c, cb.currentData()))
            self.perm_table.setCellWidget(i, 1, combo)
        bl.addWidget(self.perm_table)
        lay.addWidget(box)
        gbox = QGroupBox("Bu oturumda verilen izinler")
        gl = QHBoxLayout(gbox)
        self.grants = QListWidget()
        gl.addWidget(self.grants)
        revoke = QPushButton("Hepsini geri al")
        revoke.clicked.connect(lambda: self._run_command("/izinsifirla"))
        gl.addWidget(revoke)
        lay.addWidget(gbox)
        abox = QGroupBox("Denetim kaydı (son 200)")
        al = QVBoxLayout(abox)
        self.audit_view = QPlainTextEdit()
        self.audit_view.setReadOnly(True)
        al.addWidget(self.audit_view)
        refresh = QPushButton("Yenile")
        refresh.clicked.connect(self.refresh_audit)
        al.addWidget(refresh)
        lay.addWidget(abox)
        return w

    def _phone_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        left = QVBoxLayout()

        sbox = QGroupBox("Bağlantı")
        sl = QVBoxLayout(sbox)
        self.conn_label = QLabel("Durum okunuyor…")
        self.conn_label.setWordWrap(True)
        self.conn_label.setTextFormat(Qt.RichText)
        self.conn_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        sl.addWidget(self.conn_label)
        left.addWidget(sbox)

        dbox = QGroupBox("Eşleştirilmiş telefonlar")
        dl = QVBoxLayout(dbox)
        self.device_list = QListWidget()
        dl.addWidget(self.device_list)
        revoke = QPushButton("Seçili telefonun erişimini kaldır")
        revoke.setObjectName("danger")
        revoke.clicked.connect(self.revoke_selected_device)
        dl.addWidget(revoke)
        left.addWidget(dbox)

        info = QLabel(
            "<b>Güvenlik:</b> QR kod, yalnızca bu ekranda görünen 256 bitlik bir anahtar taşır. Telefonla "
            "bilgisayar arasındaki her mesaj bu anahtarla uçtan uca şifrelenir (AES-256-GCM); aynı Wi-Fi'daki "
            "başkaları, Cloudflare ve ntfy içeriği okuyamaz. QR tek kullanımlıktır ve kısa sürede geçersiz olur; "
            "kimseyle paylaşmayın. Telefonun istediği her işlem yine onayınıza tabidir.")
        info.setWordWrap(True)
        left.addWidget(info)

        right = QGroupBox("Telefonu eşleştir")
        rl = QVBoxLayout(right)
        self.qr_label = QLabel("Kod üretmek için aşağıdaki düğmeye basın.")
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setMinimumSize(300, 300)
        rl.addWidget(self.qr_label)
        self.pair_hint = QLabel("")
        self.pair_hint.setWordWrap(True)
        self.pair_hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        rl.addWidget(self.pair_hint)
        pair_btn = QPushButton("Yeni eşleştirme QR'ı")
        pair_btn.setObjectName("primary")
        pair_btn.clicked.connect(self.new_pairing)
        rl.addWidget(pair_btn)
        rl.addStretch(1)

        lay.addLayout(left, 3)
        lay.addWidget(right, 2)
        return w

    def _build_tray(self) -> None:
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(make_icon(), self)
        menu = QMenu()
        show = QAction("Göster", self)
        show.triggered.connect(self.show_window)
        lock = QAction("Acil kilit", self)
        lock.triggered.connect(lambda: self.lock_btn.setChecked(True))
        quit_ = QAction("Tüm sistemi kapat", self)
        quit_.triggered.connect(self.confirm_shutdown)
        for a in (show, lock, quit_):
            menu.addAction(a)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.show_window() if r == QSystemTrayIcon.Trigger else None)
        self.tray.setToolTip("Terminal Ajanı")
        self.tray.show()

    # ---- yardımcılar -------------------------------------------------------------
    def _chat_append(self, who: str, text: str, color: str) -> None:
        safe = html.escape(text).replace("\n", "<br>")
        self.chat.append(f"<p><b style='color:{color}'>{html.escape(who)}</b><br>{safe}</p>")
        self.chat.moveCursor(QTextCursor.End)

    def _activity(self, text: str) -> None:
        self.activity.addItem(f"{time.strftime('%H:%M:%S')}  {text}")
        if self.activity.count() > 800:
            self.activity.takeItem(0)
        self.activity.scrollToBottom()

    def _run_command(self, text: str) -> None:
        if not self.core_thread.ready.is_set():
            return
        core, channel = self.core_thread.runtime.core, self.core_thread.channel
        fut = self.core_thread.submit(core.handle(text, channel))
        fut.add_done_callback(lambda f: self.bridge.reply.emit(_safe_result(f)))

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # ---- olaylar -----------------------------------------------------------------
    def on_started(self, status: dict) -> None:
        parts = [f"{k}: {v}" for k, v in status.items()]
        self.status.showMessage(" | ".join(parts))
        self._chat_append("sistem", "Hazır. " + " | ".join(parts), "#8b949e")
        self.refresh_audit()
        self.refresh_phone_status()

    def send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._chat_append("Siz", text, "#58a6ff")
        self.busy += 1
        self.status.showMessage("Çalışıyor…")
        self._run_command(text)

    def on_reply(self, text: str) -> None:
        self.busy = max(0, self.busy - 1)
        if text:
            self._chat_append("Ajan", text, "#3fb950")
        if not self.busy:
            self.status.showMessage("Hazır")

    def on_event(self, ev: dict) -> None:
        t, d = ev["type"], ev.get("data", {})
        if t == "devices_changed":
            self._fill_devices(d.get("devices", []))
            self.refresh_audit()
            if self.qr_label.pixmap() is not None and not self.qr_label.pixmap().isNull():
                self.qr_label.setText("Eşleşme tamamlandı. Başka telefon için yeni QR oluşturun.")
                self.pair_hint.setText("")
            return
        if t == "remote_changed":
            self.update_phone_status(d)
            return
        if t == "terminal_created":
            view = QPlainTextEdit()
            view.setReadOnly(True)
            view.setMaximumBlockCount(5000)
            view.setFont(QFont("Cascadia Mono", 10))
            container = QWidget()
            cl = QVBoxLayout(container)
            cl.addWidget(view)
            row = QHBoxLayout()
            entry = QLineEdit()
            entry.setPlaceholderText("Bu terminale kendiniz komut yazın (sizin komutunuz onay istemez)")
            entry.returnPressed.connect(lambda tid=d["id"], e=entry: self.user_terminal_command(tid, e))
            close = QPushButton("Kapat")
            close.clicked.connect(lambda _=False, tid=d["id"]: self.close_terminal(tid))
            row.addWidget(entry)
            row.addWidget(close)
            cl.addLayout(row)
            self.terminal_views[d["id"]] = view
            self.term_tabs.addTab(container, f"{d['name']} ({d['shell']})")
            view.setProperty("tab", container)
        elif t == "terminal_output":
            view = self.terminal_views.get(d["terminal_id"])
            if view:
                view.appendPlainText(d["line"])
        elif t == "terminal_command":
            view = self.terminal_views.get(d["terminal_id"])
            if view:
                view.appendPlainText(f"❯ {d['command']}")
        elif t == "terminal_closed":
            view = self.terminal_views.pop(d["terminal_id"], None)
            if view:
                idx = self.term_tabs.indexOf(view.property("tab"))
                if idx >= 0:
                    self.term_tabs.removeTab(idx)
        elif t == "agent_start":
            self._activity(f"▶ {d['agent']}")
        elif t == "agent_text":
            self._activity(f"💬 {d['agent']}: {d['text'][:160]}")
        elif t == "tool_call":
            self._activity(f"⚙ {d['agent']}: {d['summary'][:160]}")
        elif t == "tool_result":
            self._activity(f"{'✗' if d['is_error'] else '✓'} {d['tool']} ({d['seconds']} sn)")
        elif t == "authorization":
            req = d["request"]
            if req.get("category") != "internal":
                self._activity(f"{'🔓' if d['allowed'] else '🔒'} {req['summary'][:120]} — {d['reason']}")
        elif t == "grants_changed":
            self.grants.clear()
            for g in d.get("grants", []):
                self.grants.addItem(f"{g['category']}: {g['scope']}")
        elif t == "user_message" and d.get("channel") in ("mobile", "cli"):
            self._chat_append({"mobile": "Telefon", "cli": "Terminal"}[d["channel"]], d["text"], "#a371f7")
        elif t == "assistant_message" and d.get("channel") in ("mobile", "cli"):
            self._chat_append(f"Ajan → {d['channel']}", d["text"], "#8b949e")

    def on_approval(self, req: dict) -> None:
        timeout = int(self.config.get("permissions.approval_timeout_seconds", 120)) - 2

        def decide(req_id: str, decision: str) -> None:
            self.core_thread.call(self.core_thread.approver.resolve, req_id, decision)
            self.dialogs.pop(req_id, None)

        dlg = ApprovalDialog(req, decide, max(5, timeout), self)
        self.dialogs[req["id"]] = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        QApplication.alert(self)
        if self.tray and not self.isVisible():
            self.tray.showMessage("Onay gerekiyor", req.get("summary", "")[:200])

    def user_terminal_command(self, terminal_id: str, entry: QLineEdit) -> None:
        cmd = entry.text().strip()
        if not cmd:
            return
        entry.clear()
        core = self.core_thread.runtime.core

        async def run():
            core.audit.write("user_terminal_command", terminal_id=terminal_id, command=cmd)
            session = core.terminals.get(terminal_id)
            try:
                await session.run(cmd, float(self.config.get("terminal.command_timeout_seconds", 120)))
            except Exception as exc:
                core.bus.publish("terminal_output", terminal_id=terminal_id, line=f"[hata] {exc}")

        self.core_thread.submit(run())

    def close_terminal(self, terminal_id: str) -> None:
        core = self.core_thread.runtime.core
        self.core_thread.call(lambda: core.terminals.close(terminal_id) if terminal_id in core.terminals.sessions else None)

    def set_policy(self, category: str, policy: str) -> None:
        core = self.core_thread.runtime.core

        def apply():
            core.permissions.set_policy(category, policy)
            core.config.save()
            core.audit.write("policy_changed", category=category, policy=policy, by="desktop")

        self.core_thread.call(apply)
        self._activity(f"İzin değişti: {category} → {policy}")

    def refresh_audit(self) -> None:
        if not self.core_thread.ready.is_set():
            return
        records = self.core_thread.runtime.core.audit.tail(200)
        lines = []
        for r in records:
            if r.get("kind") == "authorization":
                req = r.get("request", {})
                lines.append(f"{r['ts']}  {'İZİN' if r.get('allowed') else 'RET '}  [{req.get('channel')}] "
                             f"{req.get('summary', '')[:140]}  — {r.get('reason', '')}")
            elif r.get("kind") in ("user_message", "user_terminal_command", "policy_changed", "device_paired", "device_revoked"):
                lines.append(f"{r['ts']}  {r['kind']}: {r.get('text') or r.get('command') or r.get('category') or r.get('user_id')}")
        self.audit_view.setPlainText("\n".join(lines))
        self.audit_view.moveCursor(QTextCursor.End)

    # ---- telefon ---------------------------------------------------------------------
    def refresh_phone_status(self) -> None:
        mobile = self.core_thread.runtime.mobile if self.core_thread.runtime else None
        if mobile is None:
            self.conn_label.setText("Telefon sunucusu kapalı (config: mobile.enabled) veya başlatılamadı.")
            return
        self.update_phone_status(mobile.remote_status())
        self.refresh_devices()

    def update_phone_status(self, st: dict) -> None:
        lan = st.get("lan") or []
        lines = [("✓ Aynı Wi-Fi: " + ", ".join(html.escape(u) for u in lan)) if lan
                 else "– Aynı Wi-Fi: kapalı veya ağ bağlantısı yok"]
        if st.get("tunnel"):
            lines.append(f"✓ Ev dışından (mobil veri): açık <span style='color:#8b949e'>"
                         f"({html.escape(st['tunnel'])})</span>")
        else:
            lines.append(f"… Ev dışından (mobil veri): {html.escape(st.get('tunnel_status', ''))}")
        lines.append("<span style='color:#8b949e'>Windows ilk açılışta güvenlik duvarı izni sorarsa "
                     "<b>Özel ağlar</b> için izin verin (aynı Wi-Fi bağlantısı için gerekli).</span>")
        self.conn_label.setText("<br>".join(lines))

    def new_pairing(self) -> None:
        mobile = self.core_thread.runtime.mobile if self.core_thread.runtime else None
        if mobile is None:
            self.pair_hint.setText("Telefon sunucusu çalışmıyor.")
            return
        self.pair_hint.setText("QR hazırlanıyor…")
        QThreadPool.globalInstance().start(_Worker(mobile.pairing_info, self.phone_signals.pairing.emit))

    def show_pairing(self, info: dict) -> None:
        mins = int(info["minutes"])
        self.qr_label.setPixmap(qr_pixmap(info["qr"], 300))
        self.pair_hint.setText(
            f"Telefondaki Terminal Ajanı uygulamasında 'QR okut'a basıp bu QR'ı okutun. "
            f"{mins} dakika geçerli ve tek kullanımlık. Bu QR bir anahtar içerir: fotoğrafını paylaşmayın.")
        self.update_phone_status(info)

    def refresh_devices(self) -> None:
        mobile = self.core_thread.runtime.mobile if self.core_thread.runtime else None
        if mobile is None:
            return
        self._fill_devices(mobile.devices.list())

    def _fill_devices(self, devices: list) -> None:
        from PySide6.QtWidgets import QListWidgetItem

        self.device_list.clear()
        if not devices:
            self.device_list.addItem("Henüz eşleştirilmiş telefon yok")
            return
        for d in devices:
            seen = time.strftime("%d.%m %H:%M", time.localtime(d["last_seen"])) if d.get("last_seen") else "hiç"
            it = QListWidgetItem(f"{d['name']}   (eklendi {time.strftime('%d.%m.%Y', time.localtime(d['created']))}, "
                                 f"son görülme {seen})")
            it.setData(Qt.UserRole, d["id"])
            self.device_list.addItem(it)

    def revoke_selected_device(self) -> None:
        it = self.device_list.currentItem()
        dev_id = it.data(Qt.UserRole) if it else None
        if not dev_id:
            return
        mobile = self.core_thread.runtime.mobile
        self.core_thread.call(mobile.revoke_device, dev_id)

    def refresh_hardware(self) -> None:
        if not self.isVisible():
            return
        QThreadPool.globalInstance().start(_Worker(hardware.quick_snapshot, self.hw_signals.ready.emit))

    def update_hardware(self, s: dict) -> None:
        self.hw_bars["cpu"].setValue(int(s["cpu_pct"]))
        self.hw_labels["cpu"].setText(f"%{s['cpu_pct']:.0f}")
        self.hw_bars["ram"].setValue(int(s["ram_pct"]))
        self.hw_labels["ram"].setText(f"{s['ram_used_gb']} / {s['ram_total_gb']} GB")
        g = s.get("gpu")
        if g:
            self.gpu_name.setText(f"GPU: {g.get('name')}  sürücü {g.get('driver', '?')}")
            util = int(float(g.get("gpu_util_pct", 0) or 0))
            self.hw_bars["gpu"].setValue(util)
            self.hw_labels["gpu"].setText(f"%{util}")
            vt, vu = float(g.get("vram_total_gb") or 0), float(g.get("vram_used_gb") or 0)
            self.hw_bars["vram"].setValue(int(vu / vt * 100) if vt else 0)
            self.hw_labels["vram"].setText(f"{vu} / {vt} GB")
            temp = int(float(g.get("temp_c", 0) or 0))
            self.hw_bars["gtemp"].setValue(min(temp, 100))
            self.hw_labels["gtemp"].setText(f"{temp} °C")
            pw, pl = g.get("power_w"), g.get("power_limit_w")
            if pw is not None:
                pct = int(float(pw) / float(pl) * 100) if pl else 0
                self.hw_bars["power"].setValue(min(pct, 100))
                self.hw_labels["power"].setText(f"{pw} W" + (f" / {pl} W" if pl else ""))
        else:
            self.gpu_name.setText("NVIDIA GPU okunamadı (nvidia-ml-py kurulu mu?)")
        b = s.get("battery")
        if b:
            self.hw_bars["battery"].setValue(b["percent"])
            self.hw_labels["battery"].setText(f"%{b['percent']} {'(şarjda)' if b['plugged_in'] else ''}")

    # ---- kapanış -------------------------------------------------------------------
    def closeEvent(self, event) -> None:
        if getattr(self, "_quitting", False):
            event.accept()
            return
        if self.tray:
            event.ignore()
            self.hide()
            self.tray.showMessage("Terminal Ajanı", "Arka planda çalışmaya devam ediyor (telefon ve CLI bağlantısı açık).")
        else:
            self.quit_app()

    def confirm_shutdown(self) -> None:
        self.show_window()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Tüm sistemi kapat")
        box.setText("Tüm sistem kapatılsın mı?")
        box.setInformativeText("Süren görevler iptal edilir, ajanın açtığı terminaller kapanır, telefon bağlantısı "
                               "kesilir ve uygulama kapanır. Yeniden başlatmak için uygulamayı tekrar açmanız gerekir.")
        yes = box.addButton("Evet, kapat", QMessageBox.DestructiveRole)
        box.addButton("Vazgeç", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            return
        rt = self.core_thread.runtime
        if rt is not None and self.core_thread.loop.is_running():
            async def announce():
                rt.core.audit.write("system_shutdown", by="desktop")
                if rt.mobile:  # bağlı telefonlarda "Sistem kapatıldı" ekranı çıksın
                    await rt.mobile.broadcast({"type": "shutdown", "by": "Bilgisayar"})

            try:
                self.core_thread.submit(announce()).result(timeout=3)
            except Exception:
                pass
        self.quit_app()

    def quit_app(self) -> None:
        if getattr(self, "_quitting", False):
            return
        self._quitting = True
        self.core_thread.stop()
        if self.tray:
            self.tray.hide()
        QApplication.quit()


def _item(text: str):
    from PySide6.QtWidgets import QTableWidgetItem

    it = QTableWidgetItem(text)
    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    return it


def _safe_result(fut) -> str:
    try:
        return fut.result()
    except Exception as exc:
        return f"Hata: {exc}"


def run_gui(config: Config) -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("Terminal Ajanı")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(STYLE)
    win = MainWindow(config)
    win.show()
    sys.exit(app.exec())

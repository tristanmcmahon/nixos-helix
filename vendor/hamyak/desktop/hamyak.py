#!/usr/bin/env python3
"""Native hamYak feasibility prototype. No web-to-native bridge."""
import argparse
import concurrent.futures
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time

os.umask(0o077)
ROOT = Path(__file__).resolve().parents[1]
STATE = Path.home() / ".local/state/hamyak-lab"
DESKTOP = STATE / "desktop"
CHAT = "https://chat.google.com/"
HOSTS = {"chat.google.com", "accounts.google.com", "workspace.google.com", "myaccount.google.com"}
from PySide6.QtCore import Qt, QTimer, QUrl, QSize, QFileSystemWatcher, QByteArray, QBuffer, QIODevice, QRectF
from theme import DEFAULT, read_palette, palette_path, stylesheet, HEADER_HEIGHT, HEADER_INSET, HEADER_GAP
import favorites
from layout_template import render_layout, layout_report_script
from signal_avatar import fetch_avatar
from signal_daemon import SignalDaemon
from send_intent import SendIntent
from signal_history import history_off, open_history, status_suffix
import shiboken6
from PySide6.QtGui import QDesktopServices, QFont, QColor, QImageReader, QPixmap, QPainter, QPainterPath
from PySide6.QtWidgets import (QApplication, QWidget, QMainWindow, QHBoxLayout, QVBoxLayout,
    QLabel, QPushButton, QLineEdit, QListWidget, QListWidgetItem, QStackedWidget,
    QTextBrowser, QTextEdit, QInputDialog, QMessageBox, QFrame, QMenu, QSizePolicy, QSplitter)
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineLoadingInfo
from PySide6.QtWebEngineWidgets import QWebEngineView

COLORS = DEFAULT.copy()

class Appearance:
    def __init__(self, app, window):
        self.app=app
        self.window=window
        self.path=palette_path()
        self.watcher=QFileSystemWatcher(app)
        self.watcher.directoryChanged.connect(self.refresh)
        self.watcher.fileChanged.connect(self.refresh)
        self.timer=QTimer(app)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.refresh()
    def refresh(self, *_):
        for path in (self.path.parent.parent, self.path):
            name=str(path)
            if path.exists() and name not in self.watcher.files()+self.watcher.directories():
                self.watcher.addPath(name)
        try:
            colors=read_palette(self.path)
        except (OSError,ValueError,TypeError):
            return
        if colors==COLORS:return
        COLORS.update(colors)
        self.app.setStyleSheet(stylesheet(COLORS))
        if hasattr(self.window,"view"):
            self.window.view.page().setBackgroundColor(QColor(COLORS["background"]))
        if hasattr(self.window,"signal"):
            self.window.signal.render()
            self.window.web.page().setBackgroundColor(QColor(COLORS["background"]))
            self.window.square_chat()

def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise RuntimeError("Expected private owned directory: " + str(path))
    return path

def safe_origin(url):
    # Do not print path, query, fragment, userinfo or page content.
    host = url.host()
    scheme = url.scheme()
    return scheme + "://" + host if host else scheme + ":"

class Page(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, main):
        if not main:
            return True
        if url.scheme() == "https" and url.host() in HOSTS:
            print("hamYak navigation allowed:", safe_origin(url), flush=True)
            return True
        print("hamYak navigation blocked:", safe_origin(url), flush=True)
        if kind == QWebEnginePage.NavigationType.NavigationTypeLinkClicked and url.scheme() == "https":
            QDesktopServices.openUrl(url)
        return False
    def createWindow(self, kind):
        # Leave unhandled so Qt emits newWindowRequested with URL and gesture metadata.
        return None

def google_view(parent):
    path = private_dir(DESKTOP / "google")
    profile = QWebEngineProfile("hamyak-google", parent)
    profile.setPersistentStoragePath(str(private_dir(path / "storage")))
    profile.setCachePath(str(private_dir(path / "cache")))
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies)
    view = QWebEngineView(parent)
    page = Page(profile, view)
    page.setBackgroundColor(QColor(COLORS["background"]))
    view.setPage(page)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
    def popup(request):
        url = QUrl(request.requestedUrl())
        if (request.isUserInitiated() and url.scheme() == "https"
                and url.host() in HOSTS and not url.userInfo()
                and url.port(-1) in (-1, 443)):
            print("hamYak popup redirected into canvas:", safe_origin(url), flush=True)
            # The request object is only valid during this callback. Copy the URL.
            QTimer.singleShot(0, lambda: view.load(url))
        else:
            print("hamYak popup blocked:", safe_origin(url),
                  "userInitiated=" + str(request.isUserInitiated()), flush=True)
    page.newWindowRequested.connect(popup)
    def report(info):
        print("hamYak load:", info.status().name, safe_origin(info.url()),
              "domain=" + info.errorDomain().name, "code=" + str(info.errorCode()), flush=True)
    page.loadingChanged.connect(report)
    page.renderProcessTerminated.connect(lambda status, code: print("hamYak renderer:", status.name, "code=" + str(code), flush=True))
    QTimer.singleShot(0, lambda: view.load(QUrl(CHAT)))
    return view, profile

def text_label(value, name="muted"):
    label = QLabel(value)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(name)
    return label

class Probe(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("hamYak — Google Chat qualification")
        self.resize(980, 680)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.addWidget(text_label("Google Chat · authentication qualification", "heading"))
        layout.addWidget(text_label("Sign in normally. No cookie import or browser identity override."))
        self.view, self.profile = google_view(self)
        self.status = text_label("Loading Google Chat…")
        self.view.page().loadingChanged.connect(self.loading)
        self.status.setWordWrap(True)
        actions = QHBoxLayout()
        sign_in = QPushButton("Open Google account sign-in")
        sign_in.clicked.connect(lambda: self.view.load(QUrl(
            "https://accounts.google.com/AccountChooser?continue=https%3A%2F%2Fchat.google.com%2Fu%2F0%2Fapp%2Fhome")))
        actions.addWidget(sign_in)
        retry = QPushButton("Open Chat")
        retry.clicked.connect(lambda: self.view.load(QUrl("https://chat.google.com/u/0/app/home")))
        actions.addWidget(retry)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.status)
        self.setCentralWidget(root)

    def loading(self, info):
        if info.status() == QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus:
            self.status.setText("Load failed: " + safe_origin(info.url()) + " · " + info.errorDomain().name + " · code " + str(info.errorCode()))
        elif info.status() == QWebEngineLoadingInfo.LoadStatus.LoadSucceededStatus:
            self.status.setText("Page loaded — verify actual chats")
        elif info.status() == QWebEngineLoadingInfo.LoadStatus.LoadStoppedStatus:
            self.status.setText("Navigation stopped — inspect terminal for blocked origin")
        else:
            self.status.setText("Loading " + safe_origin(info.url()))

# Read only navigation metadata in the Google origin, in an isolated JS world.
# No Python object is registered with the page. Never run this on sign-in.
NAV = """
(() => {
 const rows=new Map();
 for(const s of document.querySelectorAll('[data-section-type="1"],[data-section-type="2"]')){
   for(const e of s.querySelectorAll('[role="treeitem"],[role="link"],[role="option"],a[href]')){
     if(!e.getClientRects().length||e.hasAttribute('aria-controls')||e.hasAttribute('aria-haspopup'))continue;
     const ids=(e.getAttribute('aria-labelledby')||'').split(/\\s+/).filter(Boolean);
     const label=(e.getAttribute('aria-label')||ids.map(id=>document.getElementById(id)?.textContent||'').join(' ')||e.title||'').trim().replace(/\\s+/g,' ');
     if(!label||label.length>160)continue;
     const key=s.getAttribute('data-section-type')+':'+(e.getAttribute('role')||e.tagName)+':'+label;
     if(!rows.has(key))rows.set(key,[]);
     rows.get(key).push(e);
   }
 }
 return [...rows].filter(([k,v])=>v.length===1).slice(0,200).map(([key,v])=>({key,label:key.split(':').slice(2).join(':')}));
})()
"""
def click_script(key):
    return """
(() => {
 const wanted=%s, matches=[];
 for(const s of document.querySelectorAll('[data-section-type="1"],[data-section-type="2"]')){
   for(const e of s.querySelectorAll('[role="treeitem"],[role="link"],[role="option"],a[href]')){
     if(!e.getClientRects().length||e.hasAttribute('aria-controls')||e.hasAttribute('aria-haspopup'))continue;
     const ids=(e.getAttribute('aria-labelledby')||'').split(/\\s+/).filter(Boolean);
     const label=(e.getAttribute('aria-label')||ids.map(id=>document.getElementById(id)?.textContent||'').join(' ')||e.title||'').trim().replace(/\\s+/g,' ');
     const key=s.getAttribute('data-section-type')+':'+(e.getAttribute('role')||e.tagName)+':'+label;
     if(key===wanted)matches.push(e);
   }
 }
 if(matches.length!==1)return false;
 matches[0].click();return true;
})()
""" % json.dumps(key)

def adapter():
    # Reuse the repo's qualified request implementation and existing linked profile.
    # The executable pointer is local, not a web-origin input.
    spec=importlib.util.spec_from_file_location("hamyak_signal_adapter", ROOT / "scripts/native-host.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.STATE=STATE
    module.binary=lambda: os.environ.get("HAMYAK_SIGNAL_CLI") or (STATE/"firefox-host/signal-cli.path").read_text().strip()
    return module

class Composer(QTextEdit):
    def __init__(self, send):
        super().__init__()
        self.send_intent=send

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and event.modifiers() in (Qt.KeyboardModifier.NoModifier,Qt.KeyboardModifier.KeypadModifier):
            if not event.isAutoRepeat():
                self.send_intent()
            event.accept()
            return
        super().keyPressEvent(event)

class SignalPane(QWidget):
    def __init__(self, notify):
        super().__init__()
        self.notify=notify
        self.peer=""
        self.name="Signal"
        self.connected=False
        self.closing=False
        self.pending=None
        self.intent=SendIntent()
        self.avatar_job=None
        self.avatar_peer=None
        self.avatar_image=None
        self.rows={}
        self.history=None
        self.history_fault=False
        self.history_reason=""
        self.account=None
        self.visible_limit=200
        self.executor=concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.engine=adapter()
        # One signal-cli process per connected session, not one per command
        # (hamLife#16). Only the serial executor uses it.
        self.backend=SignalDaemon(self.engine)
        self.settings=DESKTOP/"contact.json"
        try:
            saved=json.loads(self.settings.read_text())
            if re.fullmatch(r"\+[1-9][0-9]{6,14}",saved.get("peer","")):
                self.peer=saved["peer"]
                self.name=saved.get("name") or "Signal"
        except (OSError, ValueError, TypeError):
            pass
        outer=QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        outer.setSpacing(0)
        headerFrame=QFrame();headerFrame.setObjectName("conversationHeader")
        header=QHBoxLayout(headerFrame);header.setContentsMargins(HEADER_INSET,4,HEADER_INSET,4);header.setSpacing(HEADER_GAP)
        self.avatar=text_label("","profileAvatar")
        self.avatar.setFixedSize(28,28)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.avatar)
        self.heading=text_label(self.name,"heading")
        self.status=text_label("Paused · new messages only")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        header.addWidget(self.heading)
        header.addWidget(self.status,1)
        self.connect=QPushButton("Connect");self.connect.setObjectName("quiet");self.connect.clicked.connect(self.toggle)
        self.configure=QPushButton("Settings");self.configure.setObjectName("quiet");self.configure.clicked.connect(self.choose)
        header.addWidget(self.connect);header.addWidget(self.configure)
        outer.addWidget(headerFrame)
        reading=QWidget();reading.setMaximumWidth(1120)
        column=QVBoxLayout(reading);column.setContentsMargins(16,8,16,12);column.setSpacing(8)
        reading.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        readingRow=QHBoxLayout();readingRow.setContentsMargins(0,0,0,0);readingRow.setSpacing(0)
        readingRow.addStretch(1);readingRow.addWidget(reading,12);readingRow.addStretch(1)
        outer.addLayout(readingRow,1)
        self.transcript=QTextBrowser()
        self.transcript.setOpenLinks(False);self.transcript.setOpenExternalLinks(False)
        self.older=QPushButton("Older messages")
        self.older.setObjectName("quiet")
        self.older.clicked.connect(self.show_older)
        self.older.hide()
        column.addWidget(self.older)
        column.addWidget(self.transcript,1)
        row=QHBoxLayout()
        self.composer=Composer(self.send_message);self.composer.setPlaceholderText("Message… · Shift+Enter for a new line");self.composer.setFixedHeight(56);self.composer.setObjectName("messageComposer");self.composer.setAcceptRichText(False)
        self.send=QPushButton("Send");self.send.setObjectName("primary");self.send.clicked.connect(self.send_message)
        self.send.setFixedHeight(56)
        row.setSpacing(8);row.addWidget(self.composer,1);row.addWidget(self.send);column.addLayout(row)
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(200)
        self.next_poll=0
        self.open_history()
        self.controls()
        self.render()
        self.paint_avatar()
        QTimer.singleShot(0,self.auto_connect)

    def set_status(self,text):
        suffix=status_suffix(self.history is not None,self.history_reason,self.history_fault)
        self.status.setText(text+suffix)
        self.status.setToolTip(text+suffix)

    def open_history(self):
        # Reasons are short and secret-free; never print key material.
        self.history,self.history_reason=open_history(DESKTOP/"signal-history")
        try:
            if self.history and self.peer:
                self.account=self.history.binding(self.peer)
                if self.account:
                    self.restore_history()
        except Exception as ex:
            self.history.close()
            self.history=None
            self.account=None
            self.rows.clear()
            self.history_reason=history_off(ex)
        self.set_status("Paused")

    def restore_history(self):
        rows=self.history.load(self.account,self.peer) if self.history and self.account else []
        self.rows={(row["outgoing"],row["timestamp"]):row for row in rows}
        self.visible_limit=200

    def verify_history_account(self,reply):
        account=reply.get("account")
        if not isinstance(account,str) or not account:
            self.history_fault=True
            return False
        try:
            changed=self.account!=account
            self.account=account
            if self.history:
                self.history.bind(self.peer,account)
                self.restore_history()
            elif changed or getattr(self,"history_peer",None)!=self.peer:
                self.rows.clear()
            self.history_peer=self.peer
            self.render()
            return True
        except Exception:
            self.history_fault=True
            self.rows.clear()
            self.render()
            return False

    def persist(self,rows):
        if not rows:return True
        if self.history:
            try:self.history.append(self.account,self.peer,rows)
            except Exception:
                self.history_fault=True
                self.connected=False
                self.intent.cancel()
                self.set_status("History write failed; current messages retained in memory")
                return False
        return True

    def show_older(self):
        bar=self.transcript.verticalScrollBar()
        before=bar.maximum()
        old=bar.value()
        self.visible_limit+=200
        self.render()
        bar.setValue(old+bar.maximum()-before)

    def auto_connect(self):
        if not self.peer or self.closing or self.pending or self.connected or self.history_fault:
            return
        self.set_status("Verifying contact…")
        self.submit("startup-check")

    def request_avatar(self):
        if self.closing or not self.peer or self.avatar_job is not None or self.avatar_peer==self.peer:return
        self.avatar_peer=self.peer
        self.avatar_job=(self.peer,self.executor.submit(fetch_avatar,self.engine,self.peer,self.backend))

    def paint_avatar(self):
        if self.avatar_image is None:
            initials="".join(part[0].upper() for part in self.name.split()[:2] if part)
            self.avatar.setText(initials or "S")
            return
        image=self.avatar_image
        pixmap=QPixmap(28,28)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter=QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        clip=QPainterPath();clip.addEllipse(QRectF(0,0,28,28));painter.setClipPath(clip)
        side=min(image.width(),image.height())
        painter.drawImage(QRectF(0,0,28,28),image,QRectF((image.width()-side)/2,(image.height()-side)/2,side,side))
        painter.end()
        self.avatar.setPixmap(pixmap)

    def collect_avatar(self):
        if not self.avatar_job:return
        peer,job=self.avatar_job
        if not job.done():return
        self.avatar_job=None
        try:data=job.result()
        except Exception:data=None
        if peer!=self.peer:
            self.request_avatar()
            return
        self.release_backend()
        if not data:return
        buffer=QBuffer();buffer.setData(QByteArray(data))
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):return
        reader=QImageReader(buffer)
        reader.setDecideFormatFromContent(True)
        size=reader.size()
        if not size.isValid() or max(size.width(),size.height())>4096:return
        reader.setAutoTransform(True)
        reader.setScaledSize(size.scaled(QSize(112,112),Qt.AspectRatioMode.KeepAspectRatio))
        image=reader.read()
        if not image.isNull():
            self.avatar_image=image
            self.paint_avatar()

    def controls(self):
        self.connect.setText("Pause" if self.connected else "Connect")
        self.connect.setEnabled(not self.closing and not self.history_fault and bool(self.peer) and not (self.pending and self.pending[0]!="receive"))
        self.configure.setEnabled(not self.closing and not self.history_fault and not self.connected and self.pending is None)
        sending=bool(self.pending and self.pending[0]=="send")
        queued=self.intent.value is not None
        self.send.setEnabled(not self.closing and self.connected and not sending and not queued and (self.pending is None or self.pending[0]=="receive"))
        # Keep drafts editable while paused or reconnecting; lock the exact
        # explicitly requested text during a queued/in-flight send.
        self.composer.setEnabled(not self.closing and not sending and not queued)
        self.heading.setText(self.name)

    def submit(self, op, **extra):
        if self.pending:return
        request={"op":"check-contact" if op=="startup-check" else op,"peer":self.peer,**extra}
        self.pending=(op,self.executor.submit(self.engine.handle,request,account_context=True,expected_account=self.account if op in ("send","receive") else None,backend=self.backend),extra)
        self.controls()

    def release_backend(self):
        # While not connected, stop signal-cli and release the profile lock.
        # Queued behind any in-flight operation; a no-op if already stopped.
        if not self.connected and not self.closing and not self.avatar_job:
            self.executor.submit(self.backend.stop)

    def choose(self):
        if self.composer.toPlainText().strip():
            answer=QMessageBox.question(self,"Change Signal contact","Discard the current unsent draft if a new contact is verified?")
            if answer!=QMessageBox.StandardButton.Yes:return
        value,ok=QInputDialog.getText(self,"Signal contact","International number:",text=self.peer)
        if not ok:return
        value=value.strip()
        if not re.fullmatch(r"\+[1-9][0-9]{6,14}",value):
            self.set_status("Invalid international number");return
        self.previous=(self.peer,self.name)
        self.peer=value
        self.submit("check-contact")

    def toggle(self):
        if self.connected:
            self.connected=False
            self.intent.cancel()
            self.set_status("Paused")
            self.release_backend()
        elif self.peer and self.pending is None:
            self.auto_connect()
        self.controls()

    def send_message(self):
        text=self.composer.toPlainText()
        if not self.connected or self.closing or (self.pending and self.pending[0]!="receive"):return
        if len(text.encode("utf-8"))>8000:self.set_status("Message too long");return
        if not self.intent.request(self.peer,text):return
        if self.pending or self.avatar_job:
            self.set_status("Sending after current operation…")
            self.controls()
        else:self.dispatch_send()

    def dispatch_send(self):
        if self.pending or self.avatar_job:return
        text=self.intent.take(self.peer,self.connected,self.closing)
        if text is None:self.controls();return
        self.submit("send",text=text)
        self.set_status("Sending…")

    def add(self,row):
        self.rows[(bool(row.get("outgoing")),row["timestamp"])]=row
        if not self.history:
            while len(self.rows)>200:self.rows.pop(min(self.rows,key=lambda k:k[1]))

    def render(self):
        import html
        from datetime import datetime
        parts=[]
        self.older.setVisible(len(self.rows)>self.visible_limit)
        for row in sorted(self.rows.values(),key=lambda x:x["timestamp"])[-self.visible_limit:]:
            mine=row.get("outgoing",False)
            body=html.escape(row["text"]).replace("\n","<br>")
            stamp=datetime.fromtimestamp(row["timestamp"]/1000).strftime("%d %b %Y · %H:%M")
            sender=html.escape("You" if mine else self.name)
            parts.append('<p align="%s" style="margin:12px 0 4px"><span style="font-size:13px;color:%s">%s &nbsp; %s</span><br><span style="font-size:17px;color:%s">%s</span></p>'%("right" if mine else "left",COLORS["accentBright"] if mine else COLORS["textSecondary"],sender,stamp,COLORS["text"],body))
        bar=self.transcript.verticalScrollBar()
        old=bar.value();at_end=bar.maximum()-old<24
        if parts:
            self.transcript.setHtml("".join(parts))
        else:
            detail = ("History is off (" + self.history_reason + "). New messages will appear here."
                      if self.history is None else "New messages will appear here.")
            self.transcript.setHtml(
                '<p align="center" style="margin-top:32px;font-size:16px;color:'
                + COLORS["text"] + '">No local messages yet</p>'
                + '<p align="center" style="font-size:14px;color:'
                + COLORS["textSecondary"] + '">' + html.escape(detail) + '</p>')
        bar.setValue(bar.maximum() if at_end else old)

    def tick(self):
        self.collect_avatar()
        if self.pending:
            op,future,extra=self.pending
            if not future.done():return
            self.pending=None
            try:reply=future.result()
            except Exception:reply={"ok":False,"uncertain":True,"error":"Local operation failed"}
            if op=="startup-check":
                if reply.get("ok") and not self.closing and self.verify_history_account(reply):
                    self.name=reply["name"]
                    self.paint_avatar()
                    self.connected=True
                    self.set_status("Connecting…")
                elif not self.closing:
                    self.set_status(reply.get("error","Contact verification failed"))
            elif op=="check-contact":
                if reply.get("ok") and self.verify_history_account(reply):
                    self.name=reply["name"]
                    self.avatar_image=None;self.avatar_peer=None;self.paint_avatar();self.request_avatar()
                    self.render();self.composer.clear()
                    self.settings.write_text(json.dumps({"peer":self.peer,"name":self.name}))
                    self.settings.chmod(0o600)
                    self.notify()
                    if not self.closing:
                        self.connected=True
                        self.set_status("Connecting…")
                else:
                    self.peer,self.name=self.previous
                    self.set_status(reply.get("error","Contact check failed"))
            elif not reply.get("ok"):
                self.connected=False
                self.intent.cancel()
                self.set_status(reply.get("error","Operation failed") + (" · check official Signal before retrying" if op=="send" and reply.get("uncertain") else ""))
            elif op=="send":
                row={"timestamp":reply["timestamp"],"text":extra["text"],"outgoing":True}
                saved=self.persist([row])
                self.add(row);self.render()
                self.composer.clear()
                if saved:self.set_status("Sent · delivery unverified")
            elif op=="receive":
                self.persist(reply["messages"])
                for row in reply["messages"]:self.add(row)
                if reply["messages"]:self.render()
                if self.connected:
                    self.set_status("Connected")
                    if self.intent.value is None:self.request_avatar()
            self.next_poll=time.monotonic()+1.2
            self.release_backend()
            self.controls()
        elif self.intent.value is not None:
            self.dispatch_send()
        elif self.connected and not self.closing and not self.avatar_job and time.monotonic()>=self.next_poll:
            self.submit("receive")

class ChatViewport(QWidget):
    """The webview occupies the actual canvas; no clipped child geometry."""
    def __init__(self, view):
        super().__init__()
        self.view=view
        self.compact=False
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(0)
        layout.addWidget(view)
    def set_compact(self, enabled):
        self.compact=enabled

class Workspace(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("hamYak")
        # Desktop Prime combined messaging frame: 1921 × 628.
        # Leave a small allowance for window-manager decorations; placement
        # and exact frame geometry will belong to Desktop Prime, not hamYak.
        self.resize(1900,590)
        splitter=QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("messagingSplit")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(3)

        # The original Desktop Prime messaging plane: two live conversations,
        # not a launcher rail with mutually exclusive protocol pages.
        self.signal=SignalPane(lambda: None)
        self.signal.setMinimumWidth(300)
        splitter.addWidget(self.signal)

        google=QWidget()
        google.setMinimumWidth(460)
        right=QVBoxLayout(google)
        right.setContentsMargins(0,0,0,0);right.setSpacing(0)
        bar=QFrame();bar.setObjectName("conversationHeader")
        header=QHBoxLayout(bar);header.setContentsMargins(HEADER_INSET,4,HEADER_INSET,4);header.setSpacing(HEADER_GAP)
        header.addWidget(text_label("Google Chat","heading"))
        header.addStretch(1)
        self.pins_path=DESKTOP/"favorites.json"
        self.pins=favorites.load(self.pins_path)
        self.selected="google"
        self.full_chat=False
        self.hint=text_label("")
        self.hint.setWordWrap(False)
        self.hint.setMaximumWidth(260)
        header.addWidget(self.hint)
        self.find=QPushButton("Find chat")
        self.find.setObjectName("quiet")
        self.find.clicked.connect(self.find_chat)
        header.addWidget(self.find)
        self.manage=QPushButton("⋯")
        self.manage.setObjectName("quiet")
        self.manage.setToolTip("Conversation shortcuts and options")
        self.menu=QMenu(self.manage)
        self.manage.setMenu(self.menu)
        header.addWidget(self.manage)
        # Match the actual native Signal header, including inherited font metrics.
        signal_header=self.signal.findChild(QFrame,"conversationHeader")
        height=max(HEADER_HEIGHT,bar.sizeHint().height(),signal_header.sizeHint().height())
        bar.setFixedHeight(height)
        signal_header.setFixedHeight(height)
        right.addWidget(bar)

        self.web,self.profile=google_view(self)
        self.canvas=ChatViewport(self.web)
        right.addWidget(self.canvas,1)
        splitter.addWidget(google)
        # QSplitter multiplies stretch factors by initial widget sizes.
        # Equal stretch factors preserve the explicit initial proportions.
        splitter.setStretchFactor(0,1)
        splitter.setStretchFactor(1,1)
        self.rows=[]
        self.web.urlChanged.connect(self.update_canvas)
        self.web.loadFinished.connect(self.update_canvas)
        self.web.loadFinished.connect(lambda ok: QTimer.singleShot(1500,self.scan) if ok else None)
        self.timer=QTimer(self);self.timer.timeout.connect(self.scan);self.timer.start(2500)
        self.setCentralWidget(splitter)
        QTimer.singleShot(0,lambda: self.initial_split(splitter))
        self.rebuild()
        self.update_canvas()

    def initial_split(self,splitter):
        width=max(1,splitter.width()-splitter.handleWidth())
        left=round(width*.45)
        splitter.setSizes([left,width-left])

    def rebuild(self):
        self.menu.clear()
        for pin in self.pins:
            self.menu.addAction(pin["label"],lambda checked=False,url=pin["url"]:self.open_favorite(url))
        if self.pins:self.menu.addSeparator()
        self.menu.addAction("Add Google chat from copied link",self.add_favorite)
        self.menu.addAction("Remove selected shortcut",self.remove_favorite)
        self.menu.addSeparator()
        self.menu.addAction("Google navigation diagnostics",self.inspect_navigation)

    def open_favorite(self,url):
        link=favorites.chat_link(url)
        if not link:return
        self.selected=link
        self.full_chat=False
        self.update_canvas()
        self.web.load(QUrl(link))
        self.hint.setText("")

    def find_chat(self):
        if self.full_chat:
            self.full_chat=False;self.update_canvas();return
        self.selected="google"
        self.full_chat=True
        self.rebuild()
        self.update_canvas()
        if self.web.url().host()!="chat.google.com":
            self.web.load(QUrl("https://chat.google.com/u/0/app/home"))
        self.web.setFocus()
        self.web.page().runJavaScript("""
        (() => {
          if(location.origin!=="https://chat.google.com")return false;
          const fields=[...document.querySelectorAll('input[placeholder="Search chat" i],input[aria-label="Search chat" i],[role="combobox"][aria-label="Search chat" i]')].filter(e=>e.getClientRects().length);
          if(fields.length===1){fields[0].focus();fields[0].click();return true;}
          const buttons=[...document.querySelectorAll('button,[role="button"]')].filter(e=>{
            const r=e.getBoundingClientRect();
            return r.width>0&&r.height>0&&r.top>=0&&r.bottom<135&&
              /^(search|search chat|search in chat|search messages)(?:\\s*\\([^)]*\\))?$/i.test((e.getAttribute("aria-label")||e.title||e.getAttribute("data-tooltip")||"").trim());
          });
          if(buttons.length===1){buttons[0].focus();buttons[0].click();return true;}
          return false;
        })()
        """,1)
        self.hint.setText("")

    def add_favorite(self):
        label,ok=QInputDialog.getText(self,"Favorite conversation","Display name:")
        if not ok or not label.strip():return
        url,ok=QInputDialog.getText(self,"Favorite conversation","Paste a Google Chat link (from Copy link):")
        if not ok:return
        link=favorites.chat_link(url)
        if not link:
            self.hint.setText("Not a recognized Google Chat link");return
        pins=[p for p in self.pins if p["url"]!=link]+[{"label":label.strip()[:100],"url":link}]
        try:favorites.save(self.pins_path,pins)
        except OSError:
            self.hint.setText("Could not save shortcut");return
        self.pins=pins
        self.selected=link;self.rebuild()
        self.full_chat=False;self.update_canvas()
        self.web.load(QUrl(link))
        self.hint.setText("")

    def remove_favorite(self):
        if not any(p["url"]==self.selected for p in self.pins):return
        pins=[p for p in self.pins if p["url"]!=self.selected]
        try:favorites.save(self.pins_path,pins)
        except OSError:
            self.hint.setText("Could not save shortcuts");return
        self.pins=pins
        self.selected="google";self.rebuild()
        self.hint.setText("")

    def update_canvas(self, *_):
        url=self.web.url()
        is_chat=url.scheme()=="https" and url.host()=="chat.google.com"
        compact=is_chat and not self.full_chat
        self.canvas.set_compact(compact)
        self.find.setText("Done" if self.full_chat else "Find chat")
        self.square_chat()

    def square_chat(self):
        if self.web.url().host()!="chat.google.com":return
        script=render_layout((ROOT/"desktop/chat-layout.js").read_text(), self.canvas.compact, COLORS)
        self.web.page().runJavaScript(layout_report_script(script),1,self.layout_report)

    def layout_report(self,result):
        if isinstance(result,str):
            try:result=json.loads(result)
            except (ValueError,TypeError):result={"ok":False,"reason":"invalid-json"}
        if not isinstance(result,dict):
            result={"ok":False,"reason":"callback-returned-no-object","type":type(result).__name__}
        if result==getattr(self,"last_layout_report",None):return
        self.last_layout_report=result
        summary={k:v for k,v in result.items() if k!="geometry"}
        print("hamYak layout:",json.dumps(summary),flush=True)
        geometry=result.get("geometry")
        if geometry and geometry!=getattr(self,"last_geometry",None):
            self.last_geometry=geometry
            print("hamYak gutter geometry:",json.dumps(geometry,separators=(",",":")),flush=True)

    def scan(self):
        if self.web.url().host()!="chat.google.com":return
        self.square_chat()
        self.web.page().runJavaScript(NAV,1,self.on_scan)

    def inspect_navigation(self):
        self.full_chat=True
        self.update_canvas()
        self.selected="google";self.rebuild()
        if self.web.url().host()!="chat.google.com":
            self.hint.setText("Open authenticated Chat first");return
        self.web.page().runJavaScript("""
        (() => {
          const sections=[...document.querySelectorAll('[data-section-type]')];
          const counts=(root)=>Object.fromEntries(['treeitem','link','option','listitem','button','row','navigation','tree','list'].map(role=>[role,root.querySelectorAll('[role="'+role+'"]').length]));
          return {sections:sections.map(s=>({type:/^\\d+$/.test(s.getAttribute('data-section-type'))?s.getAttribute('data-section-type'):'other',roles:counts(s),anchors:s.querySelectorAll('a[href]').length,labelled:s.querySelectorAll('[aria-label],[aria-labelledby]').length})),documentRoles:counts(document),frames:document.querySelectorAll('iframe').length};
        })()
        """,1,self.show_navigation_report)
        self.scan()

    def show_navigation_report(self,report):
        if not isinstance(report,dict):return
        print("hamYak navigation structure:",json.dumps(report),flush=True)
        self.hint.setText("Navigation diagnostic printed to terminal")

    def on_scan(self,result):
        if not isinstance(result,list):return
        rows=[r for r in result if isinstance(r,dict) and isinstance(r.get("key"),str) and isinstance(r.get("label"),str)][:200]
        if rows!=self.rows:self.rows=rows
        # Discovery remains diagnostic; never repopulate the curated rail.

    def closeEvent(self,event):
        self.signal.closing=True
        self.signal.connected=False
        self.signal.intent.cancel()
        if self.signal.pending or (self.signal.avatar_job and not self.signal.avatar_job[1].done()):
            self.signal.connected=False
            self.signal.controls()
            self.signal.status.setText("Finishing current operation…")
            event.ignore()
            QTimer.singleShot(250,self.close)
            return
        self.signal.timer.stop();self.timer.stop();self.signal.executor.shutdown(wait=True)
        self.signal.backend.stop()
        if self.signal.history:self.signal.history.close()
        super().closeEvent(event)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--app",action="store_true",help="Open native workspace after successful Google qualification")
    args=p.parse_args()
    private_dir(DESKTOP)
    # Both probe and workspace use the same Chromium profile. Never start two.
    profile_lock=(DESKTOP/"workspace.lock").open("a")
    try:
        fcntl.flock(profile_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("hamYak already running. Close the existing workspace or probe first.")
    app=QApplication(sys.argv[:1])
    app.setApplicationName("hamYak")
    app.setDesktopFileName("org.helix.hamYak")
    app.setStyle("Fusion")
    font=QFont();font.setFamilies(["Noto Sans","DejaVu Sans"]);font.setPixelSize(16)
    app.setFont(font)
    app.setStyleSheet(stylesheet(COLORS))
    window=Workspace() if args.app else Probe()
    appearance=Appearance(app,window)
    window.show()
    code=app.exec()
    appearance.timer.stop()
    # Explicitly destroy the page before its persistent profile. Avoid the
    # observed profile-release warning on normal shutdown.
    view=window.web if args.app else window.view
    view.stop()
    shiboken6.delete(view)
    shiboken6.delete(window.profile)
    shiboken6.delete(window)
    sys.exit(code)

if __name__=="__main__":main()

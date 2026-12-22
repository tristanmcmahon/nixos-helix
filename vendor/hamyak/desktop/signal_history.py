"""Local encrypted history; Secret Service owns the master key.

Order of operations (YAK-4): the master key is provisioned or read from the
Secret Service before anything is created on disk. A failure raises
HistoryUnavailable with a short reason that never contains key material, so
the caller can show "history off: <reason>" instead of discarding it.
"""
import base64
import binascii
import hmac
import json
import os
from pathlib import Path
import sqlite3
import stat
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ATTRS={"application":"org.helix.hamYak","purpose":"signal-history-v1"}
LABEL="hamYak Signal history"
PROMPT_TIMEOUT=120
KEY_BYTES=32

class HistoryUnavailable(RuntimeError):
    """History cannot be opened; str() is a short, secret-free reason."""

def describe(ex):
    """A one-line, bounded, secret-free description of an unexpected error."""
    name=getattr(ex,"name",None) or type(ex).__name__
    return " ".join(str(name).split())[:120]

def encode_key(key):
    # Stored as ASCII text: some Secret Service backends (KWallet) treat
    # text/plain secrets as UTF-8 strings, which would corrupt raw bytes.
    return base64.b64encode(key)

def decode_key(stored):
    if not isinstance(stored,(bytes,bytearray)):return None
    stored=bytes(stored)
    try:
        key=base64.b64decode(stored.strip(),validate=True)
        if len(key)==KEY_BYTES:return key
    except (binascii.Error,ValueError):
        pass
    # Legacy raw 32-byte secrets written by the first prototype.
    return stored if len(stored)==KEY_BYTES else None

def unlock(obj,what):
    if not obj.is_locked():return
    try:dismissed=obj.unlock(timeout=PROMPT_TIMEOUT)
    except TimeoutError:raise HistoryUnavailable(what+" locked; unlock prompt timed out") from None
    if dismissed or obj.is_locked():raise HistoryUnavailable(what+" locked; unlock dismissed")

def create_item(module,bus,collection,secret,replace):
    """CreateItem with every prompt bounded by PROMPT_TIMEOUT.

    secretstorage's Collection.create_item waits on its prompt with no
    timeout; this runs on the GUI thread before the window is shown, so an
    ignored prompt would otherwise hang startup with no window.
    """
    util=module.util
    if not collection.session:collection.session=util.open_session(bus)
    prefix=module.defines.SS_PREFIX
    properties={prefix+"Item.Label":("s",LABEL),prefix+"Item.Attributes":("a{ss}",ATTRS)}
    proxy=util.DBusAddressWrapper(collection.collection_path,prefix+"Collection",bus)
    path,prompt=proxy.call("CreateItem","a{sv}(oayays)b",properties,util.format_secret(collection.session,secret,"text/plain"),replace)
    if len(path)<=1:
        try:dismissed,(signature,path)=util.exec_prompt(bus,prompt,timeout=PROMPT_TIMEOUT)
        except TimeoutError:raise HistoryUnavailable("keyring prompt timed out") from None
        if dismissed:raise HistoryUnavailable("keyring prompt dismissed")
    return module.Item(bus,path,collection.session)

def secret_key(existing,module=None):
    """Return the 32-byte history master key.

    existing: a history database is already on disk. A missing key then fails
    closed (the database is preserved); a new key is created only when no
    history exists.
    """
    if module is None:
        try:import secretstorage as module
        except ImportError:raise HistoryUnavailable("Secret Service library missing") from None
    exceptions=module.exceptions
    try:bus=module.dbus_init()
    except exceptions.SecretServiceNotAvailableException:
        raise HistoryUnavailable("Secret Service unavailable") from None
    try:
        if not module.check_service_availability(bus):
            raise HistoryUnavailable("Secret Service unavailable")
        # Never create a default collection here: that prompt has no timeout.
        try:collection=module.Collection(bus)
        except exceptions.ItemNotFoundException:
            raise HistoryUnavailable("no default keyring collection") from None
        unlock(collection,"keyring")
        items=list(collection.search_items(ATTRS))
        if len(items)>1:raise HistoryUnavailable("ambiguous history key in keyring")
        if items:
            unlock(items[0],"history key")
            key=decode_key(items[0].get_secret())
            if key is not None:return key
            if existing:raise HistoryUnavailable("stored history key unreadable; database preserved")
            # No database can have been encrypted under a key that never
            # decoded to 32 bytes, so replacing it loses nothing.
        elif existing:
            raise HistoryUnavailable("history key missing from keyring; database preserved")
        key=os.urandom(KEY_BYTES)
        item=create_item(module,bus,collection,encode_key(key),replace=bool(items))
        # Read back before any database is created under this key.
        if decode_key(item.get_secret())!=key:
            raise HistoryUnavailable("keyring did not return the stored history key")
        return key
    except HistoryUnavailable:
        raise
    except Exception as ex:
        raise HistoryUnavailable("Secret Service error: "+describe(ex)) from None
    finally:
        bus.close()

def private(path,kind):
    s=path.lstat()
    if not kind(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077:
        raise HistoryUnavailable("history path is not private")

def prepare_directory(directory):
    """Validate an existing history directory without creating anything.

    An empty directory left by earlier failed launches is accepted and, if
    its mode is broader than 0700, tightened; it holds nothing to lose.
    """
    try:s=directory.lstat()
    except FileNotFoundError:return False
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.getuid():
        raise HistoryUnavailable("history path is not private")
    if s.st_mode&0o077:
        if any(directory.iterdir()):raise HistoryUnavailable("history path is not private")
        os.chmod(directory,0o700)
    return True

def committed_tables(path):
    """Let SQLite recover a hot journal (restoring the last committed state,
    never discarding committed data) and count the committed tables.
    Returns None if the file is not a readable SQLite database."""
    db=sqlite3.connect(path)
    try:return db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
    except sqlite3.DatabaseError:return None
    finally:db.close()

INTERRUPTED="recovering interrupted setup; history off this session"

def history_off(ex,log=print):
    """Secret-free reason for a history failure, also written to the log."""
    reason=str(ex) if isinstance(ex,HistoryUnavailable) else "error: "+describe(ex)
    log("hamYak history off:",reason,flush=True)
    return reason

def open_history(directory,key_provider=None,log=print):
    """(History, "") or (None, reason); the reason is logged, never raised."""
    try:return History(directory,key_provider or secret_key),""
    except Exception as ex:return None,history_off(ex,log)

def status_suffix(enabled,reason,fault):
    if fault:return " · history fault; restart"
    return "" if enabled else " · history off: "+reason

class History:
    def __init__(self,directory,key_provider=secret_key):
        directory=Path(directory)
        self.path=directory/"history.sqlite3"
        journal=directory/"history.sqlite3-journal"
        exists=False
        if prepare_directory(directory):
            present=self.path.exists() or self.path.is_symlink()
            if present:private(self.path,stat.S_ISREG)
            if journal.exists() or journal.is_symlink():
                # A journal means history may exist: never create a key now.
                if not present:raise HistoryUnavailable("history journal without database; preserved")
                private(journal,stat.S_ISREG)
                if committed_tables(self.path)==0:
                    # Crash during the first CREATE: nothing was committed.
                    # SQLite has rolled back; a fresh launch sets up history.
                    if journal.exists() and journal.stat().st_size==0:journal.unlink()
                    raise HistoryUnavailable(INTERRUPTED)
                exists=True
            elif present:
                # A zero-length file (interrupted first run) holds no history.
                exists=self.path.stat().st_size>0
        key=key_provider(exists)
        if not isinstance(key,bytes) or len(key)!=KEY_BYTES:raise HistoryUnavailable("invalid history key")
        directory.mkdir(mode=0o700,parents=True,exist_ok=True)
        private(directory,stat.S_ISDIR)
        self.cipher=AESGCM(hmac.digest(key,b"hamyak-history-encryption-v1","sha256"))
        self.index=hmac.digest(key,b"hamyak-history-index-v1","sha256")
        del key
        if not (self.path.exists() or self.path.is_symlink()):
            try:fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
            except OSError:raise HistoryUnavailable("history path is not private") from None
            os.close(fd)
        private(self.path,stat.S_ISREG)
        self.db=sqlite3.connect(self.path)
        try:
            if exists:
                try:
                    row=self.db.execute("SELECT value FROM metadata WHERE name='check'").fetchone()
                    ok=bool(row) and self.decrypt(row[0],b"check")=={"version":1}
                except Exception:
                    ok=False
                if not ok:raise HistoryUnavailable("history key check failed; database preserved")
            self.db.execute("PRAGMA journal_mode=DELETE")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA trusted_schema=OFF")
            if not exists:
                with self.db:
                    self.db.execute("CREATE TABLE metadata(name TEXT PRIMARY KEY,value BLOB NOT NULL)")
                    self.db.execute("CREATE TABLE bindings(peer BLOB PRIMARY KEY,value BLOB NOT NULL)")
                    self.db.execute("CREATE TABLE messages(scope BLOB NOT NULL,ident BLOB NOT NULL,value BLOB NOT NULL,PRIMARY KEY(scope,ident))")
                    self.db.execute("INSERT INTO metadata VALUES('check',?)",(self.encrypt({"version":1},b"check"),))
        except Exception:
            self.db.close()
            raise

    def digest(self,domain,*parts):
        return hmac.digest(self.index,domain+b"\0"+json.dumps(parts,separators=(",",":")).encode(),"sha256")

    def encrypt(self,obj,aad):
        nonce=os.urandom(12)
        return nonce+self.cipher.encrypt(nonce,json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode(),aad)

    def decrypt(self,blob,aad):
        return json.loads(self.cipher.decrypt(blob[:12],blob[12:],aad))

    def binding(self,peer):
        ident=self.digest(b"peer",peer)
        row=self.db.execute("SELECT value FROM bindings WHERE peer=?",(ident,)).fetchone()
        return self.decrypt(row[0],b"binding"+ident)["account"] if row else None

    def bind(self,peer,account):
        if not isinstance(account,str) or not account or len(account)>128:raise RuntimeError("Invalid account")
        ident=self.digest(b"peer",peer)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO bindings VALUES(?,?)",(ident,self.encrypt({"account":account},b"binding"+ident)))

    @staticmethod
    def validate(row):
        if not isinstance(row,dict) or type(row.get("timestamp")) is not int or not 0<row["timestamp"]<253402300799000 or not isinstance(row.get("text"),str) or not row["text"]:
            raise RuntimeError("Invalid message")
        return {"timestamp":row["timestamp"],"text":row["text"],"outgoing":bool(row.get("outgoing",False))}

    def append(self,account,peer,rows):
        scope=self.digest(b"scope",account,peer)
        with self.db:
            for raw in rows:
                row=self.validate(raw)
                ident=self.digest(b"message",account,peer,row["timestamp"],row["outgoing"])
                aad=b"message"+scope+ident
                old=self.db.execute("SELECT value FROM messages WHERE scope=? AND ident=?",(scope,ident)).fetchone()
                if old:
                    if self.decrypt(old[0],aad)!=row:raise RuntimeError("Conflicting message identity")
                else:self.db.execute("INSERT INTO messages VALUES(?,?,?)",(scope,ident,self.encrypt(row,aad)))

    def load(self,account,peer):
        scope=self.digest(b"scope",account,peer)
        return sorted([self.validate(self.decrypt(value,b"message"+scope+ident)) for ident,value in self.db.execute("SELECT ident,value FROM messages WHERE scope=?",(scope,))],key=lambda row:(row["timestamp"],row["outgoing"]))

    def close(self):
        self.db.close()

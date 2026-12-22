import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop"))
from signal_history import History

KEY=b"k"*32
ROW={"timestamp":123456789,"text":"private message fixture","outgoing":False}

class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"history"
    def tearDown(self):self.temp.cleanup()
    def open(self,key=KEY):return History(self.path,lambda exists:key)
    def test_restart_dedup_isolation(self):
        h=self.open();h.bind("+12345678","account-a")
        h.append("account-a","+12345678",[ROW,ROW]);h.close()
        h=self.open()
        self.assertEqual(h.binding("+12345678"),"account-a")
        self.assertEqual(h.load("account-a","+12345678"),[ROW])
        self.assertEqual(h.load("account-b","+12345678"),[])
        self.assertEqual(h.load("account-a","+87654321"),[])
        h.close()
        raw=(self.path/"history.sqlite3").read_bytes()
        for text in (b"private message fixture",b"+12345678",b"account-a"):self.assertNotIn(text,raw)
    def test_wrong_key_preserves_database(self):
        h=self.open();h.append("a","p",[ROW]);h.close()
        before=(self.path/"history.sqlite3").read_bytes()
        with self.assertRaises(Exception):self.open(b"z"*32)
        self.assertEqual((self.path/"history.sqlite3").read_bytes(),before)
    def test_atomic_batch_and_tampering(self):
        h=self.open()
        with self.assertRaises(RuntimeError):h.append("a","p",[ROW,{}])
        self.assertEqual(h.load("a","p"),[])
        h.append("a","p",[ROW])
        with self.assertRaises(RuntimeError):h.append("a","p",[dict(ROW,text="different")])
        self.assertEqual(h.load("a","p"),[ROW])
        with h.db:h.db.execute("UPDATE messages SET value=zeroblob(length(value))")
        with self.assertRaises(Exception):h.load("a","p")
        h.close()

import base64
import os
import shutil
import sqlite3
import stat
from types import SimpleNamespace
from unittest import mock
import signal_history
from signal_history import (ATTRS, INTERRUPTED, PROMPT_TIMEOUT, HistoryUnavailable,
                            open_history, secret_key, status_suffix)

class NotAvailable(Exception):pass
class NotFound(Exception):pass
class Dismissed(Exception):pass

class FakeItem:
    def __init__(self,secret,locked=False):self.secret=secret;self.locked=locked
    def is_locked(self):return self.locked
    def unlock(self,timeout=None):self.locked=False;return False
    def get_secret(self):
        if self.locked:raise RuntimeError("locked")
        return self.secret

class FakeService:
    """In-memory Secret Service with no existing item unless one is added.

    Mirrors the parts of the secretstorage module that secret_key uses,
    including the low-level CreateItem/prompt path.
    """
    def __init__(self,available=True,locked=False,unlockable=True,mangle=False,
                 default=True,prompt=None,readback=None):
        self.available=available;self.locked=locked;self.unlockable=unlockable
        self.mangle=mangle;self.default=default;self.prompt=prompt;self.readback=readback
        self.items=[];self.created=0;self.closed=0;self.replace_flags=[];self.prompt_timeouts=[]
        self.session=None;self.collection_path="/org/freedesktop/secrets/aliases/default"
        self.exceptions=SimpleNamespace(SecretServiceNotAvailableException=NotAvailable,
                                        ItemNotFoundException=NotFound,PromptDismissedException=Dismissed)
        self.defines=SimpleNamespace(SS_PREFIX="org.freedesktop.Secret.")
        self.util=SimpleNamespace(open_session=lambda bus:"session",
                                  format_secret=lambda session,secret,ct:("s",b"",secret,ct),
                                  DBusAddressWrapper=self.wrapper,exec_prompt=self.exec_prompt)
        self.pending=None;self.by_path={}
    # module API
    def dbus_init(self):
        if not self.available:raise NotAvailable("no bus")
        return self
    def close(self):self.closed+=1
    def check_service_availability(self,bus):return True
    def Collection(self,bus):
        if not self.default:raise NotFound("no alias")
        return self
    def Item(self,bus,path,session):
        item=self.by_path[path]
        if self.readback is not None:return FakeItem(self.readback)
        return item
    # collection API
    def is_locked(self):return self.locked
    def unlock(self,timeout=None):
        self.prompt_timeouts.append(timeout)
        if self.prompt=="timeout":raise TimeoutError
        if self.unlockable:self.locked=False
        return not self.unlockable
    def search_items(self,attrs):
        assert attrs==ATTRS
        return list(self.items)
    # low-level CreateItem
    def wrapper(self,path,iface,bus):
        assert path==self.collection_path and iface=="org.freedesktop.Secret.Collection"
        return self
    def call(self,method,signature,props,secret,replace):
        assert method=="CreateItem" and props["org.freedesktop.Secret.Item.Attributes"]==("a{ss}",ATTRS)
        if self.locked:raise RuntimeError("locked")
        self.replace_flags.append(replace)
        self.pending=(secret[2],replace)
        if self.prompt:return "/","/prompt/1"
        return self.store(),"/"
    def store(self):
        secret,replace=self.pending
        assert isinstance(secret,bytes)
        self.created+=1
        if self.mangle:secret=secret.decode("utf-8","replace").encode()
        item=FakeItem(secret)
        if replace:self.items=[item]
        else:self.items.append(item)
        path="/item/%d"%self.created
        self.by_path[path]=item
        return path
    def exec_prompt(self,bus,prompt,timeout=None):
        self.prompt_timeouts.append(timeout)
        if self.prompt=="timeout":raise TimeoutError
        if self.prompt=="dismiss":return True,("o","/")
        return False,("o",self.store())

class ProvisioningTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.path=self.root/"signal-history"
        self.db=self.path/"history.sqlite3"
        self.journal=self.path/"history.sqlite3-journal"
    def tearDown(self):self.temp.cleanup()
    def open(self,service):return History(self.path,lambda exists:secret_key(exists,service))
    def seeded(self):
        ss=FakeService();h=self.open(ss);h.append("a","p",[ROW]);h.close();return ss

    # first and later runs
    def test_first_run_creates_key_then_database(self):
        ss=self.seeded()
        self.assertEqual(ss.created,1)
        self.assertEqual(ss.replace_flags,[False])  # never overwrite an item someone else created
        self.assertEqual(len(base64.b64decode(ss.items[0].secret,validate=True)),32)
        self.assertTrue(self.db.exists())
        self.assertEqual(ss.closed,1)

    def test_second_run_reads_key_back(self):
        ss=self.seeded()
        h=self.open(ss);self.assertEqual(h.load("a","p"),[ROW]);h.close()
        self.assertEqual(ss.created,1)

    def test_key_never_written_to_disk(self):
        ss=self.seeded()
        key=base64.b64decode(ss.items[0].secret)
        for f in self.root.rglob("*"):
            if f.is_file():
                data=f.read_bytes()
                self.assertNotIn(key,data);self.assertNotIn(ss.items[0].secret,data)

    def test_binary_mangling_backend_still_round_trips(self):
        # KWallet-style text/plain handling must not corrupt the stored key.
        ss=FakeService(mangle=True)
        h=self.open(ss);h.append("a","p",[ROW]);h.close()
        h=self.open(ss);self.assertEqual(h.load("a","p"),[ROW]);h.close()

    def test_readback_mismatch_creates_no_database(self):
        ss=FakeService(readback=base64.b64encode(b"q"*32))
        with self.assertRaisesRegex(HistoryUnavailable,"did not return the stored history key"):self.open(ss)
        self.assertFalse(self.path.exists())

    def test_legacy_raw_key_accepted(self):
        ss=FakeService();ss.items=[FakeItem(KEY)]
        h=self.open(ss);h.append("a","p",[ROW]);h.close()
        self.assertEqual(ss.created,0)
        h=History(self.path,lambda exists:KEY);self.assertEqual(h.load("a","p"),[ROW]);h.close()

    # Secret Service states and bounded prompts
    def test_locked_keyring_is_unlocked_or_reported(self):
        ss=FakeService(locked=True)
        self.open(ss).close()
        self.assertFalse(ss.locked);self.assertIn(PROMPT_TIMEOUT,ss.prompt_timeouts)
        ss2=FakeService(locked=True,unlockable=False)
        self.path=self.root/"other"
        with self.assertRaisesRegex(HistoryUnavailable,"keyring locked; unlock dismissed"):self.open(ss2)
        self.assertFalse(self.path.exists())

    def test_every_prompt_is_bounded(self):
        ss=FakeService(prompt="accept")
        self.open(ss).close()
        self.assertEqual(ss.prompt_timeouts,[PROMPT_TIMEOUT])
        for mode,reason in (("timeout","keyring prompt timed out"),("dismiss","keyring prompt dismissed")):
            self.path=self.root/mode
            ss=FakeService(prompt=mode)
            with self.assertRaisesRegex(HistoryUnavailable,reason):self.open(ss)
            self.assertEqual(ss.prompt_timeouts,[PROMPT_TIMEOUT]);self.assertFalse(self.path.exists())
        ss=FakeService(locked=True,prompt="timeout");self.path=self.root/"unlock"
        with self.assertRaisesRegex(HistoryUnavailable,"keyring locked; unlock prompt timed out"):self.open(ss)

    def test_missing_default_collection_is_not_created(self):
        with self.assertRaisesRegex(HistoryUnavailable,"no default keyring collection"):self.open(FakeService(default=False))
        self.assertFalse(self.path.exists())

    def test_service_unavailable_reports_and_creates_nothing(self):
        with self.assertRaisesRegex(HistoryUnavailable,"^Secret Service unavailable$"):self.open(FakeService(available=False))
        self.assertFalse(self.path.exists())

    def test_unexpected_error_reason_is_secret_free(self):
        ss=FakeService()
        def boom(*a,**k):raise ValueError("secret-looking detail")
        ss.call=boom
        with self.assertRaises(HistoryUnavailable) as cm:self.open(ss)
        self.assertEqual(str(cm.exception),"Secret Service error: ValueError")
        self.assertEqual(ss.closed,1)

    # fail closed
    def test_wrong_key_fails_closed_and_preserves(self):
        ss=self.seeded()
        before=self.db.read_bytes()
        ss.items=[FakeItem(base64.b64encode(b"z"*32))]
        with self.assertRaisesRegex(HistoryUnavailable,"key check failed; database preserved"):self.open(ss)
        self.assertEqual(self.db.read_bytes(),before)
        self.assertEqual(ss.created,1)  # first run only; no replacement key

    def test_lost_key_never_replaces_existing_database(self):
        ss=self.seeded()
        before=self.db.read_bytes()
        ss.items=[]
        with self.assertRaisesRegex(HistoryUnavailable,"missing from keyring; database preserved"):self.open(ss)
        ss.items=[FakeItem(b"not a key")]
        with self.assertRaisesRegex(HistoryUnavailable,"unreadable; database preserved"):self.open(ss)
        self.assertEqual(ss.created,1)  # first run only; no replacement key
        self.assertEqual(self.db.read_bytes(),before)

    def test_unreadable_key_without_database_is_replaced_not_duplicated(self):
        ss=FakeService();ss.items=[FakeItem(b"\xef\xbf\xbd"*20)]
        self.open(ss).close()
        self.assertEqual(ss.replace_flags,[True])
        self.assertEqual(len(ss.items),1);self.assertEqual(ss.created,1)
        self.open(ss).close()  # a duplicate would now be "ambiguous"

    def test_ambiguous_key_refused(self):
        ss=FakeService();ss.items=[FakeItem(KEY),FakeItem(KEY)]
        with self.assertRaisesRegex(HistoryUnavailable,"ambiguous"):self.open(ss)

    # migration from the broken runs
    def test_existing_empty_directory_from_broken_runs(self):
        self.path.mkdir(mode=0o700)
        ss=FakeService()
        h=self.open(ss);h.append("a","p",[ROW]);h.close()
        self.assertEqual(ss.created,1)
        h=self.open(ss);self.assertEqual(h.load("a","p"),[ROW]);h.close()

    def test_existing_empty_directory_with_loose_mode_is_tightened(self):
        self.path.mkdir();os.chmod(self.path,0o755)
        self.open(FakeService()).close()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o700)

    def test_loose_directory_with_content_refused(self):
        self.path.mkdir();os.chmod(self.path,0o755);(self.path/"other").write_bytes(b"")
        ss=FakeService()
        with self.assertRaisesRegex(HistoryUnavailable,"not private"):self.open(ss)
        self.assertEqual(ss.created,0)

    def test_zero_length_database_from_interrupted_run(self):
        self.path.mkdir(mode=0o700)
        fd=os.open(self.db,os.O_CREAT|os.O_WRONLY,0o600);os.close(fd)
        ss=FakeService()
        h=self.open(ss);h.append("a","p",[ROW]);h.close()
        h=self.open(ss);self.assertEqual(h.load("a","p"),[ROW]);h.close()

    def hot_copy(self,source,setup):
        """Copy a database mid-transaction: the copy has a hot journal."""
        db=sqlite3.connect(source,isolation_level=None)
        db.execute("PRAGMA journal_mode=DELETE");db.execute("PRAGMA cache_size=1")
        db.execute("BEGIN IMMEDIATE");setup(db)
        self.assertTrue(Path(str(source)+"-journal").exists())
        self.path.mkdir(mode=0o700,exist_ok=True)
        shutil.copyfile(source,self.db);shutil.copyfile(str(source)+"-journal",self.journal)
        os.chmod(self.db,0o600);os.chmod(self.journal,0o600)
        db.execute("ROLLBACK");db.close()

    def test_hot_journal_from_interrupted_first_create(self):
        src=self.root/"src.sqlite3";fd=os.open(src,os.O_CREAT|os.O_WRONLY,0o600);os.close(fd)
        def setup(db):
            db.execute("CREATE TABLE metadata(name TEXT PRIMARY KEY,value BLOB NOT NULL)")
            db.executemany("INSERT INTO metadata VALUES(?,?)",[(str(i),b"x"*2000) for i in range(200)])
        self.hot_copy(src,setup)
        self.assertGreater(self.db.stat().st_size,0)
        ss=FakeService()
        with self.assertRaisesRegex(HistoryUnavailable,"^"+INTERRUPTED+"$"):self.open(ss)
        self.assertEqual(ss.created,0)  # no key while a journal exists
        self.assertFalse(self.journal.exists())
        h=self.open(ss);h.append("a","p",[ROW]);h.close()  # next launch sets up
        self.assertEqual(ss.created,1)

    def test_hot_journal_over_existing_history_counts_as_history(self):
        ss=self.seeded()
        src=self.root/"src.sqlite3";shutil.copyfile(self.db,src)
        shutil.rmtree(self.path)
        self.hot_copy(src,lambda db:db.executemany("INSERT INTO metadata VALUES(?,?)",[(str(i),b"x"*2000) for i in range(200)]))
        ss.items=[]
        with self.assertRaisesRegex(HistoryUnavailable,"missing from keyring; database preserved"):self.open(ss)
        self.assertEqual(ss.created,1)

    def test_journal_without_database_is_history(self):
        self.path.mkdir(mode=0o700)
        fd=os.open(self.journal,os.O_CREAT|os.O_WRONLY,0o600);os.write(fd,b"j"*512);os.close(fd)
        ss=FakeService()
        with self.assertRaisesRegex(HistoryUnavailable,"journal without database; preserved"):self.open(ss)
        self.assertEqual(ss.created,0);self.assertFalse(self.db.exists())

    # permissions and races
    def test_permissions(self):
        self.open(FakeService()).close()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o700)
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode),0o600)

    def test_loose_database_file_refused(self):
        ss=FakeService()
        self.open(ss).close()
        os.chmod(self.db,0o644)
        with self.assertRaisesRegex(HistoryUnavailable,"not private"):self.open(ss)

    def test_symlinked_database_refused(self):
        self.path.mkdir(mode=0o700)
        target=self.root/"elsewhere";target.write_bytes(b"")
        os.symlink(target,self.db)
        with self.assertRaisesRegex(HistoryUnavailable,"not private"):self.open(FakeService())

    def test_foreign_owner_refused(self):
        other=os.getuid()+1
        with mock.patch.object(signal_history.os,"getuid",return_value=other):
            with self.assertRaisesRegex(HistoryUnavailable,"not private"):History(self.path,lambda exists:KEY)  # new directory
            calls=[]
            with self.assertRaisesRegex(HistoryUnavailable,"not private"):History(self.path,lambda exists:calls.append(exists) or KEY)  # existing directory
            self.assertEqual(calls,[])  # refused before the keyring is touched

    def test_directory_replaced_during_key_fetch_refused(self):
        def plant(exists):
            self.path.mkdir();os.chmod(self.path,0o755);(self.path/"x").write_bytes(b"");return KEY
        with self.assertRaisesRegex(HistoryUnavailable,"not private"):History(self.path,plant)
        shutil.rmtree(self.path)
        def plant_link(exists):
            (self.root/"d").mkdir(mode=0o700);os.symlink(self.root/"d",self.path);return KEY
        with self.assertRaisesRegex(HistoryUnavailable,"not private"):History(self.path,plant_link)
        self.assertEqual(list((self.root/"d").iterdir()),[])

    def test_file_planted_during_key_fetch_refused(self):
        def plant(exists):
            self.path.mkdir(mode=0o700);self.db.write_bytes(b"");os.chmod(self.db,0o644);return KEY
        with self.assertRaisesRegex(HistoryUnavailable,"not private"):History(self.path,plant)

    def test_symlink_raced_after_check_refused(self):
        target=self.root/"target"
        real_exists=Path.exists;real_is_symlink=Path.is_symlink
        def plant(exists):
            self.path.mkdir(mode=0o700);os.symlink(target,self.db);return KEY
        hide=lambda f:(lambda p:False if p==self.db else f(p))
        with mock.patch.object(Path,"exists",hide(real_exists)),mock.patch.object(Path,"is_symlink",hide(real_is_symlink)):
            with self.assertRaisesRegex(HistoryUnavailable,"not private"):History(self.path,plant)
        self.assertFalse(target.exists())

class CryptoTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.h=History(Path(self.temp.name)/"h",lambda exists:KEY)
    def tearDown(self):self.h.close();self.temp.cleanup()
    def test_nonce_is_random(self):
        a=self.h.encrypt(ROW,b"aad");b=self.h.encrypt(ROW,b"aad")
        self.assertNotEqual(a,b)
        self.assertNotEqual(a[:12],b[:12]);self.assertNotEqual(a[:12],bytes(12))
    def test_ciphertext_swaps_fail(self):
        h=self.h
        other=dict(ROW,timestamp=ROW["timestamp"]+1,text="second")
        h.append("a","p",[ROW,other]);h.append("b","q",[ROW])
        rows=h.db.execute("SELECT scope,ident,value FROM messages").fetchall()
        mine=[r for r in rows if r[0]==h.digest(b"scope","a","p")]
        theirs=[r for r in rows if r[0]==h.digest(b"scope","b","q")][0]
        # swap between two rows of the same scope
        with h.db:
            h.db.execute("UPDATE messages SET value=? WHERE scope=? AND ident=?",(mine[1][2],mine[0][0],mine[0][1]))
            h.db.execute("UPDATE messages SET value=? WHERE scope=? AND ident=?",(mine[0][2],mine[1][0],mine[1][1]))
        with self.assertRaises(Exception):h.load("a","p")
        # move a ciphertext into another scope/ident pair
        with h.db:h.db.execute("UPDATE messages SET value=? WHERE scope=?",(mine[0][2],theirs[0]))
        with self.assertRaises(Exception):h.load("b","q")
    def test_binding_swap_fails(self):
        h=self.h;h.bind("+1111111","acct-a");h.bind("+2222222","acct-b")
        a,b=h.db.execute("SELECT peer,value FROM bindings ORDER BY peer").fetchall()
        with h.db:h.db.execute("UPDATE bindings SET value=? WHERE peer=?",(b[1],a[0]))
        peer="+1111111" if a[0]==h.digest(b"peer","+1111111") else "+2222222"
        with self.assertRaises(Exception):h.binding(peer)

class StatusSurfaceTests(unittest.TestCase):
    """The real path hamyak.py uses: open_history, history_off, status_suffix."""
    def test_unavailable_reason_reaches_status_and_log(self):
        with tempfile.TemporaryDirectory() as d:
            logged=[]
            h,reason=open_history(Path(d)/"h",lambda exists:secret_key(exists,FakeService(available=False)),log=lambda *a,**k:logged.append(a))
            self.assertIsNone(h)
            self.assertEqual(reason,"Secret Service unavailable")
            self.assertEqual(logged,[("hamYak history off:","Secret Service unavailable")])
            self.assertEqual(status_suffix(False,reason,False)," · history off: Secret Service unavailable")
    def test_success_has_no_suffix_and_no_log(self):
        with tempfile.TemporaryDirectory() as d:
            ss=FakeService();logged=[]
            h,reason=open_history(Path(d)/"h",lambda exists:secret_key(exists,ss),log=lambda *a,**k:logged.append(a))
            self.assertIsNotNone(h);h.close()
            self.assertEqual((reason,logged,status_suffix(True,reason,False)),("",[],""))
            self.assertEqual(status_suffix(True,"",True)," · history fault; restart")
    def test_unexpected_error_logged_without_detail(self):
        with tempfile.TemporaryDirectory() as d:
            logged=[]
            def boom(exists):raise OSError("secret-looking detail")
            h,reason=open_history(Path(d)/"h",boom,log=lambda *a,**k:logged.append(a))
            self.assertEqual(reason,"error: OSError")
            self.assertNotIn("secret-looking","".join(map(str,logged)))
    def test_hamyak_uses_these_helpers(self):
        src=(Path(__file__).resolve().parents[1]/"desktop"/"hamyak.py").read_text()
        self.assertIn("open_history(DESKTOP/\"signal-history\")",src)
        self.assertIn("status_suffix(self.history is not None,self.history_reason,self.history_fault)",src)

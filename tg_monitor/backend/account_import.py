"""Импорт Telegram-аккаунтов: tdata-zip, .session файл, StringSession."""
import os
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from telethon import TelegramClient
from telethon.sessions import StringSession, SQLiteSession

from config import settings
from proxy_util import parse_proxy_for_telethon

SESSIONS_DIR = Path(__file__).parent / "sessions"
SESSIONS_DIR.mkdir(exist_ok=True)


def _safe_name(s: str) -> str:
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in s)[:80]


async def validate_session(session_path: str, proxy_str: str | None = None) -> dict:
    """Подключиться, забрать инфу: phone, user_id, username, dc_id."""
    if session_path.endswith(".session"):
        session_path = session_path[:-8]
    try:
        proxy_tuple, conn_cls = parse_proxy_for_telethon(proxy_str)
    except Exception as e:
        return {"ok": False, "error": f"bad proxy: {e}"}
    client = TelegramClient(
        session_path,
        settings.tg_api_id,
        settings.tg_api_hash,
        connection=conn_cls,
        proxy=proxy_tuple,
        connection_retries=2,
        retry_delay=2,
        timeout=15,
    )
    try:
        await client.connect()
        if not await client.is_user_authorized():
            # Try to get more information about why authorization failed
            error_details = "not_authorized"
            
            # Check session file for auth_key details
            try:
                session_file = f"{session_path}.session"
                if os.path.exists(session_file):
                    import sqlite3
                    conn = sqlite3.connect(session_file)
                    cursor = conn.cursor()
                    cursor.execute("SELECT dc_id, auth_key FROM sessions LIMIT 1")
                    row = cursor.fetchone()
                    conn.close()
                    
                    if row:
                        dc_id, auth_key = row
                        auth_key_len = len(auth_key) if auth_key else 0
                        error_details += f" (DC: {dc_id}, auth_key: {auth_key_len} bytes)"
                        
                        # Add specific diagnostics based on auth_key
                        if auth_key_len == 256:
                            # Check if auth_key is all zeros
                            zero_count = sum(1 for b in auth_key if b == 0) if auth_key else 0
                            if zero_count > 250:
                                error_details += f" - auth_key consists of {zero_count}/256 zeros (invalid)"
                            else:
                                error_details += f" - auth_key has correct length but invalid content"
                        elif auth_key_len == 13:
                            error_details += f" - known opentele bug: auth_key truncated to 13 bytes"
                        elif auth_key_len == 0:
                            error_details += f" - auth_key empty"
            except Exception as e:
                # Ignore errors in diagnostics
                pass
            
            try:
                # Check if we can get any session info from client
                if hasattr(client.session, 'dc_id'):
                    if 'DC:' not in error_details:  # Avoid duplicate
                        error_details += f" (DC: {client.session.dc_id})"
                
                # Try a simple API call to see if we get a specific error
                await client.get_me()
            except Exception as auth_error:
                error_type = type(auth_error).__name__
                if "AUTH_KEY" in str(auth_error).upper():
                    error_details += f" - auth_key invalid or expired"
                elif "FLOOD" in str(auth_error).upper():
                    error_details += f" - flood wait error"
                elif "PHONE" in str(auth_error).upper():
                    error_details += f" - phone number invalid"
                elif "SESSION" in str(auth_error).upper():
                    error_details += f" - session revoked or expired"
                else:
                    error_details += f" - {error_type}: {str(auth_error)[:100]}"
            
            # Add recommendation based on error
            if "opentele" in error_details.lower() or "13 bytes" in error_details:
                error_details += " - Try updating opentele: pip install -U opentele"
            elif "auth_key invalid" in error_details.lower():
                error_details += " - Account may be banned or session expired"
            
            return {"ok": False, "error": error_details}
        me = await client.get_me()
        return {
            "ok": True,
            "phone": getattr(me, "phone", None) and "+" + me.phone,
            "user_id": me.id,
            "username": me.username,
            "first_name": me.first_name,
            "dc_id": client.session.dc_id,
        }
    except Exception as e:
        error_msg = f"{type(e).__name__}: {e}"
        # Add more context for common errors
        if "AUTH_KEY" in str(e).upper():
            error_msg += " (auth_key invalid - account may be banned or session expired)"
        elif "FLOOD" in str(e).upper():
            error_msg += " (flood wait - try again later)"
        elif "CONNECTION" in str(e).upper() or "TIMEOUT" in str(e).upper():
            error_msg += " (network issue - check proxy/internet connection)"
        return {"ok": False, "error": error_msg}
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def import_tdata_zip(zip_path: str, suggested_name: str | None = None, proxy_str: str | None = None) -> dict:
    """Распаковать tdata-zip и сконвертировать через opentele."""
    from opentele.api import UseCurrentSession
    from opentele.td import TDesktop

    with tempfile.TemporaryDirectory() as tmp:
        try:
            with zipfile.ZipFile(zip_path) as zf:
                zf.extractall(tmp)
        except Exception as e:
            return {"ok": False, "error": f"bad zip: {e}"}

        tdata_dir = _find_tdata(tmp)
        if not tdata_dir:
            return {"ok": False, "error": "tdata folder not found inside zip"}

        try:
            tdesk = TDesktop(tdata_dir)
            if not tdesk.isLoaded():
                # Provide more detailed diagnostics
                error_details = []
                # Check if tdata directory structure is valid
                if not os.path.exists(os.path.join(tdata_dir, "key_datas")):
                    error_details.append("missing key_datas folder")
                if not os.path.exists(os.path.join(tdata_dir, "dbs")):
                    error_details.append("missing dbs folder")
                if not os.listdir(tdata_dir):
                    error_details.append("empty tdata directory")
                
                error_msg = "tdata not loaded (account not logged in Telegram Desktop)"
                if error_details:
                    error_msg += f" - diagnostics: {', '.join(error_details)}"
                return {"ok": False, "error": error_msg}

            stem_base = _safe_name(suggested_name or Path(zip_path).stem)
            stem = stem_base
            i = 1
            while (SESSIONS_DIR / f"{stem}.session").exists():
                stem = f"{stem_base}_{i}"
                i += 1
            session_stem = str(SESSIONS_DIR / stem)

            client = await tdesk.ToTelethon(session=session_stem, flag=UseCurrentSession)
            try:
                await client.disconnect()
            except Exception:
                pass

            # Check if session file was created and has auth data
            session_file = f"{session_stem}.session"
            if not os.path.exists(session_file):
                return {"ok": False, "error": "session file was not created by opentele"}
            
            # Verify session file has valid auth_key
            try:
                import sqlite3
                conn = sqlite3.connect(session_file)
                cursor = conn.cursor()
                cursor.execute("SELECT dc_id, auth_key FROM sessions LIMIT 1")
                row = cursor.fetchone()
                conn.close()
                
                if not row:
                    return {"ok": False, "error": "session created but contains no auth data", "session_path": session_stem}
                
                dc_id, auth_key = row
                if not auth_key:
                    return {"ok": False, "error": "session created but auth_key is empty", "session_path": session_stem}
                
                # Check auth_key length
                auth_key_len = len(auth_key)
                if auth_key_len != 256:
                    # This is the critical bug we discovered!
                    error_msg = f"session created but auth_key has invalid length: {auth_key_len} bytes (should be 256)"
                    error_msg += f" - DC ID: {dc_id}"
                    
                    # Try to understand what's in the auth_key
                    if auth_key_len == 13:
                        error_msg += " - This is a known opentele bug (auth_key truncated)"
                        # Try to decode what's in the 13 bytes
                        try:
                            # Check if it's a string or some other data
                            as_string = auth_key.decode('utf-8', errors='ignore')
                            if as_string:
                                error_msg += f" - Data looks like: {repr(as_string)}"
                        except:
                            pass
                    elif auth_key_len == 0:
                        error_msg += " - auth_key is completely empty"
                    else:
                        error_msg += f" - Unexpected length"
                    
                    # Check if auth_key is all zeros (invalid)
                    zero_count = sum(1 for b in auth_key if b == 0)
                    if zero_count > 250:
                        error_msg += f" - auth_key consists mostly of zeros ({zero_count}/256)"
                    
                    return {"ok": False, "error": error_msg, "session_path": session_stem}
                
                # Check if auth_key is all zeros (invalid even with correct length)
                zero_count = sum(1 for b in auth_key if b == 0)
                if zero_count > 250:
                    return {"ok": False, "error": f"session created but auth_key is invalid (all zeros: {zero_count}/256 bytes)", "session_path": session_stem}
                
                # Log successful auth_key validation
                print(f"[DEBUG] Session created with valid auth_key: {auth_key_len} bytes, DC: {dc_id}")
                
            except Exception as e:
                return {"ok": False, "error": f"cannot read/validate session file: {e}", "session_path": session_stem}

            # дополним информацией через подключение
            info = await validate_session(session_stem, proxy_str=proxy_str)
            if not info["ok"]:
                # сессия записана, но валидация упала — может из-за сети.
                # вернём то, что есть, но без верификации
                error_msg = f"session created but validation failed: {info.get('error')}"
                # Add more context about the error
                if info.get('error') == 'not_authorized':
                    error_msg += " (account may be banned, logged out, or session invalid)"
                
                # Try StringSession as fallback if opentele failed
                string_session_result = await _try_string_session_from_tdata(tdata_dir, session_stem, proxy_str)
                if string_session_result["ok"]:
                    print(f"[INFO] StringSession fallback successful for {session_stem}")
                    return string_session_result
                
                return {"ok": False, "error": error_msg, "session_path": session_stem}
            info["session_path"] = session_stem
            return info
        except Exception as e:
            import traceback
            error_details = f"opentele: {type(e).__name__}: {e}\n{traceback.format_exc()[:500]}"
            
            # Try StringSession as fallback
            try:
                string_session_result = await _try_string_session_from_tdata(tdata_dir, None, proxy_str)
                if string_session_result["ok"]:
                    print(f"[INFO] StringSession fallback successful after opentele exception")
                    return string_session_result
            except Exception as fallback_error:
                error_details += f"\nStringSession fallback also failed: {fallback_error}"
            
            return {"ok": False, "error": error_details}


def _find_tdata(root: str) -> str | None:
    """Найти папку tdata внутри распакованного zip."""
    for dirpath, dirnames, _ in os.walk(root):
        if "tdata" in dirnames:
            return os.path.join(dirpath, "tdata")
        # zip может быть с самим содержимым tdata в корне
        if any(x in dirnames + os.listdir(dirpath) for x in ("key_datas",)):
            if "key_datas" in os.listdir(dirpath):
                return dirpath
    return None


async def _try_string_session_from_tdata(tdata_dir: str, suggested_session_name: str | None = None, proxy_str: str | None = None) -> dict:
    """Попробовать создать StringSession из tdata в обход opentele багов.
    
    Аргументы:
      tdata_dir — путь к папке tdata
      suggested_session_name — желаемое имя сессии (если None, генерируется)
      proxy_str — строка прокси
    
    Возвращает тот же формат, что и import_tdata_zip.
    """
    try:
        # Try to import opentele
        from opentele.td import TDesktop
        from opentele.tl import TelegramClient
        
        # Create TDesktop instance
        tdesk = TDesktop(tdata_dir)
        
        # Try to convert to Telethon client with StringSession
        # First, let's try to get the auth key directly
        print(f"[DEBUG] Attempting StringSession conversion from tdata: {tdata_dir}")
        
        # Get the main account from tdata
        accounts = list(tdesk.iter_accounts())
        if not accounts:
            return {"ok": False, "error": "no accounts found in tdata"}
        
        # Take the first account
        account = accounts[0]
        
        # Get auth key and DC ID
        auth_key = account.auth_key.key
        dc_id = account.dc_id
        
        # Validate auth_key
        if not auth_key:
            return {"ok": False, "error": "auth_key is empty in tdata"}
        
        auth_key_len = len(auth_key)
        if auth_key_len != 256:
            return {"ok": False, "error": f"auth_key in tdata has invalid length: {auth_key_len} bytes (should be 256)"}
        
        # Create a StringSession from the auth_key and DC ID
        # Telethon's StringSession can be created from auth_key bytes
        from telethon.sessions import StringSession
        
        # Create a minimal session with auth_key and dc_id
        session = StringSession()
        session.set_dc(dc_id, account.server_address, account.port)
        session.auth_key = auth_key
        
        # Generate the string representation
        session_string = session.save()
        
        # Now validate this string session
        print(f"[DEBUG] Created StringSession from tdata, length: {len(session_string)} chars")
        
        # Use the existing import_string_session function to validate
        # But we need to call it directly, not through HTTP endpoint
        # Let's create a temporary validation
        
        # Parse proxy
        proxy_tuple, conn_cls = parse_proxy_for_telethon(proxy_str)
        
        # Create client with StringSession
        client = TelegramClient(
            StringSession(session_string),
            settings.tg_api_id,
            settings.tg_api_hash,
            connection=conn_cls,
            proxy=proxy_tuple,
            connection_retries=2,
            retry_delay=2,
            timeout=15,
        )
        
        try:
            await client.connect()
            if not await client.is_user_authorized():
                return {"ok": False, "error": "StringSession created but not authorized"}
            
            me = await client.get_me()
            
            # Generate session name if not provided
            if suggested_session_name is None:
                suggested_session_name = f"tdata_{me.id}"
            
            # Save as SQLite session for compatibility
            session_stem = _safe_name(suggested_session_name)
            session_path = str(SESSIONS_DIR / session_stem)
            
            # Convert StringSession to SQLite session
            sqlite_session = SQLiteSession(session_path)
            sqlite_session.set_dc(dc_id, account.server_address, account.port)
            sqlite_session.auth_key = auth_key
            sqlite_session.save()
            
            return {
                "ok": True,
                "phone": getattr(me, "phone", None) and "+" + me.phone,
                "user_id": me.id,
                "username": me.username,
                "first_name": me.first_name,
                "dc_id": dc_id,
                "session_path": session_stem,
            }
        finally:
            try:
                await client.disconnect()
            except:
                pass
                
    except Exception as e:
        import traceback
        error_details = f"StringSession fallback failed: {type(e).__name__}: {e}\n{traceback.format_exc()[:500]}"
        print(f"[ERROR] {error_details}")
        return {"ok": False, "error": error_details}


async def import_session_file(src_path: str, suggested_name: str | None = None, proxy_str: str | None = None) -> dict:
    """Импорт готового Telethon `.session` SQLite-файла.

    Аргументы:
      src_path — путь к загруженному временному `.session` файлу.
      suggested_name — желаемое имя в `sessions/`; коллизии нумеруются.
      proxy_str — строка прокси для валидации (опц.).

    Возвращает {ok, session_path, phone, user_id, username, first_name, dc_id}.
    """
    if not os.path.isfile(src_path):
        return {"ok": False, "error": "session file not found"}
    # лёгкая sanity-проверка: SQLite header
    try:
        with open(src_path, "rb") as f:
            header = f.read(16)
        if not header.startswith(b"SQLite format 3"):
            return {"ok": False, "error": "not a Telethon .session SQLite file"}
    except Exception as e:
        return {"ok": False, "error": f"read failed: {e}"}
    # схема Telethon-сессии: должна быть таблица `sessions` с auth_key
    try:
        con = sqlite3.connect(src_path)
        try:
            cur = con.cursor()
            tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "sessions" not in tables:
                return {"ok": False, "error": "missing 'sessions' table — likely wrong file"}
            row = cur.execute("SELECT dc_id, auth_key FROM sessions LIMIT 1").fetchone()
            if not row or not row[1]:
                return {"ok": False, "error": "session has no auth_key — not logged in"}
        finally:
            con.close()
    except Exception as e:
        return {"ok": False, "error": f"sqlite open failed: {e}"}

    # копируем в sessions/ под уникальным именем
    stem_base = _safe_name(suggested_name or Path(src_path).stem) or "imported"
    stem = stem_base
    i = 1
    while (SESSIONS_DIR / f"{stem}.session").exists():
        stem = f"{stem_base}_{i}"
        i += 1
    dest_path = str(SESSIONS_DIR / f"{stem}.session")
    try:
        shutil.copyfile(src_path, dest_path)
    except Exception as e:
        return {"ok": False, "error": f"copy failed: {e}"}
    session_stem = dest_path[:-8]  # без .session

    info = await validate_session(session_stem, proxy_str=proxy_str)
    if not info["ok"]:
        # сессия скопирована, но валидация упала — может из-за сети/прокси
        return {
            "ok": False,
            "error": f"session copied but validation failed: {info.get('error')}",
            "session_path": session_stem,
        }
    info["session_path"] = session_stem
    return info


async def import_string_session(string: str, suggested_name: str | None = None, proxy_str: str | None = None) -> dict:
    """Импорт StringSession (Telethon).

    Принимает строку (часто длинная base64-подобная), создаёт SQLite-сессию
    в `sessions/<stem>.session` чтобы дальше система работала единообразно.
    """
    s = (string or "").strip()
    if not s:
        return {"ok": False, "error": "empty string session"}
    # быстрая проверка валидности парсингом
    try:
        StringSession(s)
    except Exception as e:
        return {"ok": False, "error": f"invalid StringSession: {type(e).__name__}: {e}"}

    stem_base = _safe_name(suggested_name or "string_session") or "string_session"
    stem = stem_base
    i = 1
    while (SESSIONS_DIR / f"{stem}.session").exists():
        stem = f"{stem_base}_{i}"
        i += 1
    session_stem = str(SESSIONS_DIR / stem)

    try:
        proxy_tuple, conn_cls = parse_proxy_for_telethon(proxy_str)
    except Exception as e:
        return {"ok": False, "error": f"bad proxy: {e}"}

    # подключаем StringSession-клиент, копируем auth_key в SQLiteSession файл
    src_client = TelegramClient(
        StringSession(s),
        settings.tg_api_id, settings.tg_api_hash,
        connection=conn_cls, proxy=proxy_tuple,
        connection_retries=2, retry_delay=2, timeout=15,
    )
    try:
        await src_client.connect()
        if not await src_client.is_user_authorized():
            return {"ok": False, "error": "string session is not authorized"}
        me = await src_client.get_me()
        # Сохраняем в SQLite — копируем dc + auth_key напрямую
        sqlite_sess = SQLiteSession(session_stem)
        sqlite_sess.set_dc(
            src_client.session.dc_id,
            src_client.session.server_address,
            src_client.session.port,
        )
        sqlite_sess.auth_key = src_client.session.auth_key
        sqlite_sess.save()
        sqlite_sess.close()
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        try: await src_client.disconnect()
        except Exception: pass

    return {
        "ok": True,
        "phone": getattr(me, "phone", None) and "+" + me.phone,
        "user_id": me.id,
        "username": me.username,
        "first_name": me.first_name,
        "dc_id": src_client.session.dc_id,
        "session_path": session_stem,
    }

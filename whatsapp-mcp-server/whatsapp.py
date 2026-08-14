import sqlite3
from datetime import datetime
from dataclasses import dataclass
from typing import Optional, List, Tuple
import os
import os.path
import requests
import json
import audio


# --- LID (Linked Identity) JID resolution helpers ---
# WhatsApp migrated individual chats from phone-based JIDs (@s.whatsapp.net) to
# Linked Identity JIDs (@lid). The bridge stores messages with @lid JIDs but
# older contacts/chats reference @s.whatsapp.net. These helpers bridge the gap.

def _whatsapp_db_path(messages_db_path: str) -> str:
    """Derive whatsapp.db path from messages.db path (sibling file)."""
    return os.path.join(os.path.dirname(messages_db_path), 'whatsapp.db')


def _build_jid_map(messages_db_path: str) -> dict:
    """Build bidirectional JID translation: 'lid@lid' <-> 'phone@s.whatsapp.net'."""
    wa_db = _whatsapp_db_path(messages_db_path)
    jid_map = {}
    if not os.path.exists(wa_db):
        return jid_map
    try:
        conn = sqlite3.connect(wa_db)
        for lid, pn in conn.execute("SELECT lid, pn FROM whatsmeow_lid_map"):
            jid_map[f"{lid}@lid"] = f"{pn}@s.whatsapp.net"
            jid_map[f"{pn}@s.whatsapp.net"] = f"{lid}@lid"
        conn.close()
    except sqlite3.Error:
        pass
    return jid_map


def _build_contact_names(messages_db_path: str) -> dict:
    """Load contact display names from whatsapp.db, keyed by JID."""
    wa_db = _whatsapp_db_path(messages_db_path)
    names = {}
    if not os.path.exists(wa_db):
        return names
    try:
        conn = sqlite3.connect(wa_db)
        for jid, name in conn.execute(
            "SELECT their_jid, COALESCE(push_name, full_name, first_name, business_name) "
            "FROM whatsmeow_contacts "
            "WHERE COALESCE(push_name, full_name, first_name, business_name) IS NOT NULL"
        ):
            names[jid] = name
        conn.close()
    except sqlite3.Error:
        pass
    return names


def _expand_jid(jid: str, jid_map: dict) -> List[str]:
    """Return [jid] plus its translated equivalent. Groups pass through unchanged."""
    if not jid or jid.endswith('@g.us'):
        return [jid] if jid else []
    alt = jid_map.get(jid)
    return [jid, alt] if alt else [jid]


def _resolve_display_name(jid: str, jid_map: dict, contact_names: dict) -> Optional[str]:
    """Resolve a human-readable name for a JID using contacts and lid_map."""
    for candidate in _expand_jid(jid, jid_map):
        name = contact_names.get(candidate)
        if name:
            return name
    return None


def _fix_chat_name(jid: str, raw_name: Optional[str], jid_map: dict, contact_names: dict) -> Optional[str]:
    """Fix chat/message display name — resolve @lid numeric names to real names."""
    if jid and jid.endswith('@lid'):
        resolved = _resolve_display_name(jid, jid_map, contact_names)
        if resolved:
            return resolved
    if raw_name and raw_name != (jid or '').split('@')[0]:
        return raw_name
    resolved = _resolve_display_name(jid, jid_map, contact_names)
    return resolved or raw_name


# Instance configuration — resolved from env vars or defaults
_BRIDGE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'whatsapp-bridge')

INSTANCE_CONFIG = {
    "india": {
        "db_path": os.environ.get("WA_INDIA_DB", os.path.join(_BRIDGE_DIR, 'instances', 'india', 'store', 'messages.db')),
        "api_url": os.environ.get("WA_INDIA_URL", "http://localhost:8110") + "/api",
        "label": "India (+91)",
    },
    "sg": {
        "db_path": os.environ.get("WA_SG_DB", os.path.join(_BRIDGE_DIR, 'instances', 'sg', 'store', 'messages.db')),
        "api_url": os.environ.get("WA_SG_URL", "http://localhost:8120") + "/api",
        "label": "Singapore (+65)",
    },
    "sevaa": {
        "db_path": os.environ.get("WA_SEVAA_DB", os.path.join(_BRIDGE_DIR, 'instances', 'sevaa', 'store', 'messages.db')),
        "api_url": os.environ.get("WA_SEVAA_URL", "http://localhost:8130") + "/api",
        "label": "SEVAA (+91 7676077507)",
    },
}

INSTANCE_ALIASES = {
    "singapore": "sg",
    "in": "india",
    "ind": "india",
}

DEFAULT_INSTANCE = os.environ.get("WA_DEFAULT_INSTANCE", "india")
LEGACY_DB = os.path.join(_BRIDGE_DIR, 'store', 'messages.db')
LEGACY_API = os.environ.get("WHATSAPP_API_BASE_URL", "http://localhost:8100/api")

def _resolve_instance(instance: Optional[str] = None):
    """Return (db_path, api_url) for the given instance."""
    inst = (instance or DEFAULT_INSTANCE).lower()
    inst = INSTANCE_ALIASES.get(inst, inst)
    if inst in INSTANCE_CONFIG:
        cfg = INSTANCE_CONFIG[inst]
        return cfg["db_path"], cfg["api_url"]
    return LEGACY_DB, LEGACY_API

@dataclass
class Message:
    timestamp: datetime
    sender: str
    content: str
    is_from_me: bool
    chat_jid: str
    id: str
    chat_name: Optional[str] = None
    media_type: Optional[str] = None

@dataclass
class Chat:
    jid: str
    name: Optional[str]
    last_message_time: Optional[datetime]
    last_message: Optional[str] = None
    last_sender: Optional[str] = None
    last_is_from_me: Optional[bool] = None

    @property
    def is_group(self) -> bool:
        return self.jid.endswith("@g.us")

@dataclass
class Contact:
    phone_number: str
    name: Optional[str]
    jid: str

@dataclass
class MessageContext:
    message: Message
    before: List[Message]
    after: List[Message]

def get_sender_name(sender_jid: str, instance: Optional[str] = None) -> str:
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)

    # Bare IDs (no @) could be LID numbers or phone numbers — try both forms
    candidates = [sender_jid]
    if '@' not in sender_jid:
        candidates.append(f"{sender_jid}@lid")
        candidates.append(f"{sender_jid}@s.whatsapp.net")

    for jid in candidates:
        name = _resolve_display_name(jid, jid_map, contact_names)
        if name:
            return name

    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        for jid in candidates:
            for expanded in _expand_jid(jid, jid_map):
                cursor.execute("SELECT name FROM chats WHERE jid = ? LIMIT 1", (expanded,))
                result = cursor.fetchone()
                if result and result[0] and result[0] != expanded.split('@')[0]:
                    return result[0]

        phone_part = sender_jid.split('@')[0]
        cursor.execute("SELECT name FROM chats WHERE jid LIKE ? LIMIT 1", (f"%{phone_part}%",))
        result = cursor.fetchone()
        if result and result[0] and result[0] != phone_part:
            return result[0]

        return sender_jid

    except sqlite3.Error as e:
        print(f"Database error while getting sender name: {e}")
        return sender_jid
    finally:
        if 'conn' in locals():
            conn.close()

def format_message(message: Message, show_chat_info: bool = True) -> None:
    """Print a single message with consistent formatting."""
    output = ""

    if show_chat_info and message.chat_name:
        output += f"[{message.timestamp:%Y-%m-%d %H:%M:%S}] Chat: {message.chat_name} "
    else:
        output += f"[{message.timestamp:%Y-%m-%d %H:%M:%S}] "

    content_prefix = ""
    if hasattr(message, 'media_type') and message.media_type:
        content_prefix = f"[{message.media_type} - Message ID: {message.id} - Chat JID: {message.chat_jid}] "

    try:
        sender_name = get_sender_name(message.sender) if not message.is_from_me else "Me"
        output += f"From: {sender_name}: {content_prefix}{message.content}\n"
    except Exception as e:
        print(f"Error formatting message: {e}")
    return output

def format_messages_list(messages: List[Message], show_chat_info: bool = True) -> None:
    output = ""
    if not messages:
        output += "No messages to display."
        return output

    for message in messages:
        output += format_message(message, show_chat_info)
    return output

def list_messages(
    after: Optional[str] = None,
    before: Optional[str] = None,
    sender_phone_number: Optional[str] = None,
    chat_jid: Optional[str] = None,
    query: Optional[str] = None,
    limit: int = 20,
    page: int = 0,
    include_context: bool = True,
    context_before: int = 1,
    context_after: int = 1,
    instance: Optional[str] = None
) -> List[Message]:
    """Get messages matching the specified criteria with optional context."""
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        query_parts = ["SELECT messages.timestamp, messages.sender, chats.name, messages.content, messages.is_from_me, messages.chat_jid, messages.id, messages.media_type FROM messages"]
        query_parts.append("LEFT JOIN chats ON messages.chat_jid = chats.jid")
        where_clauses = []
        params = []

        if after:
            try:
                after = datetime.fromisoformat(after)
            except ValueError:
                raise ValueError(f"Invalid date format for 'after': {after}. Please use ISO-8601 format.")
            where_clauses.append("messages.timestamp > ?")
            params.append(after)

        if before:
            try:
                before = datetime.fromisoformat(before)
            except ValueError:
                raise ValueError(f"Invalid date format for 'before': {before}. Please use ISO-8601 format.")
            where_clauses.append("messages.timestamp < ?")
            params.append(before)

        if sender_phone_number:
            s = sender_phone_number
            if '@' not in s:
                s = f"{s}@s.whatsapp.net"
            sender_jids = _expand_jid(s, jid_map)
            placeholders = ','.join('?' * len(sender_jids))
            where_clauses.append(f"messages.sender IN ({placeholders})")
            params.extend(sender_jids)

        if chat_jid:
            chat_jids = _expand_jid(chat_jid, jid_map)
            placeholders = ','.join('?' * len(chat_jids))
            where_clauses.append(f"messages.chat_jid IN ({placeholders})")
            params.extend(chat_jids)

        if query:
            where_clauses.append("LOWER(messages.content) LIKE LOWER(?)")
            params.append(f"%{query}%")

        if where_clauses:
            query_parts.append("WHERE " + " AND ".join(where_clauses))

        offset = page * limit
        query_parts.append("ORDER BY messages.timestamp DESC")
        query_parts.append("LIMIT ? OFFSET ?")
        params.extend([limit, offset])

        cursor.execute(" ".join(query_parts), tuple(params))
        messages = cursor.fetchall()

        result = []
        for msg in messages:
            chat_j = msg[5]
            chat_name = _fix_chat_name(chat_j, msg[2], jid_map, contact_names)
            message = Message(
                timestamp=datetime.fromisoformat(msg[0]),
                sender=msg[1],
                chat_name=chat_name,
                content=msg[3],
                is_from_me=msg[4],
                chat_jid=chat_j,
                id=msg[6],
                media_type=msg[7]
            )
            result.append(message)

        if include_context and result:
            messages_with_context = []
            for msg in result:
                context = get_message_context(msg.id, context_before, context_after, instance=instance)
                messages_with_context.extend(context.before)
                messages_with_context.append(context.message)
                messages_with_context.extend(context.after)

            return format_messages_list(messages_with_context, show_chat_info=True)

        return format_messages_list(result, show_chat_info=True)

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        return []
    finally:
        if 'conn' in locals():
            conn.close()


def get_message_context(
    message_id: str,
    before: int = 5,
    after: int = 5,
    instance: Optional[str] = None
) -> MessageContext:
    """Get context around a specific message."""
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        cursor.execute("""
            SELECT messages.timestamp, messages.sender, chats.name, messages.content, messages.is_from_me, messages.chat_jid, messages.id, messages.chat_jid, messages.media_type
            FROM messages
            LEFT JOIN chats ON messages.chat_jid = chats.jid
            WHERE messages.id = ?
        """, (message_id,))
        msg_data = cursor.fetchone()

        if not msg_data:
            raise ValueError(f"Message with ID {message_id} not found")

        target_message = Message(
            timestamp=datetime.fromisoformat(msg_data[0]),
            sender=msg_data[1],
            chat_name=_fix_chat_name(msg_data[5], msg_data[2], jid_map, contact_names),
            content=msg_data[3],
            is_from_me=msg_data[4],
            chat_jid=msg_data[5],
            id=msg_data[6],
            media_type=msg_data[8]
        )

        # Get messages before — use all equivalent JIDs for the chat
        chat_jids = _expand_jid(msg_data[7], jid_map)
        jid_placeholders = ','.join('?' * len(chat_jids))

        cursor.execute(f"""
            SELECT messages.timestamp, messages.sender, chats.name, messages.content, messages.is_from_me, messages.chat_jid, messages.id, messages.media_type
            FROM messages
            LEFT JOIN chats ON messages.chat_jid = chats.jid
            WHERE messages.chat_jid IN ({jid_placeholders}) AND messages.timestamp < ?
            ORDER BY messages.timestamp DESC
            LIMIT ?
        """, (*chat_jids, msg_data[0], before))

        before_messages = []
        for msg in cursor.fetchall():
            before_messages.append(Message(
                timestamp=datetime.fromisoformat(msg[0]),
                sender=msg[1],
                chat_name=_fix_chat_name(msg[5], msg[2], jid_map, contact_names),
                content=msg[3],
                is_from_me=msg[4],
                chat_jid=msg[5],
                id=msg[6],
                media_type=msg[7]
            ))

        cursor.execute(f"""
            SELECT messages.timestamp, messages.sender, chats.name, messages.content, messages.is_from_me, messages.chat_jid, messages.id, messages.media_type
            FROM messages
            LEFT JOIN chats ON messages.chat_jid = chats.jid
            WHERE messages.chat_jid IN ({jid_placeholders}) AND messages.timestamp > ?
            ORDER BY messages.timestamp ASC
            LIMIT ?
        """, (*chat_jids, msg_data[0], after))

        after_messages = []
        for msg in cursor.fetchall():
            after_messages.append(Message(
                timestamp=datetime.fromisoformat(msg[0]),
                sender=msg[1],
                chat_name=_fix_chat_name(msg[5], msg[2], jid_map, contact_names),
                content=msg[3],
                is_from_me=msg[4],
                chat_jid=msg[5],
                id=msg[6],
                media_type=msg[7]
            ))

        return MessageContext(
            message=target_message,
            before=before_messages,
            after=after_messages
        )

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        raise
    finally:
        if 'conn' in locals():
            conn.close()


def list_chats(
    query: Optional[str] = None,
    limit: int = 20,
    page: int = 0,
    include_last_message: bool = True,
    sort_by: str = "last_active",
    instance: Optional[str] = None
) -> List[Chat]:
    """Get chats matching the specified criteria."""
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        query_parts = ["""
            SELECT
                chats.jid,
                chats.name,
                chats.last_message_time,
                messages.content as last_message,
                messages.sender as last_sender,
                messages.is_from_me as last_is_from_me
            FROM chats
        """]

        if include_last_message:
            query_parts.append("""
                LEFT JOIN messages ON chats.jid = messages.chat_jid
                AND chats.last_message_time = messages.timestamp
            """)

        order_by = "chats.last_message_time DESC" if sort_by == "last_active" else "chats.name"
        query_parts.append(f"ORDER BY {order_by}")
        query_parts.append("LIMIT 5000")

        cursor.execute(" ".join(query_parts))
        chats = cursor.fetchall()

        result = []
        seen_phones = set()
        q_lower = query.lower() if query else None

        for chat_data in chats:
            jid = chat_data[0]
            name = _fix_chat_name(jid, chat_data[1], jid_map, contact_names)

            if q_lower:
                jid_match = q_lower in jid.lower()
                name_match = name and q_lower in name.lower()
                # Also match against the phone number from the translated JID
                phone_match = False
                alt = jid_map.get(jid)
                if alt:
                    phone_match = q_lower in alt.lower()
                if not jid_match and not name_match and not phone_match:
                    continue

            # Deduplicate: same person may have both @lid and @s.whatsapp.net entries
            phone = None
            if jid.endswith('@s.whatsapp.net'):
                phone = jid.split('@')[0]
            elif jid.endswith('@lid'):
                alt = jid_map.get(jid)
                if alt:
                    phone = alt.split('@')[0]
            if phone:
                if phone in seen_phones:
                    continue
                seen_phones.add(phone)

            chat = Chat(
                jid=jid,
                name=name,
                last_message_time=datetime.fromisoformat(chat_data[2]) if chat_data[2] else None,
                last_message=chat_data[3],
                last_sender=chat_data[4],
                last_is_from_me=chat_data[5]
            )
            result.append(chat)

        start = page * limit
        return result[start:start + limit]

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        return []
    finally:
        if 'conn' in locals():
            conn.close()


def search_contacts(query: str, instance: Optional[str] = None) -> List[Contact]:
    """Search contacts by name or phone number."""
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        search_pattern = '%' + query + '%'

        cursor.execute("""
            SELECT DISTINCT jid, name
            FROM chats
            WHERE (LOWER(name) LIKE LOWER(?) OR LOWER(jid) LIKE LOWER(?))
                AND jid NOT LIKE '%@g.us'
            ORDER BY name, jid
            LIMIT 100
        """, (search_pattern, search_pattern))
        chats_results = cursor.fetchall()

        # Also search whatsapp.db contacts table
        wa_db = _whatsapp_db_path(db_path)
        wa_results = []
        if os.path.exists(wa_db):
            try:
                wa_conn = sqlite3.connect(wa_db)
                wa_results = wa_conn.execute("""
                    SELECT DISTINCT their_jid, COALESCE(push_name, full_name, first_name, business_name)
                    FROM whatsmeow_contacts
                    WHERE (LOWER(COALESCE(push_name, full_name, first_name, business_name, '')) LIKE LOWER(?)
                           OR LOWER(their_jid) LIKE LOWER(?))
                        AND their_jid NOT LIKE '%@g.us'
                    ORDER BY push_name, their_jid
                    LIMIT 100
                """, (search_pattern, search_pattern)).fetchall()
                wa_conn.close()
            except sqlite3.Error:
                pass

        seen_phones = set()
        result = []

        for jid, name in list(chats_results) + list(wa_results):
            name = _fix_chat_name(jid, name, jid_map, contact_names)

            phone = None
            if jid.endswith('@s.whatsapp.net'):
                phone = jid.split('@')[0]
            elif jid.endswith('@lid'):
                alt = jid_map.get(jid)
                if alt:
                    phone = alt.split('@')[0]

            if phone and phone in seen_phones:
                continue
            if phone:
                seen_phones.add(phone)

            # Return the @lid JID when available (matches recent messages)
            preferred_jid = jid
            if jid.endswith('@s.whatsapp.net'):
                lid_jid = jid_map.get(jid)
                if lid_jid:
                    preferred_jid = lid_jid

            contact = Contact(
                phone_number=phone or jid.split('@')[0],
                name=name,
                jid=preferred_jid
            )
            result.append(contact)

        return result[:50]

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        return []
    finally:
        if 'conn' in locals():
            conn.close()


def get_contact_chats(jid: str, limit: int = 20, page: int = 0, instance: Optional[str] = None) -> List[Chat]:
    """Get all chats involving the contact.

    Args:
        jid: The contact's JID to search for
        limit: Maximum number of chats to return (default 20)
        page: Page number for pagination (default 0)
        instance: WhatsApp instance to use (default None)
    """
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        jids = _expand_jid(jid, jid_map)
        jid_placeholders = ','.join('?' * len(jids))

        cursor.execute(f"""
            SELECT DISTINCT
                c.jid,
                c.name,
                c.last_message_time,
                m.content as last_message,
                m.sender as last_sender,
                m.is_from_me as last_is_from_me
            FROM chats c
            JOIN messages m ON c.jid = m.chat_jid
            WHERE m.sender IN ({jid_placeholders}) OR c.jid IN ({jid_placeholders})
            ORDER BY c.last_message_time DESC
            LIMIT ? OFFSET ?
        """, (*jids, *jids, limit, page * limit))

        chats = cursor.fetchall()

        seen_phones = set()
        result = []
        for chat_data in chats:
            chat_jid = chat_data[0]
            name = _fix_chat_name(chat_jid, chat_data[1], jid_map, contact_names)

            phone = None
            if chat_jid.endswith('@s.whatsapp.net'):
                phone = chat_jid.split('@')[0]
            elif chat_jid.endswith('@lid'):
                alt = jid_map.get(chat_jid)
                if alt:
                    phone = alt.split('@')[0]
            if phone and phone in seen_phones:
                continue
            if phone:
                seen_phones.add(phone)

            chat = Chat(
                jid=chat_jid,
                name=name,
                last_message_time=datetime.fromisoformat(chat_data[2]) if chat_data[2] else None,
                last_message=chat_data[3],
                last_sender=chat_data[4],
                last_is_from_me=chat_data[5]
            )
            result.append(chat)

        return result

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        return []
    finally:
        if 'conn' in locals():
            conn.close()


def get_last_interaction(jid: str, instance: Optional[str] = None) -> str:
    """Get most recent message involving the contact."""
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        jids = _expand_jid(jid, jid_map)
        jid_placeholders = ','.join('?' * len(jids))

        cursor.execute(f"""
            SELECT
                m.timestamp,
                m.sender,
                c.name,
                m.content,
                m.is_from_me,
                m.chat_jid,
                m.id,
                m.media_type
            FROM messages m
            LEFT JOIN chats c ON m.chat_jid = c.jid
            WHERE m.sender IN ({jid_placeholders}) OR m.chat_jid IN ({jid_placeholders})
            ORDER BY m.timestamp DESC
            LIMIT 1
        """, (*jids, *jids))

        msg_data = cursor.fetchone()

        if not msg_data:
            return None

        message = Message(
            timestamp=datetime.fromisoformat(msg_data[0]),
            sender=msg_data[1],
            chat_name=_fix_chat_name(msg_data[5], msg_data[2], jid_map, contact_names),
            content=msg_data[3],
            is_from_me=msg_data[4],
            chat_jid=msg_data[5],
            id=msg_data[6],
            media_type=msg_data[7]
        )

        return format_message(message)

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        return None
    finally:
        if 'conn' in locals():
            conn.close()


def get_chat(chat_jid: str, include_last_message: bool = True, instance: Optional[str] = None) -> Optional[Chat]:
    """Get chat metadata by JID."""
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        jids = _expand_jid(chat_jid, jid_map)
        jid_placeholders = ','.join('?' * len(jids))

        sql = f"""
            SELECT
                c.jid,
                c.name,
                c.last_message_time,
                m.content as last_message,
                m.sender as last_sender,
                m.is_from_me as last_is_from_me
            FROM chats c
        """

        if include_last_message:
            sql += """
                LEFT JOIN messages m ON c.jid = m.chat_jid
                AND c.last_message_time = m.timestamp
            """

        sql += f" WHERE c.jid IN ({jid_placeholders})"
        sql += " ORDER BY c.last_message_time DESC LIMIT 1"

        cursor.execute(sql, tuple(jids))
        chat_data = cursor.fetchone()

        if not chat_data:
            return None

        return Chat(
            jid=chat_data[0],
            name=_fix_chat_name(chat_data[0], chat_data[1], jid_map, contact_names),
            last_message_time=datetime.fromisoformat(chat_data[2]) if chat_data[2] else None,
            last_message=chat_data[3],
            last_sender=chat_data[4],
            last_is_from_me=chat_data[5]
        )

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        return None
    finally:
        if 'conn' in locals():
            conn.close()


def get_direct_chat_by_contact(sender_phone_number: str, instance: Optional[str] = None) -> Optional[Chat]:
    """Get chat metadata by sender phone number."""
    db_path, _ = _resolve_instance(instance)
    jid_map = _build_jid_map(db_path)
    contact_names = _build_contact_names(db_path)
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        phone_jid = f"{sender_phone_number}@s.whatsapp.net"
        jids = _expand_jid(phone_jid, jid_map)
        jid_placeholders = ','.join('?' * len(jids))

        cursor.execute(f"""
            SELECT
                c.jid,
                c.name,
                c.last_message_time,
                m.content as last_message,
                m.sender as last_sender,
                m.is_from_me as last_is_from_me
            FROM chats c
            LEFT JOIN messages m ON c.jid = m.chat_jid
                AND c.last_message_time = m.timestamp
            WHERE (c.jid IN ({jid_placeholders}) OR c.jid LIKE ?)
                AND c.jid NOT LIKE '%@g.us'
            ORDER BY c.last_message_time DESC
            LIMIT 1
        """, (*jids, f"%{sender_phone_number}%"))

        chat_data = cursor.fetchone()

        if not chat_data:
            return None

        return Chat(
            jid=chat_data[0],
            name=_fix_chat_name(chat_data[0], chat_data[1], jid_map, contact_names),
            last_message_time=datetime.fromisoformat(chat_data[2]) if chat_data[2] else None,
            last_message=chat_data[3],
            last_sender=chat_data[4],
            last_is_from_me=chat_data[5]
        )

    except sqlite3.Error as e:
        print(f"Database error: {e}")
        return None
    finally:
        if 'conn' in locals():
            conn.close()

def send_message(recipient: str, message: str, instance: Optional[str] = None) -> Tuple[bool, str]:
    _, api_url = _resolve_instance(instance)
    try:
        if not recipient:
            return False, "Recipient must be provided"

        url = f"{api_url}/send"
        payload = {
            "recipient": recipient,
            "message": message,
        }

        response = requests.post(url, json=payload)

        if response.status_code == 200:
            result = response.json()
            return result.get("success", False), result.get("message", "Unknown response")
        else:
            return False, f"Error: HTTP {response.status_code} - {response.text}"

    except requests.RequestException as e:
        return False, f"Request error: {str(e)}"
    except json.JSONDecodeError:
        return False, f"Error parsing response: {response.text}"
    except Exception as e:
        return False, f"Unexpected error: {str(e)}"

def send_file(recipient: str, media_path: str, instance: Optional[str] = None) -> Tuple[bool, str]:
    _, api_url = _resolve_instance(instance)
    try:
        if not recipient:
            return False, "Recipient must be provided"

        if not media_path:
            return False, "Media path must be provided"

        if not os.path.isfile(media_path):
            return False, f"Media file not found: {media_path}"

        url = f"{api_url}/send"
        payload = {
            "recipient": recipient,
            "media_path": media_path
        }

        response = requests.post(url, json=payload)

        if response.status_code == 200:
            result = response.json()
            return result.get("success", False), result.get("message", "Unknown response")
        else:
            return False, f"Error: HTTP {response.status_code} - {response.text}"

    except requests.RequestException as e:
        return False, f"Request error: {str(e)}"
    except json.JSONDecodeError:
        return False, f"Error parsing response: {response.text}"
    except Exception as e:
        return False, f"Unexpected error: {str(e)}"

def send_audio_message(recipient: str, media_path: str, instance: Optional[str] = None) -> Tuple[bool, str]:
    _, api_url = _resolve_instance(instance)
    try:
        if not recipient:
            return False, "Recipient must be provided"

        if not media_path:
            return False, "Media path must be provided"

        if not os.path.isfile(media_path):
            return False, f"Media file not found: {media_path}"

        if not media_path.endswith(".ogg"):
            try:
                media_path = audio.convert_to_opus_ogg_temp(media_path)
            except Exception as e:
                return False, f"Error converting file to opus ogg. You likely need to install ffmpeg: {str(e)}"

        url = f"{api_url}/send"
        payload = {
            "recipient": recipient,
            "media_path": media_path
        }

        response = requests.post(url, json=payload)

        if response.status_code == 200:
            result = response.json()
            return result.get("success", False), result.get("message", "Unknown response")
        else:
            return False, f"Error: HTTP {response.status_code} - {response.text}"

    except requests.RequestException as e:
        return False, f"Request error: {str(e)}"
    except json.JSONDecodeError:
        return False, f"Error parsing response: {response.text}"
    except Exception as e:
        return False, f"Unexpected error: {str(e)}"

def download_media(message_id: str, chat_jid: str, instance: Optional[str] = None) -> Optional[str]:
    """Download media from a message and return the local file path.

    Args:
        message_id: The ID of the message containing the media
        chat_jid: The JID of the chat containing the message
        instance: WhatsApp instance to use (default None)

    Returns:
        The local file path if download was successful, None otherwise
    """
    _, api_url = _resolve_instance(instance)
    try:
        url = f"{api_url}/download"
        payload = {
            "message_id": message_id,
            "chat_jid": chat_jid
        }

        response = requests.post(url, json=payload)

        if response.status_code == 200:
            result = response.json()
            if result.get("success", False):
                path = result.get("path")
                print(f"Media downloaded successfully: {path}")
                return path
            else:
                print(f"Download failed: {result.get('message', 'Unknown error')}")
                return None
        else:
            print(f"Error: HTTP {response.status_code} - {response.text}")
            return None

    except requests.RequestException as e:
        print(f"Request error: {str(e)}")
        return None
    except json.JSONDecodeError:
        print(f"Error parsing response: {response.text}")
        return None
    except Exception as e:
        print(f"Unexpected error: {str(e)}")
        return None

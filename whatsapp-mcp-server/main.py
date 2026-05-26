from typing import List, Dict, Any, Optional
from mcp.server.fastmcp import FastMCP
from whatsapp import (
    search_contacts as whatsapp_search_contacts,
    list_messages as whatsapp_list_messages,
    list_chats as whatsapp_list_chats,
    get_chat as whatsapp_get_chat,
    get_direct_chat_by_contact as whatsapp_get_direct_chat_by_contact,
    get_contact_chats as whatsapp_get_contact_chats,
    get_last_interaction as whatsapp_get_last_interaction,
    get_message_context as whatsapp_get_message_context,
    send_message as whatsapp_send_message,
    send_file as whatsapp_send_file,
    send_audio_message as whatsapp_audio_voice_message,
    download_media as whatsapp_download_media
)

# Initialize FastMCP server
mcp = FastMCP("whatsapp")

@mcp.tool()
def search_contacts(query: str, instance: str = "india") -> List[Dict[str, Any]]:
    """Search WhatsApp contacts by name or phone number.
    
    Args:
        query: Search term to match against contact names or phone numbers
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    """
    contacts = whatsapp_search_contacts(query, instance=instance)
    return contacts

@mcp.tool()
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
    instance: str = "india"
) -> List[Dict[str, Any]]:
    """Get WhatsApp messages matching specified criteria with optional context.
    
    Args:
        after: Optional ISO-8601 formatted string to only return messages after this date
        before: Optional ISO-8601 formatted string to only return messages before this date
        sender_phone_number: Optional phone number to filter messages by sender
        chat_jid: Optional chat JID to filter messages by chat
        query: Optional search term to filter messages by content
        limit: Maximum number of messages to return (default 20)
        page: Page number for pagination (default 0)
        include_context: Whether to include messages before and after matches (default True)
        context_before: Number of messages to include before each match (default 1)
        context_after: Number of messages to include after each match (default 1)
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    """
    messages = whatsapp_list_messages(
        after=after,
        before=before,
        sender_phone_number=sender_phone_number,
        chat_jid=chat_jid,
        query=query,
        limit=limit,
        page=page,
        include_context=include_context,
        context_before=context_before,
        context_after=context_after,
        instance=instance
    )
    return messages

@mcp.tool()
def list_chats(
    query: Optional[str] = None,
    limit: int = 20,
    page: int = 0,
    include_last_message: bool = True,
    sort_by: str = "last_active",
    instance: str = "india"
) -> List[Dict[str, Any]]:
    """Get WhatsApp chats matching specified criteria.
    
    Args:
        query: Optional search term to filter chats by name or JID
        limit: Maximum number of chats to return (default 20)
        page: Page number for pagination (default 0)
        include_last_message: Whether to include the last message in each chat (default True)
        sort_by: Field to sort results by, either "last_active" or "name" (default "last_active")
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    """
    chats = whatsapp_list_chats(
        query=query,
        limit=limit,
        page=page,
        include_last_message=include_last_message,
        sort_by=sort_by,
        instance=instance
    )
    return chats

@mcp.tool()
def get_chat(chat_jid: str, include_last_message: bool = True, instance: str = "india") -> Dict[str, Any]:
    """Get WhatsApp chat metadata by JID.
    
    Args:
        chat_jid: The JID of the chat to retrieve
        include_last_message: Whether to include the last message (default True)
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    """
    chat = whatsapp_get_chat(chat_jid, include_last_message, instance)
    return chat

@mcp.tool()
def get_direct_chat_by_contact(sender_phone_number: str, instance: str = "india") -> Dict[str, Any]:
    """Get WhatsApp chat metadata by sender phone number.
    
    Args:
        sender_phone_number: The phone number to search for
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    """
    chat = whatsapp_get_direct_chat_by_contact(sender_phone_number, instance)
    return chat

@mcp.tool()
def get_contact_chats(jid: str, limit: int = 20, page: int = 0, instance: str = "india") -> List[Dict[str, Any]]:
    """Get all WhatsApp chats involving the contact.
    
    Args:
        jid: The contact's JID to search for
        limit: Maximum number of chats to return (default 20)
        page: Page number for pagination (default 0)
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    """
    chats = whatsapp_get_contact_chats(jid, limit, page, instance)
    return chats

@mcp.tool()
def get_last_interaction(jid: str, instance: str = "india") -> str:
    """Get most recent WhatsApp message involving the contact.
    
    Args:
        jid: The JID of the contact to search for
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    """
    message = whatsapp_get_last_interaction(jid, instance)
    return message

@mcp.tool()
def get_message_context(
    message_id: str,
    before: int = 5,
    after: int = 5,
    instance: str = "india"
) -> Dict[str, Any]:
    """Get context around a specific WhatsApp message.
    
    Args:
        message_id: The ID of the message to get context for
        before: Number of messages to include before the target message (default 5)
        after: Number of messages to include after the target message (default 5)
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    """
    context = whatsapp_get_message_context(message_id, before, after, instance)
    return context

@mcp.tool()
def send_message(
    recipient: str,
    message: str,
    instance: str = "india"
) -> Dict[str, Any]:
    """Send a WhatsApp message to a person or group. For group chats use the JID.

    Args:
        recipient: The recipient - either a phone number with country code but no + or other symbols,
                 or a JID (e.g., "123456789@s.whatsapp.net" or a group JID like "123456789@g.us")
        message: The message text to send
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    
    Returns:
        A dictionary containing success status and a status message
    """
    # Validate input
    if not recipient:
        return {
            "success": False,
            "message": "Recipient must be provided"
        }
    
    # Call the whatsapp_send_message function with the unified recipient parameter
    success, status_message = whatsapp_send_message(recipient, message, instance)
    return {
        "success": success,
        "message": status_message
    }

@mcp.tool()
def send_file(recipient: str, media_path: str, instance: str = "india") -> Dict[str, Any]:
    """Send a file such as a picture, raw audio, video or document via WhatsApp to the specified recipient. For group messages use the JID.
    
    Args:
        recipient: The recipient - either a phone number with country code but no + or other symbols,
                 or a JID (e.g., "123456789@s.whatsapp.net" or a group JID like "123456789@g.us")
        media_path: The absolute path to the media file to send (image, video, document)
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    
    Returns:
        A dictionary containing success status and a status message
    """
    
    # Call the whatsapp_send_file function
    success, status_message = whatsapp_send_file(recipient, media_path, instance)
    return {
        "success": success,
        "message": status_message
    }

@mcp.tool()
def send_audio_message(recipient: str, media_path: str, instance: str = "india") -> Dict[str, Any]:
    """Send any audio file as a WhatsApp audio message to the specified recipient. For group messages use the JID. If it errors due to ffmpeg not being installed, use send_file instead.
    
    Args:
        recipient: The recipient - either a phone number with country code but no + or other symbols,
                 or a JID (e.g., "123456789@s.whatsapp.net" or a group JID like "123456789@g.us")
        media_path: The absolute path to the audio file to send (will be converted to Opus .ogg if it's not a .ogg file)
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    
    Returns:
        A dictionary containing success status and a status message
    """
    success, status_message = whatsapp_audio_voice_message(recipient, media_path, instance)
    return {
        "success": success,
        "message": status_message
    }

@mcp.tool()
def download_media(message_id: str, chat_jid: str, instance: str = "india") -> Dict[str, Any]:
    """Download media from a WhatsApp message and get the local file path.
    
    Args:
        message_id: The ID of the message containing the media
        chat_jid: The JID of the chat containing the message
        instance: WhatsApp instance to use — "india" or "sg" (default: "india")
    
    Returns:
        A dictionary containing success status, a status message, and the file path if successful
    """
    file_path = whatsapp_download_media(message_id, chat_jid, instance)
    
    if file_path:
        return {
            "success": True,
            "message": "Media downloaded successfully",
            "file_path": file_path
        }
    else:
        return {
            "success": False,
            "message": "Failed to download media"
        }


@mcp.tool()
def list_instances() -> List[Dict[str, Any]]:
    """List available WhatsApp instances and their configuration."""
    from whatsapp import INSTANCE_CONFIG
    result = []
    for inst_id, cfg in INSTANCE_CONFIG.items():
        result.append({
            "instance_id": inst_id,
            "label": cfg["label"],
            "api_url": cfg["api_url"],
            "db_path": cfg["db_path"],
        })
    return result


# ─────────────────────────────────────────────────────────────────────
# Identity-aware tools (per SPEC-MULTI-IDENTITY-CONNECTORS-001, Phase B-2).
#
# These wrap the existing instance-based tools with identity_id resolution +
# workspace boundary check + agent ownership audit. Use these from any agent
# (wi-pm, sevaa-coordinator, etc.) — pass your identity_id + workspace_id +
# your canonical agent name as `calling_agent`.
#
# Legacy instance-based tools above remain callable for backward compat.
# ─────────────────────────────────────────────────────────────────────

from identity import (
    resolve_to_instance,
    list_identities_for_workspace,
    IdentityError,
)


def _err(e: IdentityError) -> Dict[str, Any]:
    """Format IdentityError into a structured tool response."""
    return {"ok": False, "error_code": e.code, "error_message": str(e)}


@mcp.tool()
def wa_list_identities(workspace_id: str, include_inactive: bool = False) -> Dict[str, Any]:
    """List WhatsApp identities registered in connector_identities for a workspace.

    Args:
        workspace_id: Your workspace ("oclc" | "weinvest" | "sevaa")
        include_inactive: Include inactive/rotating identities (default False)

    Returns: { ok, identities: [{id, instance_name, label, phone_redacted, agent_owner, human_owner, status}] }
    """
    try:
        identities = list_identities_for_workspace(workspace_id, include_inactive)
        return {"ok": True, "identities": identities}
    except IdentityError as e:
        return _err(e)


@mcp.tool()
def wa_send_message(
    identity_id: str,
    workspace_id: str,
    recipient: str,
    message: str,
    calling_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """Send a WhatsApp message FROM a specific identity.

    Args:
        identity_id: Identity to send from (e.g. "bhaskar-singapore", "aarti-mobile")
        workspace_id: Your workspace ("oclc" | "weinvest" | "sevaa")
        recipient: Phone number or JID of recipient
        message: Message body
        calling_agent: Canonical agent name making the call (e.g. "wi-pm"). Used for
                       audit + ownership enforcement. Honor system at MCP layer;
                       Cockpit audit will catch lies.

    Returns: { ok, identity_id, instance, ...send result } or { ok: false, error_code, error_message }
    """
    try:
        instance = resolve_to_instance(identity_id, workspace_id, calling_agent)
    except IdentityError as e:
        return _err(e)
    success, status = whatsapp_send_message(recipient, message, instance=instance)
    return {
        "ok": success,
        "identity_id": identity_id,
        "instance": instance,
        "status": status,
    }


@mcp.tool()
def wa_send_file(
    identity_id: str,
    workspace_id: str,
    recipient: str,
    media_path: str,
    calling_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """Send a WhatsApp file/media FROM a specific identity."""
    try:
        instance = resolve_to_instance(identity_id, workspace_id, calling_agent)
    except IdentityError as e:
        return _err(e)
    result = whatsapp_send_file(recipient, media_path, instance=instance)
    return {"ok": True, "identity_id": identity_id, "instance": instance, "result": result}


@mcp.tool()
def wa_list_messages_for_identity(
    identity_id: str,
    workspace_id: str,
    after: Optional[str] = None,
    chat_jid: Optional[str] = None,
    limit: int = 20,
    calling_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """List WhatsApp messages received on a specific identity."""
    try:
        instance = resolve_to_instance(identity_id, workspace_id, calling_agent)
    except IdentityError as e:
        return _err(e)
    messages = whatsapp_list_messages(
        after=after,
        chat_jid=chat_jid,
        limit=limit,
        instance=instance,
    )
    return {
        "ok": True,
        "identity_id": identity_id,
        "instance": instance,
        "messages": messages,
    }


@mcp.tool()
def wa_list_chats_for_identity(
    identity_id: str,
    workspace_id: str,
    limit: int = 20,
    calling_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """List WhatsApp chats visible to a specific identity."""
    try:
        instance = resolve_to_instance(identity_id, workspace_id, calling_agent)
    except IdentityError as e:
        return _err(e)
    chats = whatsapp_list_chats(limit=limit, instance=instance)
    return {
        "ok": True,
        "identity_id": identity_id,
        "instance": instance,
        "chats": chats,
    }


if __name__ == "__main__":
    # Initialize and run the server
    mcp.run(transport='stdio')
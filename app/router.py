from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import Optional, List, Dict
from .session import create_session, get_session, update_session_state, delete_session, cleanup_sessions
from .database import create_db_and_tables, save_user
from slowapi import Limiter
from slowapi.util import get_remote_address
from dotenv import load_dotenv
import os
import re
import logging
from pathlib import Path

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

limiter = Limiter(key_func=get_remote_address)

# Robust .env loading
base_dir = Path(__file__).resolve().parent.parent
env_path = base_dir / ".env"
load_dotenv(dotenv_path=env_path)

logger.info(f"Looking for .env at: {env_path}")
logger.info(f".env exists: {env_path.exists()}")

# Initialize DB on startup
create_db_and_tables()

router = APIRouter()

class UserInput(BaseModel):
    name: Optional[str] = None
    session_id: Optional[str] = None
    message: Optional[str] = None # For button value or text
    payload: Optional[str] = None # specific action payload if needed

class BotResponse(BaseModel):
    session_id: str
    messages: List[str] # List of text bubbles
    buttons: List[Dict[str, str]] # List of {text: "Label", value: "payload"}
    input_type: str = "button" # 'text', 'button', 'tel'
    placeholder: Optional[str] = None

@router.post("/api/start", response_model=BotResponse)
@limiter.limit("10/minute")
async def start_chat(request: Request, user_input: UserInput):
    """
    Initializes chat. Expects user name in 'name' field if it's the very first step,
    or just starts the handshake.
    Actually, per requirements: Start -> Ask User Name.
    So this endpoint might just return the "Hi, what is your name?" prompt.
    """
    # Create a temporary session or just return the prompt
    # But we need a session to store the name later.
    # Let's say the client calls this to get the greeting.
    
    # We can just return the "Welcome" state without a session yet, 
    # and create session when they send the name.
    # OR create a pre-session.
    
    # Simplest: Return instructions to UI to show Name Input.
    return BotResponse(
        session_id="", 
        messages=["Hello! Welcome to ASKGEETAI. \nI am your virtual guide for Geeta University.", "May I know your name so I can address you properly?"],
        buttons=[],
        input_type="text"
    )

@router.post("/api/restart", response_model=BotResponse)
@limiter.limit("10/minute")
async def restart_chat(request: Request, user_input: UserInput):
    """
    Clears the current session and starts fresh.
    """
    session_id = user_input.session_id
    if session_id:
        delete_session(session_id)
    
    # Return the welcome message to restart
    return BotResponse(
        session_id="", 
        messages=["Hello! Welcome to ASKGEETAI. \nI am your virtual guide for Geeta University.", "May I know your name so I can address you properly?"],
        buttons=[],
        input_type="text"
    )

def handle_new_user(text: str) -> BotResponse:
    # Clean up old sessions periodically
    cleanup_sessions()
    
    session_id = create_session(text)
    update_session_state(session_id, "AWAITING_MOBILE")
    return BotResponse(
        session_id=session_id,
        messages=[f"Nice to meet you, {text}!", "Please enter your mobile number (with country code, e.g., +91...)."],
        buttons=[],
        input_type="tel",
        placeholder="+91..."
    )

def handle_awaiting_mobile(session, session_id: str, text: str) -> BotResponse:
    # Sanitize and format mobile number
    mobile = text.strip().replace(" ", "")
    
    # Check for valid structure using regex: Optional '+', followed by 10 to 15 digits
    if not re.match(r"^\+?[1-9]\d{9,14}$", mobile):
        return BotResponse(
            session_id=session_id,
            messages=["Please enter a valid mobile number with country code.", "Example: +919876543210"],
            buttons=[],
            input_type="tel",
            placeholder="+91..."
        )

    # If it's a 10-digit Indian number without +91, format it automatically
    if len(mobile) == 10 and mobile.isdigit():
        mobile = f"+91{mobile}"
    elif not mobile.startswith("+"):
        return BotResponse(
            session_id=session_id,
            messages=["Please include your country code (e.g., +91 for India).", "Example: +919876543210"],
            buttons=[],
            input_type="tel",
            placeholder="+91..."
        )

    # Save to DB and move to Main Menu directly
    save_user(session.get("name"), mobile)
    
    update_session_state(session_id, "main_menu")
    return BotResponse(
        session_id=session_id,
        messages=["Thanks for providing your number!", "How can I help you today?"],
        buttons=[
            {"text": "Explore Schools & Courses", "value": "flow_schools"},
            {"text": "Scholarships & Financial Aid", "value": "flow_scholarships"},
            {"text": "Campus & Facilities", "value": "flow_campus"},
            {"text": "Co-curricular & Student Activities", "value": "flow_cocurricular"},
            {"text": "Placements Overview", "value": "flow_placements"},
            {"text": "Contact University", "value": "flow_contact"},
            {"text": "Exit", "value": "exit"}
        ],
        input_type="button"
    )

@router.post("/api/message", response_model=BotResponse)
@limiter.limit("30/minute")
async def chat_message(request: Request, user_input: UserInput):
    session_id = user_input.session_id
    text = user_input.message
    
    # Check if this is the Name submission
    if not session_id and text:
        return handle_new_user(text)

    session = get_session(session_id)
    if not session:
        return BotResponse(
            session_id="", 
            messages=["Session expired. Please restart."], 
            buttons=[{"text": "Restart", "value": "restart"}], 
            input_type="button"
        )

    state = session.get("state")
    
    if state == "AWAITING_MOBILE":
        return handle_awaiting_mobile(session, session_id, text)

    # Dispatch logic based on payload/message
    logger.info(f"calling process_flow with text: {text}")
    response = await process_flow(session, text)
    logger.info("process_flow returned successfully")
    return response

# Placeholder for the dispatcher
from .flows import manager

async def process_flow(session, user_choice):
    # This function will eventually call specific flow handlers
    response = manager.handle_request(session, user_choice)
    # Ensure session_id is in the response
    if 'session_id' not in response:
        response['session_id'] = session.get('id', '')
    return response

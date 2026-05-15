import os
from dotenv import load_dotenv
load_dotenv()

from langchain_openai import ChatOpenAI
from langchain_core.tools import tool
from database import SessionLocal
import models
from datetime import datetime,timedelta
import dateparser

# Initialize the LLM
llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)

@tool
def check_availability(date_str: str = None, search_nearest: bool = False, user_id: int = None):
    """
    Check if there are open slots for a specific date (natural language or YYYY-MM-DD).
    If search_nearest=True, start from today and look forward up to 30 days for the nearest available date.
    If no slots are found, offer to add the user to the waitlist.
    """
    db = SessionLocal()
    try:
        if search_nearest:
            today = datetime.today().date()
            for offset in range(0, 30):  # look ahead 30 days
                target_date = today + timedelta(days=offset)
                start_dt = datetime.combine(target_date, datetime.min.time())
                end_dt = datetime.combine(target_date, datetime.max.time())

                slots = db.query(models.Availability).filter(
                    models.Availability.start_time >= start_dt,
                    models.Availability.start_time <= end_dt,
                    models.Availability.is_booked == False
                ).all()

                if slots:
                    results = [f"{s.start_time.strftime('%H:%M')} (Slot ID {s.id})" for s in slots]
                    return (
                        f"The nearest available date is {target_date}:\n- " + "\n- ".join(results) +
                        "\n\nTo book a slot, please reply with:\n"
                        "- Your User ID\n"
                        "- The date\n"
                        "- The time you want to book"
                    )

            # No slots found in 30 days → offer waitlist
            return (
                "No available slots found in the next 30 days.\n\n"
                "Would you like to join the waitlist? If so, please provide:\n"
                "- Your User ID\n"
                "- Your preferred date\n\n"
                "We will notify you via WhatsApp when a slot becomes available."
            )

        # Normal single-date check
        parsed_date = dateparser.parse(date_str)
        if not parsed_date:
            return f"Sorry, I couldn't understand the date: {date_str}"

        target_date = parsed_date.date()
        start_dt = datetime.combine(target_date, datetime.min.time())
        end_dt = datetime.combine(target_date, datetime.max.time())

        slots = db.query(models.Availability).filter(
            models.Availability.start_time >= start_dt,
            models.Availability.start_time <= end_dt,
            models.Availability.is_booked == False
        ).all()

        if not slots:
            return (
                f"No slots available for {target_date}.\n\n"
                "Would you like to join the waitlist? If so, please provide:\n"
                "- Your User ID\n"
                "- Your preferred date\n\n"
                "We will notify you via WhatsApp when a slot becomes available."
            )

        results = [f"{s.start_time.strftime('%H:%M')} (Slot ID {s.id})" for s in slots]
        return (
            f"Available slots on {target_date}:\n- " + "\n- ".join(results) +
            "\n\nTo book a slot, please reply with:\n"
            "- Your User ID\n"
            "- The date\n"
            "- The time you want to book"
        )
    finally:
        db.close()



@tool
def book_slot_by_time(date_str: str, time_str: str, user_id: int):
    """Book a slot by date and time for a specific user (stores in bookings + marks availability)."""
    db = SessionLocal()
    try:
        # Parse natural language date
        parsed_date = dateparser.parse(date_str)
        if not parsed_date:
            return f"Sorry, I couldn't understand the date: {date_str}"
        target_date = parsed_date.date()

        # Parse time string
        parsed_time = dateparser.parse(time_str)
        if not parsed_time:
            return f"Sorry, I couldn't understand the time: {time_str}"
        target_time = parsed_time.time()

        start_dt = datetime.combine(target_date, target_time)

        # Find the slot
        slot = db.query(models.Availability).filter(models.Availability.start_time == start_dt).first()
        if not slot:
            return f"No slot found at {target_date} {target_time.strftime('%H:%M')}."
        if slot.is_booked:
            return f"Slot at {target_date} {target_time.strftime('%H:%M')} is already booked."

        # Mark slot as booked
        slot.is_booked = True

        # Insert booking record
        new_booking = models.Booking(
            user_id=user_id,
            slot_id=slot.id,
            status=models.BookingStatus.confirmed
        )
        db.add(new_booking)

        db.commit()
        return f"Slot on {target_date} at {target_time.strftime('%H:%M')} has been successfully booked for user {user_id}."
    finally:
        db.close()

@tool
def add_to_waitlist(user_id: int, preferred_date_str: str):
    """
    Add a user to the waitlist for a preferred date.
    Stores user_id, preferred_date, and created_at timestamp.
    """
    db = SessionLocal()
    try:
        # Parse preferred date
        parsed_date = dateparser.parse(preferred_date_str)
        if not parsed_date:
            return f"Sorry, I couldn't understand the date: {preferred_date_str}"

        # Check if user exists
        user = db.query(models.User).filter(models.User.id == user_id).first()
        if not user:
            return f"User ID {user_id} does not exist. Please register first."

        # Insert into waitlist
        new_waitlist_entry = models.Waitlist(
            user_id=user_id,
            preferred_date=parsed_date,
            created_at=datetime.utcnow()
        )
        db.add(new_waitlist_entry)
        db.commit()

        return (
            f"User {user_id} has been added to the waitlist for {parsed_date.date()}.\n"
            "You will be notified via WhatsApp when a slot becomes available."
        )
    finally:
        db.close()

@tool
def save_conversation(user_id: int, user_message: str, agent_reply: str):
    """
    Save a conversation message and agent reply into the conversation table.
    """
    db = SessionLocal()
    try:
        # Find existing conversation for user
        convo = db.query(models.Conversation).filter(models.Conversation.user_id == user_id).first()

        if not convo:
            # Create new conversation record if none exists
            convo = models.Conversation(
                user_id=user_id,
                message_history=[]
            )
            db.add(convo)

        # Append new message + reply
        convo.message_history.append({
            "user_message": user_message,
            "agent_reply": agent_reply,
            "timestamp": datetime.utcnow().isoformat()
        })
        convo.last_updated = datetime.utcnow()

        db.commit()
        return f"Conversation updated for user {user_id}."
    finally:
        db.close()

# List of tools for the agent
tools = [check_availability, book_slot_by_time, add_to_waitlist, save_conversation]

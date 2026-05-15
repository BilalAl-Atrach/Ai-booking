import os
from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from datetime import datetime
import models
from database import engine, get_db
from pydantic import BaseModel
from langchain.agents import create_openai_tools_agent, AgentExecutor
from langchain.prompts import ChatPromptTemplate
from agent import llm, tools
from auth import router as auth_router, get_current_user
from scheduler import start_scheduler
from utils.telegram_bot import notify_admin, start_slot_listener
from dependencies import get_current_admin
models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="AI Booking System")
app.include_router(auth_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://booking-frontend-zeta-three.vercel.app",
        "https://booking-frontend-zeta-three.vercel.app",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class BookRequest(BaseModel):
    slot_id: int

# Prompt template with required variables
prompt = ChatPromptTemplate.from_messages([
    ("system", "You are an AI booking assistant. Continue the conversation naturally, considering the past history."),
    ("user", "{input}"),
    ("assistant", "{agent_scratchpad}")
])

# Agent setup
agent = create_openai_tools_agent(llm, tools, prompt)
agent_brain = AgentExecutor(agent=agent, tools=tools, verbose=True)

@app.on_event("startup")
def startup_event():
    # ✅ Start the Smart Re-engagement scheduler
    start_scheduler()
    start_slot_listener()


@app.get("/")
def read_root():
    return {"status": "System is running"}

@app.get("/slots/available")
def get_available_slots(db: Session = Depends(get_db)):
    return db.query(models.Availability).filter(models.Availability.is_booked == False).all()

@app.post("/book")
def book_slot(
    request: BookRequest, 
    authorization: str = Header(None),
    db: Session = Depends(get_db)
):
    """
    ✅ Protected booking endpoint - requires authentication
    Authorization header: "Bearer {token}"
    """
    # 1. Validate user is authenticated
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated. Please login to book a slot.")
    
    token = authorization.split(" ")[1]
    
    # 2. Get current user from token
    try:
        current_user = get_current_user(token=token, db=db)
    except HTTPException as e:
        raise HTTPException(status_code=401, detail="Invalid or expired token. Please login again.")
    
    # 3. Find the slot
    slot = db.query(models.Availability).filter(models.Availability.id == request.slot_id).first()
    if not slot:
        raise HTTPException(status_code=404, detail="Slot not found")
    if slot.is_booked:
        raise HTTPException(status_code=400, detail="Slot already booked")

    # 4. Mark slot as booked
    slot.is_booked = True

    # 5. Insert booking record
    booking = models.Booking(user_id=current_user.id, slot_id=request.slot_id, status="confirmed")
    db.add(booking)

    # 6. Update user's last_booking timestamp
    current_user.last_booking = datetime.utcnow()

    # 7. Commit changes
    db.commit()
    db.refresh(slot)
    db.refresh(booking)

    # 8. Notify admin via Telegram
    notify_admin(f"New booking: User {current_user.id} ({current_user.name}) booked slot {request.slot_id}")

    return {
        "status": booking.status,
        "slot_id": request.slot_id,
        "user_id": current_user.id,
        "booking_id": booking.id,
        "message": "Slot reserved successfully!"
    }

@app.get("/slots/booked")
def get_booked_slots(db: Session = Depends(get_db)):
    """Get all booked slots with customer details"""
    bookings = db.query(
        models.Availability,
        models.User.id,
        models.User.name
    ).join(
        models.Booking, models.Booking.slot_id == models.Availability.id
    ).join(
        models.User, models.User.id == models.Booking.user_id
    ).filter(
        models.Availability.is_booked == True
    ).all()
    
    result = []
    for availability, user_id, user_name in bookings:
        result.append({
            "id": availability.id,
            "start_time": availability.start_time,
            "end_time": availability.end_time,
            "is_booked": availability.is_booked,
            "customer_id": user_id,
            "customer_name": user_name
        })
    
    return result

@app.get("/admin/waitlist")
def get_waitlist(
    db: Session = Depends(get_db),
    current_admin = Depends(get_current_admin),
):
    return db.query(models.Waitlist).all()

class ChatRequest(BaseModel):
    message: str
    user_id: int
from pydantic import BaseModel
from datetime import datetime
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session
import models
from database import get_db

class ChatRequest(BaseModel):
    message: str
    user_id: int | None  # allow None so we can check

@app.post("/chat")
async def chat_with_ai(request: ChatRequest, db: Session = Depends(get_db)):
    # 🚫 Block guests
    if not request.user_id:
        raise HTTPException(status_code=401, detail="Login required")

    try:
        # 1. Find or create conversation
        convo = db.query(models.Conversation).filter(
            models.Conversation.user_id == request.user_id
        ).first()

        if not convo:
            convo = models.Conversation(
                user_id=request.user_id,
                message_history=[],
                last_updated=datetime.utcnow()
            )
            db.add(convo)
            db.commit()
            db.refresh(convo)

        # 2. Build context from history
        history = convo.message_history or []
        context_messages = []
        for entry in history:
            context_messages.append(("user", entry["user_message"]))
            context_messages.append(("assistant", entry["agent_reply"]))

        # 3. Add new user message
        context_messages.append(("user", request.message))

        # 4. Pass full history into LangChain
        response = agent_brain.invoke({
            "input": request.message,
            "history": context_messages
        })
        reply_text = response["output"]

        # 5. Append new exchange
        history.append({
            "user_message": request.message,
            "agent_reply": reply_text,
            "timestamp": datetime.utcnow().isoformat()
        })
        convo.message_history = history
        convo.last_updated = datetime.utcnow()

        db.commit()
        db.refresh(convo)

        return {
            "reply": reply_text,
            "conversation_id": convo.id,
            "history": convo.message_history
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/conversations/{user_id}")
def get_conversation(user_id: int, db: Session = Depends(get_db)):
    convo = db.query(models.Conversation).filter(models.Conversation.user_id == user_id).first()
    if not convo:
        return {"message_history": []}
    return {"message_history": convo.message_history}

@app.get("/admin/dashboard")
def admin_dashboard(current_admin = Depends(get_current_admin)):
    return {"message": f"Welcome Admin {current_admin.username}"}


class SlotRequest(BaseModel):
    date: str
    start_time: str
    end_time: str


@app.post("/admin/slots")
def create_slot(
    request: SlotRequest,
    db: Session = Depends(get_db),
    current_admin = Depends(get_current_admin),
):
    """Create a new available slot"""
    try:
        from datetime import datetime
        # Parse date and times
        date_obj = datetime.strptime(request.date, "%Y-%m-%d").date()
        start_time = datetime.strptime(request.start_time, "%H:%M").time()
        end_time = datetime.strptime(request.end_time, "%H:%M").time()
        
        # Combine date and time
        start_dt = datetime.combine(date_obj, start_time)
        end_dt = datetime.combine(date_obj, end_time)
        
        # Create new availability slot
        new_slot = models.Availability(
            start_time=start_dt,
            end_time=end_dt,
            is_booked=False
        )
        db.add(new_slot)
        db.commit()
        db.refresh(new_slot)
        
        return {"id": new_slot.id, "message": "Slot created successfully"}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/admin/slots/{slot_id}")
def delete_slot(
    slot_id: int,
    db: Session = Depends(get_db),
    current_admin = Depends(get_current_admin),
):
    """Delete an available slot"""
    slot = db.query(models.Availability).filter(models.Availability.id == slot_id).first()
    
    if not slot:
        raise HTTPException(status_code=404, detail="Slot not found")
    
    if slot.is_booked:
        raise HTTPException(status_code=400, detail="Cannot delete a booked slot")
    
    db.delete(slot)
    db.commit()
    
    return {"message": "Slot deleted successfully"}

from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Boolean, JSON, Enum, TIMESTAMP
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
import datetime
import enum

Base = declarative_base()
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String)
    phone_number = Column(String, unique=True, index=True)
    username = Column(String, unique=True, index=True)  
    password = Column(String)  
    last_booking = Column(TIMESTAMP, nullable=True)  # ✅ new column                         
    role = Column(String, default="user")

class Availability(Base):
    __tablename__ = "availability"
    id = Column(Integer, primary_key=True, index=True)
    start_time = Column(DateTime)
    end_time = Column(DateTime)
    is_booked = Column(Boolean, default=False)

# Define booking status enum
class BookingStatus(enum.Enum):
    confirmed = "confirmed"
    cancelled = "cancelled"

class Booking(Base):
    __tablename__ = "bookings"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    slot_id = Column(Integer, ForeignKey("availability.id"))
    status = Column(Enum(BookingStatus), default=BookingStatus.confirmed)

    user = relationship("User", backref="bookings")
    slot = relationship("Availability", backref="bookings")

class Waitlist(Base):
    __tablename__ = "waitlist"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    preferred_date = Column(DateTime)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))

    message_history = Column(JSON) 
    last_updated = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User")

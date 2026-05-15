from apscheduler.schedulers.background import BackgroundScheduler
from database import SessionLocal
from services.reengagement import reengage_users

scheduler = None


def start_scheduler():
    global scheduler
    if scheduler and scheduler.running:
        return scheduler

    scheduler = BackgroundScheduler()

    def job():
        db = SessionLocal()
        try:
            reengage_users(db)
        finally:
            db.close()

    scheduler.add_job(job, "cron", hour=2)  # runs daily at 2 AM
    scheduler.start()
    return scheduler

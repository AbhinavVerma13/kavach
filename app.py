import os
import json
import sqlite3
from datetime import datetime
from typing import List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

app = FastAPI(title="Kavach NGO API", description="Backend APIs for Kavach NGO Platform")

DB_FILE = "kavach.db"

# Pydantic schemas for data validation
class DonationCreate(BaseModel):
    donor_email: str
    phone: str
    pan_card: str
    amount: float
    currency: str = "Indian Rupee"
    status: str = "Success"

class HelpRequestCreate(BaseModel):
    requester_name: str
    contact: str
    location: str
    assistance_type: str

class VolunteerCreate(BaseModel):
    name: str
    email: str
    phone: str
    role: str
    message: str = ""

# Database helper functions
def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS donations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        donor_email TEXT NOT NULL,
        phone TEXT NOT NULL,
        pan_card TEXT NOT NULL,
        amount REAL NOT NULL,
        currency TEXT NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS help_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        requester_name TEXT NOT NULL,
        contact TEXT NOT NULL,
        location TEXT NOT NULL,
        assistance_type TEXT NOT NULL,
        live_status TEXT DEFAULT 'Pending',
        created_at TEXT NOT NULL
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS volunteers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT NOT NULL,
        phone TEXT NOT NULL,
        role TEXT NOT NULL,
        message TEXT,
        created_at TEXT NOT NULL
    )
    """)
    conn.commit()
    conn.close()

# Initialize Database on Startup
init_db()

# WebSocket Manager to handle real-time notifications
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        print(f"WebSocket client connected. Active: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        print(f"WebSocket client disconnected. Active: {len(self.active_connections)}")

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception as e:
                print(f"Error broadcasting message to client: {e}")

manager = ConnectionManager()

# WebSocket Endpoint
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            # We don't expect client messages here, but keep connection alive
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)

# REST API Endpoints

@app.post("/api/donations")
async def create_donation(donation: DonationCreate):
    try:
        conn = get_db()
        cursor = conn.cursor()
        created_at = datetime.now().isoformat()
        cursor.execute(
            "INSERT INTO donations (donor_email, phone, pan_card, amount, currency, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (donation.donor_email, donation.phone, donation.pan_card, donation.amount, donation.currency, donation.status, created_at)
        )
        conn.commit()
        donation_id = cursor.lastrowid
        conn.close()
        return {"success": True, "id": donation_id, "message": "Donation recorded successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/donations")
async def get_donations():
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM donations ORDER BY id DESC")
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/help_requests")
async def create_help_request(req: HelpRequestCreate):
    try:
        conn = get_db()
        cursor = conn.cursor()
        created_at = datetime.now().isoformat()
        cursor.execute(
            "INSERT INTO help_requests (requester_name, contact, location, assistance_type, live_status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (req.requester_name, req.contact, req.location, req.assistance_type, "Pending", created_at)
        )
        conn.commit()
        req_id = cursor.lastrowid
        conn.close()
        
        # Build WebSocket notification payload
        notification = {
            "event": "new_help_request",
            "data": {
                "id": req_id,
                "requester_name": req.requester_name,
                "contact": req.contact,
                "location": req.location,
                "assistance_type": req.assistance_type,
                "live_status": "Pending",
                "created_at": created_at
            }
        }
        # Broadcast to all websocket connections (Admin dashboard)
        await manager.broadcast(notification)
        
        return {"success": True, "id": req_id, "message": "Help request submitted and broadcasted"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/help_requests")
async def get_help_requests():
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM help_requests ORDER BY id DESC")
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/volunteers")
async def create_volunteer(vol: VolunteerCreate):
    try:
        conn = get_db()
        cursor = conn.cursor()
        created_at = datetime.now().isoformat()
        cursor.execute(
            "INSERT INTO volunteers (name, email, phone, role, message, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (vol.name, vol.email, vol.phone, vol.role, vol.message, created_at)
        )
        conn.commit()
        vol_id = cursor.lastrowid
        conn.close()
        return {"success": True, "id": vol_id, "message": "Volunteer registered successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/volunteers")
async def get_volunteers():
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM volunteers ORDER BY id DESC")
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# Update Help Request Status (Admin action)
@app.post("/api/help_requests/{request_id}/status")
async def update_status(request_id: int, payload: dict):
    new_status = payload.get("status")
    if not new_status:
        raise HTTPException(status_code=400, detail="Missing status in payload")
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE help_requests SET live_status = ? WHERE id = ?",
            (new_status, request_id)
        )
        conn.commit()
        conn.close()
        return {"success": True, "message": f"Request {request_id} updated to {new_status}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# Setup Static Files serving
os.makedirs("static", exist_ok=True)

@app.get("/")
async def read_index():
    return FileResponse("static/index.html")

@app.get("/admin")
async def read_admin():
    return FileResponse("static/admin.html")

# Fallback for mounting static directory
app.mount("/static", StaticFiles(directory="static"), name="static")

if __name__ == "__main__":
    import uvicorn
    # Starting server
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)

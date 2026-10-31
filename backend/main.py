from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from datetime import datetime
import ollama

from database import InventoryItem, SessionLocal, Truck, get_db, init_db

# Create tables and seed initial data on first run.
init_db()

app = FastAPI(title="NexusOS Engine")

# Enable CORS for local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATUSES = {"ENROUTE", "LOADING", "DELIVERED", "DELAYED"}

# Audit trail: most recent 100 actions (oldest evicted first). In-memory for now.
audit_logs = []


def log_action(action_type, entity_id, details_dict):
    """Append an audit entry, keeping only the last 100."""
    audit_logs.append({
        "timestamp": datetime.now().isoformat(),
        "action": action_type,
        "id": entity_id,
        "data": details_dict,
    })
    if len(audit_logs) > 100:
        audit_logs.pop(0)


def truck_to_dict(truck: Truck) -> dict:
    """Serialize a Truck row to the frontend contract (driver -> driver, JSON cargo_list)."""
    return {
        "id": truck.id,
        "driver": truck.driver_name,
        "status": truck.status,
        "location": truck.location,
        "eta_minutes": truck.eta_minutes,
        "cargo_weight_lbs": truck.cargo_weight_lbs,
        "health_score": truck.health_score,
        "cargo_list": truck.cargo_list or [],
        "delayed_since": truck.delayed_since,
    }


@app.get("/api/status")
async def health_check():
    return {"status": "online", "engine": "ollama-qwen"}


@app.get("/api/trucks")
async def read_trucks(search: str | None = None, db: Session = Depends(get_db)):
    """Returns the fleet, optionally filtered by ?search= (id, driver, location)."""
    query = db.query(Truck)
    if search:
        needle = search.lower()
        query = query.filter(
            or_(
                func.lower(Truck.id).contains(needle),
                func.lower(Truck.driver_name).contains(needle),
                func.lower(Truck.location).contains(needle),
            )
        )
    trucks = query.order_by(Truck.id).all()
    return [truck_to_dict(truck) for truck in trucks]


class StatusUpdate(BaseModel):
    """Request body for updating a truck's status."""
    status: str

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in STATUSES:
            raise ValueError("A valid truck status is required.")
        return normalized


@app.patch("/api/trucks/{truck_id}/status")
async def update_truck_status(truck_id: str, body: StatusUpdate, db: Session = Depends(get_db)):
    """Update a truck's status. Transitioning to DELIVERED decrements inventory (persisted)."""
    truck = db.query(Truck).filter(Truck.id == truck_id).first()
    if truck is None:
        raise HTTPException(status_code=404, detail="Truck not found.")

    previous_status = truck.status
    truck.status = body.status
    log_action("TRUCK_STATUS_CHANGE", truck_id, {"old": previous_status, "new": body.status})

    # Track delay duration so the AI insight engine can flag stale delays.
    if body.status == "DELAYED" and previous_status != "DELAYED":
        truck.delayed_since = datetime.now().isoformat()
    elif previous_status == "DELAYED" and body.status != "DELAYED":
        truck.delayed_since = None

    inventory_changes = []
    if body.status == "DELIVERED" and previous_status != "DELIVERED":
        truck.eta_minutes = 0
        for cargo_item in truck.cargo_list or []:
            sku = cargo_item.get("sku")
            quantity = int(cargo_item.get("quantity", 0) or 0)
            if not sku or quantity <= 0:
                continue
            item = db.query(InventoryItem).filter(InventoryItem.sku == sku).first()
            if item is None:
                continue
            decremented = min(quantity, item.quantity)
            item.quantity -= decremented
            inventory_changes.append({
                "sku": sku,
                "name": item.name,
                "decremented": decremented,
                "remaining": item.quantity,
            })
            log_action("INVENTORY_DECREMENT", sku, {"amount": decremented, "reason": "delivery"})

    # Single commit: status change + inventory deductions are atomic.
    db.commit()
    db.refresh(truck)
    return {"updated_truck": truck_to_dict(truck), "inventory_changes": inventory_changes}


@app.get("/api/inventory")
async def read_inventory(search: str | None = None, db: Session = Depends(get_db)):
    """Returns inventory levels, optionally filtered by ?search= (sku, name)."""
    query = db.query(InventoryItem)
    if search:
        needle = search.lower()
        query = query.filter(
            or_(
                func.lower(InventoryItem.sku).contains(needle),
                func.lower(InventoryItem.name).contains(needle),
            )
        )
    items = query.order_by(InventoryItem.sku).all()
    return [{"sku": item.sku, "name": item.name, "quantity": item.quantity} for item in items]


@app.get("/api/logs")
async def read_audit_logs():
    """Returns the audit trail, newest first."""
    return sorted(audit_logs, key=lambda entry: entry["timestamp"], reverse=True)


@app.get("/api/ai-insight")
async def get_ai_insight(db: Session = Depends(get_db)):
    """Rule-based AI insight summarising stock and fleet risks."""
    items = db.query(InventoryItem).all()
    trucks = db.query(Truck).all()

    low_stock = [
        {"sku": item.sku, "name": item.name, "quantity": item.quantity}
        for item in items
        if item.quantity < 20
    ]
    stale_delayed = [
        truck for truck in trucks
        if truck.status == "DELAYED"
        and truck.delayed_since
        and (datetime.now() - datetime.fromisoformat(truck.delayed_since)).total_seconds() > 2 * 3600
    ]

    alerts = []
    for item in low_stock:
        alerts.append(f"⚠️ Critical Alert: {item['sku']} is low ({item['quantity']} units).")
    for truck in stale_delayed:
        alerts.append(f"{truck.id} is delayed at {truck.location}.")

    insight_text = " ".join(alerts)
    if low_stock:
        insight_text += " Recommend restocking affected SKUs."
    if stale_delayed:
        insight_text += " Recommend expediting delayed routes."
    if not insight_text:
        insight_text = "✅ All systems nominal: stock levels healthy and no delayed trucks."

    if low_stock:
        severity = "high"
    elif stale_delayed:
        severity = "medium"
    else:
        severity = "low"

    total_trucks = len(trucks)
    avg_health = (
        round(sum(truck.health_score for truck in trucks) / total_trucks, 1)
        if total_trucks
        else 0
    )
    total_units = sum(item.quantity for item in items)
    healthy_skus = sum(1 for item in items if item.quantity >= 20)

    return {
        "insight_text": insight_text,
        "severity": severity,
        "details": {
            "critical_items": low_stock,
            "delayed_trucks": [
                {
                    "id": truck.id,
                    "location": truck.location,
                    "delayed_hours": round(
                        (datetime.now() - datetime.fromisoformat(truck.delayed_since)).total_seconds() / 3600,
                        1,
                    ) if truck.delayed_since else 0.0,
                }
                for truck in trucks
                if truck.status == "DELAYED"
            ],
            "fleet_health": {
                "avg_health_score": avg_health,
                "total_trucks": total_trucks,
                "active_trucks": sum(
                    1 for truck in trucks if truck.status in {"ENROUTE", "LOADING"}
                ),
                "delayed_trucks": len(stale_delayed),
            },
            "stock": {
                "total_skus": len(items),
                "total_units": total_units,
                "healthy_skus": healthy_skus,
                "low_stock_count": len(low_stock),
            },
        },
    }


@app.get("/api/insights")
def get_insights():
    # Mock logic for now. Replace with real ML model later.
    return {
        "at_risk_deliveries": [
            {"truck_id": "TRK-09", "reason": "Traffic Congestion", "impact": "+45 mins"},
            {"truck_id": "TRK-12", "reason": "Vehicle Maintenance Alert", "impact": "Delay Likely"}
        ],
        "inventory_alerts": [
            {"sku": "PKG-A1", "status": "Low Stock", "recommended_order": 50},
            {"sku": "FUEL-D2", "status": "Critical", "recommended_order": 200}
        ],
        "driver_status": [
            {"driver": "Mike Ross", "hours_today": 8.5, "status": "Warning"},
            {"driver": "Sarah Connor", "hours_today": 4.0, "status": "Safe"}
        ]
    }


@app.post("/api/chat")
async def chat_with_ai(message: dict):
    """Sends user text to local LLM and gets response."""
    try:
        # Ensure Ollama is running locally
        response = ollama.chat(
            model='qwen2.5-coder:1.5b',
            messages=[{'role': 'user', 'content': message['text']}]
        )
        return {"response": response['message']['content']}
    except Exception as e:
        return {"error": str(e)}


if __name__ == "__main__":
    import uvicorn
    print("🚀 NexusOS Backend starting on port 8000...")
    uvicorn.run(app, host="0.0.0.0", port=8000)

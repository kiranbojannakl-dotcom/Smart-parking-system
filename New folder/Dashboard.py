import json
import os
import time
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

# Use port 8010 so an older dashboard running on port 8000 cannot appear.
HOST = "127.0.0.1"
PORT = 8010
DATA_FILE = "parking_data.json"
LOCK = threading.RLock()

RATES = {"Bike": 20, "Car": 40, "SUV": 60, "Truck": 100}


def blank_slot(slot_id):
    return {
        "id": slot_id, "status": "Available", "customer": "",
        "vehicle": "", "number": "", "entry": 0, "ticket": ""
    }


def default_data():
    slots = [blank_slot(i) for i in range(1, 13)]
    samples = [
        (2, "Rahul", "Car", "KA01AB1234"),
        (5, "Priya", "Bike", "KA03CD5678"),
        (8, "Arun", "SUV", "KA05EF9012")
    ]
    for sid, customer, vehicle, number in samples:
        slots[sid - 1].update({
            "status": "Occupied", "customer": customer,
            "vehicle": vehicle, "number": number,
            "entry": time.time(), "ticket": f"DEMO{sid:03d}"
        })
    return {"slots": slots, "rates": RATES.copy(),
            "transactions": [], "history": [], "revenue": 0}


def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if len(saved.get("slots", [])) == 12:
                saved.setdefault("rates", RATES.copy())
                saved.setdefault("transactions", [])
                saved.setdefault("history", [])
                saved.setdefault("revenue", 0)
                for slot in saved["slots"]:
                    for key, value in blank_slot(slot["id"]).items():
                        slot.setdefault(key, value)
                return saved
        except (OSError, ValueError, TypeError):
            pass
    return default_data()


data = load_data()


def save_data():
    temp = DATA_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(temp, DATA_FILE)


def history(message):
    data["history"].insert(0, {
        "time": datetime.now().strftime("%d-%m-%Y %I:%M:%S %p"),
        "message": message
    })
    data["history"] = data["history"][:100]


def get_slot(sid):
    return next((s for s in data["slots"] if s["id"] == sid), None)


def action(req):
    name = req.get("action")
    with LOCK:
        if name in ("checkin", "book"):
            try:
                sid = int(req.get("slot_id"))
            except (TypeError, ValueError):
                return False, "Choose a valid slot.", {}
            slot = get_slot(sid)
            customer = str(req.get("customer", "")).strip()
            vehicle = str(req.get("vehicle", "")).strip()
            number = str(req.get("number", "")).strip().upper()
            if not slot or slot["status"] != "Available":
                return False, "That slot is not available.", {}
            if not customer or not number:
                return False, "Enter customer name and vehicle number.", {}
            if vehicle not in RATES:
                return False, "Choose a valid vehicle type.", {}
            slot.update({
                "status": "Occupied" if name == "checkin" else "Booked",
                "customer": customer, "vehicle": vehicle, "number": number,
                "entry": time.time() if name == "checkin" else 0,
                "ticket": f"PK{int(time.time() * 1000)}" if name == "checkin" else ""
            })
            history(f"{number} {'checked in' if name == 'checkin' else 'booked'} Slot {sid}.")
            save_data()
            return True, "Vehicle checked in." if name == "checkin" else "Slot booked.", {}

        if name in ("booking_checkin", "cancel_booking"):
            try:
                sid = int(req.get("slot_id"))
            except (TypeError, ValueError):
                return False, "Invalid slot.", {}
            slot = get_slot(sid)
            if not slot or slot["status"] != "Booked":
                return False, "Booking not found.", {}
            if name == "booking_checkin":
                slot["status"] = "Occupied"
                slot["entry"] = time.time()
                slot["ticket"] = f"PK{int(time.time() * 1000)}"
                history(f"{slot['number']} checked in from booking, Slot {sid}.")
                message = "Booked vehicle checked in."
            else:
                slot.update(blank_slot(sid))
                history(f"Booking cancelled for Slot {sid}.")
                message = "Booking cancelled."
            save_data()
            return True, message, {}

        if name == "checkout":
            try:
                sid = int(req.get("slot_id"))
                hours = int(req.get("hours"))
            except (TypeError, ValueError):
                return False, "Enter a valid slot and number of hours.", {}
            slot = get_slot(sid)
            if not slot or slot["status"] != "Occupied":
                return False, "This slot is not occupied.", {}
            if not 1 <= hours <= 720:
                return False, "Hours must be between 1 and 720.", {}
            rate = float(data["rates"][slot["vehicle"]])
            bill = {
                "ticket": slot["ticket"], "slot": sid,
                "customer": slot["customer"], "vehicle": slot["vehicle"],
                "number": slot["number"], "hours": hours,
                "amount": round(hours * rate, 2), "rate": rate
            }
            data["transactions"].insert(0, bill)
            data["transactions"] = data["transactions"][:500]
            data["revenue"] += bill["amount"]
            history(f"Checkout for {slot['number']}: Rs.{bill['amount']}.")
            slot.update(blank_slot(sid))
            save_data()
            return True, "Checkout complete. Bill generated.", {"bill": bill}

        if name == "cctv_demo":
            try:
                sid = int(req.get("slot_id"))
            except (TypeError, ValueError):
                return False, "Choose a valid camera slot.", {}
            slot = get_slot(sid)
            if not slot:
                return False, "Slot not found.", {}
            if slot["status"] == "Available":
                slot.update({
                    "status": "Occupied", "customer": "CCTV Demo Vehicle",
                    "vehicle": "Car", "number": f"DEMO{sid:04d}",
                    "entry": time.time(), "ticket": f"CAM{int(time.time()*1000)}"
                })
                msg = f"CCTV demo: vehicle detected in Slot {sid}."
            elif slot["status"] == "Occupied" and slot["customer"] == "CCTV Demo Vehicle":
                slot.update(blank_slot(sid))
                msg = f"CCTV demo: vehicle departure from Slot {sid}."
            else:
                return False, "This slot is occupied or booked by another vehicle.", {}
            history(msg)
            save_data()
            return True, msg, {}

        if name == "rates":
            try:
                new_rates = {v: float(req["rates"][v]) for v in RATES}
                if any(x <= 0 for x in new_rates.values()):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                return False, "Enter valid positive rates.", {}
            data["rates"] = new_rates
            history("Parking rates updated.")
            save_data()
            return True, "Rates updated.", {}

        if name == "reset":
            data.clear()
            data.update(default_data())
            history("Demo data reset.")
            save_data()
            return True, "Demo data restored.", {}

    return False, "Unknown action.", {}


def state():
    with LOCK:
        slots = data["slots"]
        occupied = sum(s["status"] == "Occupied" for s in slots)
        booked = sum(s["status"] == "Booked" for s in slots)
        available = sum(s["status"] == "Available" for s in slots)
        return {
            "slots": slots, "rates": data["rates"],
            "transactions": data["transactions"], "history": data["history"],
            "revenue": data["revenue"], "total": len(slots),
            "occupied": occupied, "booked": booked, "available": available,
            "occupancy": round(occupied / len(slots) * 100)
        }


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Smart Parking System - CCTV Edition</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0b1120;color:#f8fafc;font-family:Arial,sans-serif}
header{background:#172236;padding:22px 3%;border-bottom:1px solid #334155}
header h1{margin:0 0 8px;font-size:28px}header p{margin:0;color:#a5b4fc}
nav{display:flex;flex-wrap:wrap;gap:8px;padding:14px 2%;background:#111d31;position:sticky;top:0;z-index:5}
nav button,.btn{border:0;border-radius:7px;padding:11px 14px;color:white;background:#344256;cursor:pointer;font-weight:bold}
nav button.active,nav button:hover{background:#2563eb}.container{width:94%;max-width:1450px;margin:26px auto}
.page{display:none}.page.active{display:block}h2{margin:0 0 18px}.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:15px;margin-bottom:20px}
.panel,.stat,.camera{background:#172236;border:1px solid #334155;border-radius:12px;padding:20px;min-width:0}
.stat p{color:#cbd5e1;margin:0 0 12px}.stat strong{font-size:32px}.blue{color:#60a5fa}.green{color:#4ade80}.red{color:#fb6262}.yellow{color:#facc15}.muted{color:#94a3b8}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.slot{padding:17px;border:2px solid;border-radius:10px;text-align:center;overflow-wrap:anywhere}
.available{background:#123d2b;border-color:#22c55e}.occupied{background:#481d27;border-color:#ef4444}.booked{background:#493817;border-color:#eab308}
.slot b{display:block;font-size:20px;margin-bottom:8px}.formgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
label{display:block;margin:8px 0;color:#cbd5e1}input,select{width:100%;padding:12px;background:#0b1120;border:1px solid #475569;border-radius:7px;color:white}
.btn{margin:8px 5px 0 0}.primary{background:#2563eb}.success{background:#15803d}.danger{background:#b91c1c}.purple{background:#7c3aed}.warning{background:#a16207}
table{width:100%;border-collapse:collapse;min-width:650px}th,td{text-align:left;padding:12px;border-bottom:1px solid #334155}th{color:#93c5fd}.tablewrap{overflow-x:auto}
.camera-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.screen{height:270px;background:#07101e;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:12px;overflow:hidden;color:#a5b4fc}
.screen video{width:100%;height:270px;object-fit:cover;display:none}.camerahead{display:flex;justify-content:space-between;gap:10px;padding:14px}
.badge{background:#14532d;color:#86efac;border-radius:20px;padding:6px 10px;font-size:12px}.offline{background:#7f1d1d;color:#fecaca}
.camera-info,.controls{padding:14px;line-height:1.8}.controls{border-top:1px solid #334155}
.cam-map{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:15px}.cam-slot{padding:15px 4px;text-align:center;border:2px solid;border-radius:8px}
.activity{padding:11px;border-bottom:1px solid #334155}.modal{display:none;position:fixed;inset:0;background:#000c;z-index:20;align-items:center;justify-content:center;padding:15px}.modal.show{display:flex}
.modalbox{background:#172236;padding:24px;border:1px solid #475569;border-radius:12px;width:100%;max-width:480px}.toast{position:fixed;bottom:20px;right:20px;background:#166534;padding:14px;border-radius:8px;display:none;z-index:50}.toast.error{background:#991b1b}
footer{text-align:center;padding:25px;color:#94a3b8}
@media(max-width:850px){.stats,.camera-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:550px){.stats,.formgrid,.camera-grid{grid-template-columns:1fr}.cam-map{grid-template-columns:repeat(2,1fr)}}
</style></head>
<body>
<header><h1>🚗 Smart Parking Management</h1><p>Live Parking Slot Availability Dashboard · CCTV Demo Edition</p></header>
<nav>
<button class="active" onclick="showPage('dashboard',this)">🏠 Dashboard</button>
<button onclick="showPage('slots',this)">🅿️ Parking Slots</button>
<button onclick="showPage('occupied',this)">🔴 Occupied Slots</button>
<button onclick="showPage('bookings',this)">🗓️ Bookings</button>
<button onclick="showPage('transactions',this)">🧾 Transactions</button>
<button id="cctvNav" onclick="showPage('cctv',this)">📹 CCTV Cameras</button>
<button onclick="showAdmin()">⚙️ Admin</button>
</nav>
<main class="container">
<section id="dashboard" class="page active">
<h2>Parking Overview</h2>
<div class="stats">
<div class="stat"><p>Total Slots</p><strong class="blue" id="total">12</strong></div>
<div class="stat"><p>Available Slots</p><strong class="green" id="available">0</strong></div>
<div class="stat"><p>Occupied Slots</p><strong class="red" id="occupiedCount">0</strong></div>
<div class="stat"><p>Booked Slots</p><strong class="yellow" id="bookedCount">0</strong></div></div>
<div class="panel"><h3>Parking Occupancy</h3><div style="height:13px;background:#29374e;border-radius:20px;overflow:hidden"><div id="progress" style="height:100%;width:0;background:#22c55e"></div></div><p id="occupancyText" class="muted"></p></div>
<div class="panel" style="margin-top:18px"><h3>Live Parking Slot Status</h3><div id="dashSlots" class="grid"></div></div>
<div class="panel" style="margin-top:18px"><h3>Total Revenue</h3><strong class="green" id="revenue" style="font-size:30px">₹0</strong></div>
<div class="panel" style="margin-top:18px"><h3>Recent Activity</h3><div id="dashHistory"></div></div>
</section>
<section id="slots" class="page"><h2>Parking Slot Management</h2><div class="panel"><p class="muted">Green = Available · Red = Occupied · Yellow = Booked</p><div id="allSlots" class="grid"></div></div>
<div class="panel" style="margin-top:18px"><h3>Vehicle Check-in / Booking</h3><div class="formgrid">
<div><label>Parking Slot</label><select id="slotInput"></select></div>
<div><label>Customer Name</label><input id="customerInput" placeholder="Enter customer name"></div>
<div><label>Vehicle Type</label><select id="vehicleInput"><option>Bike</option><option>Car</option><option>SUV</option><option>Truck</option></select></div>
<div><label>Vehicle Registration Number</label><input id="numberInput" placeholder="KA01AB1234"></div></div>
<button class="btn success" onclick="perform('checkin')">Vehicle Check In</button><button class="btn primary" onclick="perform('book')">Book Parking Slot</button></div></section>
<section id="occupied" class="page"><h2>Occupied Parking Slots</h2><div id="occupiedList" class="grid"></div></section>
<section id="bookings" class="page"><h2>Booking Management</h2><div id="bookingList" class="grid"></div></section>
<section id="transactions" class="page"><h2>Transactions and Activity</h2><div class="panel tablewrap"><table><thead><tr><th>Ticket</th><th>Slot</th><th>Customer</th><th>Vehicle</th><th>Number</th><th>Hours</th><th>Amount</th></tr></thead><tbody id="transactionTable"></tbody></table></div><div class="panel" style="margin-top:18px"><h3>Activity History</h3><div id="historyList"></div></div></section>
<section id="cctv" class="page">
<h2>📹 CCTV Camera Monitoring</h2><div class="panel"><h3>Live Parking Detection Demonstration</h3><p class="muted">Camera 01 displays a live webcam feed. Camera 02 provides a demo control to simulate vehicle arrival and departure and update a parking slot.</p>
<div class="stats" style="margin-top:18px"><div class="stat"><p>Total Slots</p><strong class="blue" id="camTotal">12</strong></div><div class="stat"><p>Available</p><strong class="green" id="camAvailable">0</strong></div><div class="stat"><p>Occupied</p><strong class="red" id="camOccupied">0</strong></div><div class="stat"><p>Camera 01</p><strong class="red" id="camStatus">OFFLINE</strong></div></div></div>
<div class="camera-grid" style="margin-top:18px">
<div class="camera"><div class="camerahead"><b>Camera 01 - Main Entrance</b><span id="cameraBadge" class="badge offline">OFFLINE</span></div><div class="screen"><video id="cameraVideo" autoplay playsinline muted></video><div id="cameraPlaceholder"><div style="font-size:48px">📹</div>Camera feed not started</div></div><div class="camera-info">Mode: Live webcam<br>Purpose: Entrance monitoring<br><span id="cameraTime">Waiting for camera...</span></div><div class="controls"><button class="btn success" onclick="startCamera()">START LIVE CAMERA</button><button class="btn danger" onclick="stopCamera()">STOP CAMERA</button></div></div>
<div class="camera"><div class="camerahead"><b>Camera 02 - Parking Area</b><span class="badge">DEMO MODE</span></div><div class="screen"><div style="font-size:48px">🚘</div>Parking Area Monitoring<br><small>Vehicle Detection Demonstration</small></div><div class="camera-info">Mode: Simulated detection<br>Purpose: Parking slot status demo</div><div class="controls"><label>Select Parking Slot</label><select id="cameraSlotSelect"></select><button class="btn purple" onclick="simulateDetection()">SIMULATE VEHICLE DETECTION</button></div></div></div>
<div class="panel" style="margin-top:18px"><h3>Parking Slot Detection Map</h3><p class="muted">Green = Available · Red = Occupied · Yellow = Booked</p><div id="cameraSlotMap" class="cam-map"></div></div>
<div class="panel" style="margin-top:18px"><h3>Detection Activity</h3><div id="cameraActivity">No detection activity yet.</div><p class="muted" style="margin-top:14px">Note: The webcam is live, but vehicle detection is simulated. Automatic recognition requires a computer-vision model and compatible camera setup.</p></div>
</section>
<section id="admin" class="page"><h2>Admin Settings</h2><div class="panel"><h3>Parking Rates (per hour)</h3><div class="formgrid">
<div><label>Bike</label><input id="rateBike" type="number"></div><div><label>Car</label><input id="rateCar" type="number"></div><div><label>SUV</label><input id="rateSUV" type="number"></div><div><label>Truck</label><input id="rateTruck" type="number"></div></div>
<button class="btn primary" onclick="updateRates()">Update Rates</button><button class="btn danger" onclick="resetDemo()">Reset Demo Data</button></div></section>
</main>
<div id="checkoutModal" class="modal"><div class="modalbox"><button class="btn gray" style="float:right" onclick="closeCheckout()">Close</button><h2>Vehicle Checkout</h2><div id="checkoutInfo"></div><label>Parking Hours</label><input id="checkoutHours" type="number" min="1" max="720"><button class="btn primary" onclick="calculateBill()">Calculate Bill</button><div id="billPreview"></div><button id="confirmCheckoutBtn" class="btn success" style="display:none" onclick="confirmCheckout()">Confirm Payment and Checkout</button></div></div>
<div id="adminModal" class="modal"><div class="modalbox"><button class="btn gray" style="float:right" onclick="closeAdmin()">Close</button><h2>Admin Login</h2><label>Username</label><input id="adminUsername" placeholder="admin"><label>Password</label><input id="adminPassword" type="password" placeholder="Password"><button class="btn primary" onclick="loginAdmin()">Login</button></div></div>
<div id="toast" class="toast"></div><footer>Smart Parking Management System · CCTV Demo Edition</footer>
<script>
let parkingData=null, cameraStream=null, cameraEvents=[], checkoutSlot=null, previewHours=null, adminLoggedIn=false;
const $=id=>document.getElementById(id);
async function api(action,extra={}){const r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,...extra})});return r.json();}
function toast(msg,error=false){$('toast').textContent=msg;$('toast').className=error?'toast error':'toast';$('toast').style.display='block';setTimeout(()=>$('toast').style.display='none',3000);}
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function showPage(id,btn){document.querySelectorAll('.page').forEach(p=>p.classList.remove('active'));$(id).classList.add('active');document.querySelectorAll('nav button').forEach(b=>b.classList.remove('active'));if(btn)btn.classList.add('active');if(id==='cctv')renderCameras();}
function cls(s){return s==='Occupied'?'occupied':s==='Booked'?'booked':'available';}
function slotCard(s,checkout=false){return `<div class="slot ${cls(s.status)}"><b>Slot ${s.id}</b>${esc(s.status)}${s.status!=='Available'?`<p>${esc(s.customer)}<br>${esc(s.number)}</p>`:''}${checkout&&s.status==='Occupied'?`<button class="btn primary" onclick="openCheckout(${s.id})">Checkout</button>`:''}</div>`;}
function render(){
if(!parkingData)return;
$('total').textContent=parkingData.total;$('available').textContent=parkingData.available;$('occupiedCount').textContent=parkingData.occupied;$('bookedCount').textContent=parkingData.booked;$('revenue').textContent='₹'+Number(parkingData.revenue).toFixed(2);$('progress').style.width=parkingData.occupancy+'%';$('occupancyText').textContent=parkingData.occupancy+'% parking occupancy';
$('dashSlots').innerHTML=parkingData.slots.map(s=>slotCard(s)).join('');$('allSlots').innerHTML=parkingData.slots.map(s=>slotCard(s,true)).join('');
const available=parkingData.slots.filter(s=>s.status==='Available');$('slotInput').innerHTML=available.map(s=>`<option value="${s.id}">Slot ${s.id}</option>`).join('')||'<option value="">No slots available</option>';
const occupied=parkingData.slots.filter(s=>s.status==='Occupied');$('occupiedList').innerHTML=occupied.map(s=>slotCard(s,true)).join('')||'<p class="panel">No occupied slots.</p>';
const booked=parkingData.slots.filter(s=>s.status==='Booked');$('bookingList').innerHTML=booked.map(s=>`<div class="slot booked"><b>Slot ${s.id}</b>${esc(s.customer)}<br>${esc(s.vehicle)} · ${esc(s.number)}<br><button class="btn success" onclick="perform('booking_checkin',${s.id})">Check In</button><button class="btn danger" onclick="perform('cancel_booking',${s.id})">Cancel</button></div>`).join('')||'<p class="panel">No bookings.</p>';
$('transactionTable').innerHTML=parkingData.transactions.map(t=>`<tr><td>${esc(t.ticket)}</td><td>${t.slot}</td><td>${esc(t.customer)}</td><td>${esc(t.vehicle)}</td><td>${esc(t.number)}</td><td>${t.hours}</td><td>₹${Number(t.amount).toFixed(2)}</td></tr>`).join('')||'<tr><td colspan="7">No transactions yet.</td></tr>';
const hist=parkingData.history.map(h=>`<div class="activity">${esc(h.message)}<br><small class="muted">${esc(h.time)}</small></div>`).join('')||'No activity yet.';$('dashHistory').innerHTML=parkingData.history.slice(0,5).map(h=>`<div class="activity">${esc(h.message)}<br><small class="muted">${esc(h.time)}</small></div>`).join('')||'No activity yet.';$('historyList').innerHTML=hist;
for(const v of ['Bike','Car','SUV','Truck'])$('rate'+v).value=parkingData.rates[v];
renderCameras();
}
async function refresh(){try{const r=await fetch('/api/state',{cache:'no-store'});if(!r.ok)throw Error('Server unavailable');parkingData=await r.json();render();}catch(e){console.error(e);}}
async function perform(name,sid=null){
let extra={};if(name==='checkin'||name==='book'){extra={slot_id:Number($('slotInput').value),customer:$('customerInput').value.trim(),vehicle:$('vehicleInput').value,number:$('numberInput').value.trim()};if(!extra.slot_id||!extra.customer||!extra.number){toast('Enter slot, customer name and vehicle number.',true);return;}}
if(sid!==null)extra.slot_id=sid;const result=await api(name,extra);toast(result.message,!result.success);if(result.success){if(name==='checkin'||name==='book'){$('customerInput').value='';$('numberInput').value='';}await refresh();}
}
function openCheckout(sid){checkoutSlot=sid;previewHours=null;const s=parkingData.slots.find(x=>x.id===sid);$('checkoutInfo').innerHTML=`<p>Slot ${sid} · ${esc(s.customer)} · ${esc(s.number)}</p><p>Rate: ₹${parkingData.rates[s.vehicle]} per hour</p>`;$('checkoutHours').value='';$('billPreview').innerHTML='';$('confirmCheckoutBtn').style.display='none';$('checkoutModal').classList.add('show');}
function closeCheckout(){$('checkoutModal').classList.remove('show');}
function calculateBill(){const h=Number($('checkoutHours').value),s=parkingData.slots.find(x=>x.id===checkoutSlot);if(!Number.isInteger(h)||h<1||h>720){toast('Enter whole hours from 1 to 720.',true);return;}previewHours=h;const amount=h*Number(parkingData.rates[s.vehicle]);$('billPreview').innerHTML=`<h3 class="green">Total Bill: ₹${amount.toFixed(2)}</h3>`;$('confirmCheckoutBtn').style.display='inline-block';}
async function confirmCheckout(){if(previewHours===null)return;const r=await api('checkout',{slot_id:checkoutSlot,hours:previewHours});toast(r.message,!r.success);if(r.success){closeCheckout();await refresh();if(r.bill)alert(`PARKING RECEIPT\nTicket: ${r.bill.ticket}\nCustomer: ${r.bill.customer}\nVehicle: ${r.bill.number}\nSlot: ${r.bill.slot}\nHours: ${r.bill.hours}\nTotal: ₹${r.bill.amount}`);}}
async function startCamera(){try{if(!navigator.mediaDevices?.getUserMedia){toast('Camera needs localhost or HTTPS.',true);return;}cameraStream=await navigator.mediaDevices.getUserMedia({video:true,audio:false});$('cameraVideo').srcObject=cameraStream;$('cameraVideo').style.display='block';$('cameraPlaceholder').style.display='none';$('cameraBadge').textContent='ONLINE';$('cameraBadge').classList.remove('offline');$('camStatus').textContent='ONLINE';$('camStatus').className='green';$('cameraTime').textContent='Live feed started: '+new Date().toLocaleTimeString();cameraEvents.unshift('Live webcam started');renderCameras();toast('Live webcam started.');}catch(e){console.error(e);toast('Camera permission denied or no camera found.',true);}}
function stopCamera(){if(cameraStream)cameraStream.getTracks().forEach(t=>t.stop());cameraStream=null;$('cameraVideo').srcObject=null;$('cameraVideo').style.display='none';$('cameraPlaceholder').style.display='block';$('cameraBadge').textContent='OFFLINE';$('cameraBadge').classList.add('offline');$('camStatus').textContent='OFFLINE';$('camStatus').className='red';cameraEvents.unshift('Camera stopped');renderCameras();toast('Camera stopped.');}
function renderCameras(){if(!parkingData)return;$('camTotal').textContent=parkingData.total;$('camAvailable').textContent=parkingData.available;$('camOccupied').textContent=parkingData.occupied;$('cameraSlotMap').innerHTML=parkingData.slots.map(s=>`<div class="cam-slot ${cls(s.status)}"><b>Slot ${s.id}</b><br>${esc(s.status)}</div>`).join('');$('cameraSlotSelect').innerHTML=parkingData.slots.map(s=>`<option value="${s.id}">Slot ${s.id} - ${s.status}</option>`).join('');$('cameraActivity').innerHTML=cameraEvents.slice(0,10).map(x=>`<div class="activity">${esc(x)}</div>`).join('')||'No detection activity yet.';}
async function simulateDetection(){const sid=Number($('cameraSlotSelect').value);const r=await api('cctv_demo',{slot_id:sid});toast(r.message,!r.success);if(r.success){cameraEvents.unshift(r.message+' · '+new Date().toLocaleTimeString());await refresh();}}
function showAdmin(){if(adminLoggedIn){showPage('admin');document.querySelectorAll('nav button').forEach(b=>b.classList.remove('active'));}else $('adminModal').classList.add('show');}
function closeAdmin(){$('adminModal').classList.remove('show');}
function loginAdmin(){if($('adminUsername').value==='admin'&&$('adminPassword').value==='Parking@123'){adminLoggedIn=true;closeAdmin();showPage('admin');toast('Admin login successful.');}else toast('Invalid username or password.',true);}
async function updateRates(){if(!adminLoggedIn){toast('Admin login required.',true);return;}const rates={Bike:Number($('rateBike').value),Car:Number($('rateCar').value),SUV:Number($('rateSUV').value),Truck:Number($('rateTruck').value)};const r=await api('rates',{rates});toast(r.message,!r.success);await refresh();}
async function resetDemo(){if(!adminLoggedIn){toast('Admin login required.',true);return;}if(!confirm('Reset all demo data?'))return;const r=await api('reset');toast(r.message,!r.success);await refresh();}
refresh();setInterval(refresh,2500);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/state":
            self.send_json(state())
        else:
            self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        if urlparse(self.path).path != "/api/action":
            self.send_json({"success": False, "message": "Not found."}, 404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0 or size > 100000:
                raise ValueError
            req = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError
            ok, message, extra = action(req)
            self.send_json({"success": ok, "message": message, **extra})
        except (ValueError, TypeError, json.JSONDecodeError):
            self.send_json({"success": False, "message": "Invalid request."}, 400)

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print(f"Could not start server on port {PORT}: {exc}")
        raise SystemExit(1)
    print("=" * 55)
    print("SMART PARKING MANAGEMENT SYSTEM - CCTV EDITION")
    print(f"Open this exact address: http://{HOST}:{PORT}/")
    print("Admin username: admin")
    print("Admin password: Parking@123")
    print("Press Ctrl+C to stop.")
    print("=" * 55)
    threading.Timer(1, lambda: webbrowser.open(f"http://{HOST}:{PORT}/")).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()

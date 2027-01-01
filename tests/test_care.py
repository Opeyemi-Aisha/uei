"""The care that Nucle takes in every field: values that cannot be right, parts that nobody checked, labels on drawings, and what happens when only the simplest AI is left."""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "sandbox")]
import proof, server, sheets, uei

check = lambda name, detail, passed=True: {"kind": "check", "name": name, "detail": detail, "passed": passed}

# Things that were asked for by name
assert proof.parts("Design the slabs, beams, columns, stairs and foundation, and check the wind.") == ["slabs", "beams", "columns", "stairs", "foundation"]
assert proof.parts("Size the pump, the pipes and the motor. The design life is 20 years.") == ["pump", "pipes", "motor"]
assert proof.parts("Select the battery, inverter and cables for a clinic that works all night") == ["battery", "inverter", "cables"]
assert proof.parts("Design a heat exchanger that cools oil from 90 to 40 °C") == [] == proof.parts("Design the whole process and show me everything")
shown = [check("Beams are strong enough", "52 of 68 kNm"), check("Raft is strong enough", "427 of 480 kNm/m")]
assert proof.unchecked("Design the slabs, beams, columns, stairs and foundation.", shown) == ["slabs", "columns", "stairs"]
assert proof.unchecked("Design the batteries and cables for a clinic", [check("Battery lasts the night", "14 of 20 kWh"), check("Voltage drop", "2.1 % of 3 %")]) == []

# Values that are nothing next to their limit
odd = proof.unlikely([check("Wind drift", "0.00 mm vs 28 mm"), check("Ripple", "0.002 mV, limit 50 mV"), check("Mass balance closes", "0.0001 kg/h of 4500 kg/h"), check("Stress", "120 MPa against 275 MPa"), {"kind": "result", "name": "Shaft deflection", "value": 2e-7, "unit": "m"}])
assert len(odd) == 3 and "Wind" in odd[0] and "Ripple" in odd[1] and "Shaft" in odd[2], odd

# Labels never lie on each other, on the title block or outside the frame
uei.BRAND = "Nucle"
s = uei.sheet("Crowded"); v = s.view("A view", (0, 0, 10, 5), (20, 40, 200, 280)); v.rect(0, 0, 10, 5); v.dim((0, 5), (10, 5), 4, "10.00 m", input="a")
for k in range(5):
    v.text(5, 5, f"Label number {k} of the wall", anchor="middle", dy=3)
s.text(400, 200, "This one runs out of the sheet"); s.text(300, 20, "This one lies on the title block"); s.note("A note"); s.done()
words = [i for i in uei._show[-1]["items"] if i["t"] == "text" and not i.get("x0")]; boxes = [sheets._box(t)[0] for t in words]
assert len(words) == 9 and all(sheets._apart(a, b) for n, a in enumerate(boxes) for b in boxes[:n]), "labels overlap"
assert all(10 <= x <= 410 and 10 <= y <= 287 for b in boxes for x, y in b) and all(sheets._apart(b, [(250, 10), (410, 10), (410, 28), (250, 28)]) for b in boxes)
uei.BRAND = "UEI"; s = uei.sheet("PoC"); s.text(50, 50, "a"); s.text(50, 50, "b"); s.done(); assert [(i["x"], i["y"]) for i in uei._show[-1]["items"][:2]] == [(50, 50)] * 2, "the PoC's drawings changed"

# Only the simplest AI is left: the person chooses first
server.MODELS[:] = ["good", "better", "simple"]
problem = "Design a pump station with two pumps, a wet well and a rising main of 2 km for a town of 20,000 people."
def chat(): return {"nucle": True, "turns": [], "events": [], "designs": [], "at_design": 0, "stop": False}
say = lambda c: lambda **e: c["events"].append(e)
c = chat(); assert server.hold(c, problem, say(c)) == (problem, False) and not c["events"]
server.resting.update({m: (time.time() + 9 * 3600, "day") for m in server.MODELS[:-1]})
c = chat(); assert server.hold(c, problem, say(c))[1]; q = c["events"][0]; assert q["kind"] == "ask" and q["questions"][0]["options"] == [server.WAIT, server.GO] and "9 hours" in q["questions"][0]["question"], q
assert server.hold(c, f"{q['questions'][0]['question']}: {server.WAIT}", say(c))[1] and "not started" in c["events"][-1]["text"]
assert server.hold(c, "start now", say(c)) == (problem, False) and c["turns"] == []
c = chat(); server.hold(c, problem, say(c)); assert server.hold(c, f"{q['questions'][0]['question']}: {server.GO}", say(c)) == (problem, False) and not c["turns"]
c = chat(); server.hold(c, problem, say(c)); server.resting.clear(); assert server.hold(c, "start", say(c)) == (problem, False)
c = chat(); assert server.hold(c, "What is a pump?", say(c)) == ("What is a pump?", False)
# The better ones turn out to be used up at the very first try: the person is still asked, and only once
def asked(c, messages, tools): server.resting.update({m: (time.time() + 9 * 3600, "day") for m in server.MODELS[:-1]}); server.pick_model(c); return "The answer in short.", []
server.connections[:] = [type("Nobody", (), {"learn": lambda self: {}, "found": None, "name": "", "tools": lambda self: []})()]; server.joined = dict
real, server.ask_model = server.ask_model, asked; server.resting.clear(); c = {**chat(), "busy": True}; server.solve(c, problem)
assert [e["kind"] for e in c["events"]] == ["ask"] and len(c["turns"]) == 1 and not c["simple"], c["events"]
server.solve(c, server.GO); assert c["events"][-2]["kind"] == "answer" or c["events"][-1]["kind"] == "answer", c["events"]; assert c["turns"][-1]["ask"] == problem and len(c["turns"]) == 1 and c["simple"]
server.ask_model = real
assert server.careful({"simple": True}, "").startswith("**Do not rely") and server.careful({}, "x") and not server.careful({}, "")
print("Nucle's care passed"); os._exit(0)

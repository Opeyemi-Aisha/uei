"""The side of the app that Nucle uses: signing in, limits and the written solution. The AI and Google's keys are stand-ins, the programs are real.
Run inside the container: python tests/test_nucle.py        Add --serve to keep it open on port 8099 for Nucle's page."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import scripts

b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
home, seen = Path(tempfile.mkdtemp()), []


def key(name):
    subprocess.run(["openssl", "genrsa", "-out", home / name, "2048"], check=True, capture_output=True)
    n = subprocess.run(["openssl", "rsa", "-in", home / name, "-noout", "-modulus"], check=True, capture_output=True, text=True).stdout.split("=")[1].strip()
    return b64(bytes.fromhex(n))


def token(who, signer="good", kid="k1", alg="RS256", **changes):
    now = int(time.time())
    said = {"iss": "https://securetoken.google.com/nucle-6dd21", "aud": "nucle-6dd21", "sub": who, "iat": now - 5, "exp": now + 3600, **changes}
    text = f'{b64(json.dumps({"alg": alg, "kid": kid}).encode())}.{b64(json.dumps(said).encode())}'
    return text + "." + b64(subprocess.run(["openssl", "dgst", "-sha256", "-sign", home / signer], input=text.encode(), check=True, capture_output=True).stdout)


FULL = "The answer in short.\n\n=== SOLUTION ===\n## The idea\n\nHeat of 4 kW moves from hot to cold.\n\n$$Q = m\\,c_p\\,\\Delta T$$\n\n$\\ce{A + 2B -> C}$"
DESIGNED = "It moves [[Heat duty]].\n\n=== SOLUTION ===\n## What was asked\n\nThe duty is [[Heat duty]] and the shell is [[Shell diameter]].\n\n$$Q = [[Heat duty]]$$\n\n| Item | Value |\n|---|---|\n| Tube length | [[Tube length]] |"


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, *_): pass


class Stand(Quiet):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"keys": [{"kid": "k1", "n": N, "e": "AQAB"}]}).encode())

    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); seen.append(q); m = q["messages"]
        plain = lambda c: c if isinstance(c, str) or c is None else c[0]["text"]  # A message with pictures has its words in front.
        m = [{**x, "content": plain(x["content"]) if "content" in x else None} for x in m]
        words = [x for x in m if x["role"] == "user"][-1]["content"].split("\n\n[")[0]
        self.send_response(200); self.end_headers()
        def send(**d): self.wfile.write(f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n".encode()); self.wfile.flush()
        def tool(name, **a): send(tool_calls=[{"index": 0, "id": "c1", "function": {"name": name, "arguments": json.dumps(a)}}])
        def talk(text):
            for w in text.split(" "): send(content=w + " "); time.sleep(.02 if "--serve" in sys.argv else 0)
        done = [x for x in m if x["role"] == "tool"]
        if m[0]["content"].startswith("You read pictures"): talk("=== photo.jpg ===\nQ1. Water flows at 12 kg/s. Find the [unclear: 45 or 46] result in uei.")
        elif m[0]["content"].startswith("You are the checking engineer"):
            last = m[-1]["content"] or ""
            if "The other engineer's solution:" not in last: talk("My own answer is 4 kW.") if done else tool("run", title="Solve it again", code='uei.result("Own answer", 4.0, "kW")')
            else: talk("DISAGREE\nThe pressure is wrong: my run gives 4." if "5 mistake" in last else "AGREE. I solved it with an energy balance.")
        elif "tricky" in m[1]["content"]: talk(FULL if "does not agree" in m[-1]["content"] else FULL.replace("Heat of", "A 5 mistake here. Heat of"))
        elif "hopeless" in m[1]["content"]: talk(FULL.replace("Heat of", "A 5 mistake here. Heat of"))
        elif "elsewhere" in words and not done: tool("Weather_tool__get_weather", city="Lagos")
        elif "picture" in m[1]["content"]: talk(FULL) if done else tool("run", title="Vessel", code=PICTURE)
        elif "a plant" in m[1]["content"] and m[-1]["content"].startswith("[Not finished yet"): talk(FULL.replace("## The", "## Layout\n\n" + ART + "\n\n## The", 1))
        elif "school" in words and not done: tool("design", title="School building", change="First version", code=SCHOOL)
        elif "plant" in words and not done: tool("design", title="Methanol plant", change="First version", code=scripts.METHANOL.replace("uei.", "nucle."))
        elif "measured" in words and not done: tool("design", title="Step test", change="First version", code=MATCHED.replace("uei.", "nucle."))
        elif "move" in words and not done: tool("arrange", moves=[{"sheet": "P&ID 1", "thing": "K-101", "right": 10, "up": 12}, {"sheet": "flow diagram", "thing": "stream 2", "right": 0, "up": 9}] if "nowhere" not in words else [{"sheet": "P&ID 1", "thing": "X-9", "right": 1, "up": 1}])
        elif "tuning" in m[1]["content"]: tool("design", title="Loop", change="First version", code=LOOPCODE) if m[-1]["content"].startswith("[Not finished yet") else talk(FULL.replace("## The idea", "## The idea\n\n" + ART if not done else "## The idea\n\n[[Diagram: Temperature control loop]]", 1))
        elif "unsure" in words: tool("ask", message="Two things decide the size.", questions=[{"question": "How much must it carry?", "unit": "kg/s", "suggestion": "12"}, {"question": "Which matters more?", "options": ["Low cost", "Small size"], "suggestion": "Small size"}])
        elif "design" in words and not done: tool("plan", disciplines=["Process", "Mechanical"], steps=["Understand the problem", "Configure the design in uei.Plant with nucle.shell_and_tube and\nuei parts", "Size it", "Check it"], find="The size that does the job, and proof that it works.")
        elif "design" in words and len(done) == 1: tool("design", title="Heat exchanger", change="First version", code=(PART if "part" in words else scripts.COOLER).replace("uei.", "nucle."))
        elif "study" in words and not done: tool("run", title="Compare", code='uei.plot("Two curves", [0,1,2,3], {"A": [0,1,4,9], "B": [0,2,4,6]}, "time, s", "distance, m"); uei.result("Largest", 9.0, "m")')
        elif "plant" in m[1]["content"]: talk(FULL.replace("## The", "## Layout\n\n" + ART + "\n\n## The", 1))
        else: talk(DESIGNED if "design" in words and "part" not in words else FULL)


MATCHED = '''
d = uei.data("step test.csv")
def model(t, K, T, L):
    return 20 + K * 5 * np.where(t > L, 1 - np.exp(-(t - L) / T), 0)
import numpy as np
m = uei.match("Step test", d["Time"], d["Temperature"], model, {"Gain": (1, .1, 20, "°C per %"), "Time constant": (1, .1, 100, "min"), "Dead time": (1, 0, 30, "min")}, "time, min", "temperature, °C", unit="°C")
'''
MEASURED = "Time, min;Temperature, °C\n" + "\n".join(f"{t/2:g};{20 + (12 * (1 - 2.718281828 ** (-(t/2 - 4) / 9)) if t > 8 else 0) + [.1, -.08, .03, -.05][t % 4]:.3f}".replace(".", ",") for t in range(121))
ART = '```\n             +------------------------------------+\n             |            Recycle Gas             |\nCO2 Feed --> [K-101] --+                          |\n (1.5 bar)  (Compressor) |                        |\n                       +--> [MIX-101] --> [R-101] --> [V-101]\nH2 Feed ---> [K-102] --+   (Fresh Mix)\nPurge Gas <------------- [SPL-101] <------------- [V-101]\n```'
LOOPCODE = 'nucle.blocks("Temperature control loop", ["PI controller", "Steam valve", "Heater tank", "Sensor"], [("Setpoint", "PI controller", "80 °C"), ("PI controller", "Steam valve"), ("Steam valve", "Heater tank", "steam"), ("Heater tank", "Sensor"), ("Sensor", "PI controller", "measured value")]); nucle.result("Gain", 2.0)'
PART = scripts.BRACKET
# What a careless AI does: a study with a drawing, and no value that can be changed.
PICTURE = '''
r_i = 0.5       # inner radius, m
wall_mm = 67.0
P_bar = 200.0   # inside pressure, bar
L = 4.0         # length, m
t = wall_mm / 1000
s = uei.sheet("Pressure vessel")
v = s.view("Section", (0, -1, 4, 1), box=(40, 80, 380, 260))
v.rect(0, r_i, L, t, layer="steel", part="wall"); v.rect(0, -r_i - t, L, t, layer="steel", part="wall")
v.dim((0, -r_i - t), (L, -r_i - t), -14, f"{L*1000:.0f}"); v.dim((L, r_i), (L, r_i + t), -10, f"{t*1000:.0f}")
v.text(2, 0, f"{P_bar:g} bar inside", anchor="middle")
s.done()
uei.result("Hoop stress", P_bar * 1e5 * r_i / t / 1e6, "MPa")
'''
SCHOOL = '''b = nucle.Building(x=[5]*6, y=[6, 3, 6], heights=[3.5]*4, open_spaces=[{"storey": 1, "x": (0, 10), "y": (0, 15)}], floor=3, corridor={"y": (6, 9)}, corridor_load=4, roof=1.5, wind=40, soil=100, water=1.5, stairs={"x": (25, 30), "y": (6, 9)}, title="School building")
b.report(); b.drawing(); b.show()'''
if __name__ == "__main__":
    N = key("good"); key("bad")
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 9932), Stand).serve_forever, daemon=True).start()
    env = os.environ | {"PORT": "8099", "UEI_MODEL_URL": "http://127.0.0.1:9932", "UEI_MODEL": "stand-in", "UEI_MODEL_KEY": "top-secret", "UEI_KEYS_URL": "http://127.0.0.1:9932/keys", **({"UEI_NUCLE_PROBLEMS": "3", "UEI_NUCLE_MESSAGES": "6"} if "--serve" not in sys.argv else {"UEI_NUCLE_PROBLEMS": "500", "UEI_NUCLE_MESSAGES": "500"})}
    env["NUCLE_CONNECTIONS"] = "[]"
    server = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, stdout=subprocess.DEVNULL)

    def call(path, body=None, who=None):
        try:
            with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8099" + path, None if body is None else json.dumps(body).encode(), {"Authorization": f"Bearer {who}"} if who else {})) as r: return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read())

    def follow(answer):
        assert answer[0] == 200, answer
        while (now := call(f"/api/chat?id={answer[1]['chat']}&from=0")[1])["busy"]: time.sleep(.1)
        return answer[1]["chat"], now["events"]
    ask = lambda text, who, **more: call("/api/chat", {"text": text, "from": "nucle", **more}, who)
    try:
        for _ in range(200):
            try: call("/api/about"); break
            except OSError: time.sleep(.3)
        if "--serve" in sys.argv: print("ready", token("person-1"), flush=True); server.wait()
        ada, ben = token("ada"), token("ben")
        # Only a pass that Firebase signed for Nucle opens the door
        now = int(time.time())
        for bad in (None, "", "a.b.c", "x", ada[:-6] + "AAAAAA", token("ada", "bad"), token("ada", kid="k2"), token("ada", alg="none"), token("ada", exp=now - 500), token("ada", aud="other"), token("ada", iss="https://securetoken.google.com/other"), token(""), token("ada", iat=now + 9000), ada.split(".")[0] + "." + ben.split(".")[1] + "." + ada.split(".")[2]):
            assert ask("explain", bad)[0] == 401, bad
        # A question that needs no design gets a written solution and nothing else
        one, e = follow(ask("explain why", ada))
        assert [x["kind"] for x in e] == ["draft", "run", "done", "verified", "answer"] and e[1]["checking"] and e[3]["text"] == "I solved it with an energy balance.", e
        assert e[-1]["text"] == "The answer in short." and e[-1]["solution"].startswith("## The idea") and "\\ce{A + 2B -> C}" in e[-1]["solution"], e
        first = next(q for q in seen if q["messages"][0]["content"].startswith("You are the checking")); assert "Heat of 4 kW" not in json.dumps(first), "the checker saw the solution before solving"
        system = seen[0]["messages"][0]["content"]; assert system.startswith("You are Nucle") and "nucle.Plant" in system and "Example" not in system and "<<" not in system and True
        # A design, with live values in the text, and the name on the drawing
        two, e = follow(ask("design it", ada)); kinds = [x["kind"] for x in e]; d = next(x for x in e if x["kind"] == "design")
        assert kinds == ["plan", "run", "design", "done", "draft", "run", "done", "verified", "answer"] and e[0]["find"].startswith("The size") and "[[Heat duty]]" in e[-1]["solution"], kinds
        # The one who checks a design first only hears what was chosen, and not what came out
        firsts = [q["messages"][1]["content"] for q in seen if q["messages"][0]["content"].startswith("You are the checking") and "design it" in q["messages"][1]["content"]]
        assert firsts and all("Process water flow = 12" in f and "Heat duty" not in f and "You do not see their results yet" in f for f in firsts), firsts[0][-900:]
        last = [q["messages"][-1]["content"] for q in seen if q["messages"][0]["content"].startswith("You are the checking")][-1]; assert "What their design gave in the software" in last and "Heat duty" in last
        assert e[0]["steps"][1] == "Configure the design in the plant simulator with the heat exchanger model and\nNucle parts", e[0]["steps"]
        words = json.dumps(d["show"]); assert "Nucle" in words and "UEI" not in json.dumps(e) and b"Not for construction" in base64.b64decode(next(f for f in d["files"] if f["name"].endswith(".dxf"))["data"])
        named = {s["name"] for s in d["show"] if s["kind"] in ("result", "step")} | {i["name"] for i in d["inputs"]}; assert {"Heat duty", "Shell diameter", "Tube length"} <= named, sorted(named)
        # A whole building, with a check for every part that was asked for, whose sizes can be changed on the drawing
        four, e = follow(ask("a school. Design the slabs, beams, columns, stairs and foundation.", token("civ"))); d = next(x for x in e if x["kind"] == "design"); checks = [i for i in d["show"] if i["kind"] == "check"]
        assert len(checks) > 18 and all(i["passed"] for i in checks) and sum(x["kind"] == "design" for x in e) == 1 and {"storey_height", "column_size", "slab_thickness"} <= {t.get("i") for s in d["show"] if s["kind"] == "sheet" for t in s["items"]}, [i["name"] for i in checks if not i["passed"]]
        plans = [s for s in d["show"] if s["kind"] == "sheet"]; marks = {t["s"] for s in plans for t in s["items"] if t["t"] == "text"}
        assert len(plans) >= 11 and {"ENTRANCE", "CORRIDOR", "UP", "GROUND FLOOR PLAN", "Scale 1:100", "FRONT ELEVATION", "C1", "01", "+3.500"} <= marks and any("-01" in m for m in marks), [s["title"] for s in plans]
        # Something that was only drawn becomes a design whose sizes can be changed on the drawing
        three, e = follow(ask("just a picture", token("dee"))); d = next(x for x in e if x["kind"] == "design"); keys = {i["key"]: i for i in d["inputs"]}
        assert {i["name"] for i in d["inputs"]} == {"Inner radius", "Wall", "Inside pressure", "Length"} and keys["wall"]["unit"] == "mm", d["inputs"]
        on = {t["s"]: t.get("i") for s in d["show"] if s["kind"] == "sheet" for t in s["items"] if t["t"] == "text"}; assert on["4000"] == "length" and on["67"] == "wall" and on["200 bar inside"] == "inside_pressure", on
        _, e = follow(call("/api/edit", {"chat": three, "values": {"wall": 80}, "from": "nucle"}, token("dee"))); assert e[0]["effect"]["changed"][0]["to"] == 80 and any(t.get("s") == "80" for s in e[0]["show"] if s["kind"] == "sheet" for t in s["items"])
        # A mistake is found, corrected, and only then handed over. One that stays is said out loud.
        _, e = follow(ask("a tricky one", ben)); assert [x["kind"] for x in e if not x.get("checking")] == ["draft", "draft", "verified", "answer"] and "mistake" not in e[-1]["solution"], [x["kind"] for x in e]
        _, e = follow(ask("a hopeless one", ben)); assert e[-1]["kind"] == "note" and e[-1]["bad"] and "does not agree" in e[-1]["text"], e[-1]
        # The old name never shows, and the AI does not meet it either
        assert "nucle.Plant" in system and "uei" not in system, "the AI still knows the old name"
        # Nobody can use another person's chat, and the PoC's page cannot either
        assert ask("mine", ben, chat=two)[0] == 404 and call("/api/chat", {"text": "x", "chat": two})[0] == 404 and call("/api/edit", {"chat": two, "values": {"tube_length": 3}})[0] == 404
        _, e = follow(call("/api/edit", {"chat": two, "values": {"tube_length": 3.0}, "from": "nucle"}, ada)); assert e[0]["version"] == 2
        assert e[0]["change"] == "Tube length 4 to 3 m" or e[0]["change"].startswith("Tube length"), e[0]["change"]
        assert "[[Heat duty]]" in e[0]["solution"] and e[0]["from"] == 1, "a version keeps its solution"
        # Going back and changing something else throws nothing away
        assert call("/api/back", {"chat": two, "version": 1}, ada)[0] == 200
        _, e = follow(call("/api/edit", {"chat": two, "values": {"tube_length": 5.0}, "version": 1, "from": "nucle"}, ada)); assert (e[0]["version"], e[0]["from"]) == (3, 1)
        kept = call(f"/api/save?id={two}")[1]; again, e = follow(call("/api/open", {"saved": kept, "from": "nucle"}, ada)); assert [x["kind"] for x in e] == ["versions", "design"]
        assert [(v["version"], v["from"]) for v in e[0]["list"]] == [(1, 0), (2, 1), (3, 1)] and e[1]["version"] == 3 and e[1]["solution"], e[0]
        length = lambda d: next(i["value"] for i in d["inputs"] if i["key"] == "tube_length")
        _, e = follow(call("/api/edit", {"chat": again, "values": {}, "version": 2, "again": True, "from": "nucle"}, ada)); assert e[0]["version"] == 2 and length(e[0]) == 3 and e[0]["effect"] is None
        _, e = follow(call("/api/edit", {"chat": again, "values": {}, "version": 1, "again": True, "from": "nucle"}, ada)); assert e[0]["version"] == 1 and length(e[0]) not in (3, 5)
        old = json.loads(kept["body"]); size = len(kept["body"]); assert size < 120_000, size
        # Things on the diagrams can be moved by hand or by words. That is a version too, and it stays with the later ones.
        eve = token("eve"); four, e = follow(ask("a plant", eve)); d = next(x for x in e if x["kind"] == "design")
        # A block flow diagram comes with every plant, and stands in the text where the AI typed one with characters
        assert d["show"][next(i for i, s in enumerate(d["show"]) if s["kind"] == "sheet")]["title"] == "Methanol plant, block flow diagram" and "[[Diagram: Methanol plant, block flow diagram]]" in e[-1]["solution"] and "-->" not in e[-1]["solution"], e[-1]
        about = {s["title"].split(", ")[1]: s["about"] for s in d["show"] if s["kind"] == "sheet" and s.get("about")}; pfd = about["process flow diagram"]
        assert pfd["in 1"]["name"] == "Synthesis gas" and "inputs" not in pfd["in 1"] and pfd["9"]["inputs"] == ["loop_pressure", "purge"] and pfd["1"]["facts"] != pfd["5"]["facts"] and pfd["S-101"]["inputs"] == ["purge"], pfd
        _, x = follow(ask("tuning of a loop", eve)); assert [i["kind"] for i in x if not i.get("checking")] == ["run", "design", "done", "draft", "verified", "answer"] and "[[Diagram: Temperature control loop]]" in x[-1]["solution"] and "-->" not in x[-1]["solution"], x
        assert d["layout"] is None and any(s.get("free") for s in d["show"])
        put = lambda to, layout, who=eve, chat=four, base=1: call("/api/arrange", {"chat": chat, "version": base, "to": to, "at": 5, "layout": layout, "from": "nucle"}, who)
        mine = {"P&ID 1": {"m": {"K-101": [20, 0]}, "r": {"1003": {"p": [[1, 2], [3, 2]], "e": [[0, 0], [0, 0]]}}}}
        assert put(2, mine)[0] == 200 and put(2, mine)[0] == 200 and put(4, mine)[0] == 400 and put(1, mine)[0] == 400 and put(3, mine, ben)[0] == 404 and put(3, {"a": {"m": {"b": [1, "x"]}}})[0] == 400 and put(3, [1])[0] == 400
        _, e = follow(ask("move it up", eve, chat=four)); m = next(x for x in e if x["kind"] == "arranged"); assert (m["version"], m["from"], m["by"]) == (3, 2, "Nucle") and m["layout"]["P&ID 1"]["m"]["K-101"] == [30, 12] and m["layout"]["flow diagram"]["s"]["2"] == [0, 9] and "r" in m["layout"]["P&ID 1"], m
        told = [q for q in seen if q["messages"][-1]["role"] == "tool" and not q["messages"][0]["content"].startswith("You are the checking")][-1]["messages"][-1]["content"]; assert "Moved." in told and "K-101 (" in told, told
        _, e = follow(ask("move nowhere", eve, chat=four)); assert not any(x["kind"] == "arranged" for x in e)
        _, e = follow(call("/api/edit", {"chat": four, "values": {"purge": 6}, "from": "nucle"}, eve)); assert e[0]["version"] == 4 and e[0]["layout"] == m["layout"]
        kept = call(f"/api/save?id={four}")[1]; five, e = follow(call("/api/open", {"saved": kept, "from": "nucle"}, eve)); assert e[1]["layout"] == m["layout"] and [v["change"] for v in e[0]["list"]][1:3] == ["Moved things on the drawing"] * 2
        _, e = follow(call("/api/edit", {"chat": five, "values": {}, "version": 2, "again": True, "from": "nucle"}, eve)); assert e[0]["layout"] == mine
        # Measured data from a file: the model is matched to them, and stays so after the project is opened again
        fay = token("fay"); assert ask("measured", fay, files=[{"name": "x", "text": "1" * 300_000}])[0] == 413 and ask("measured", fay, files="x")[0] == 400
        six, e = follow(ask("measured", fay, files=[{"name": "../step test.csv", "text": MEASURED}])); assert sum(x["kind"] == "design" for x in e) == 1; d = next(x for x in e if x["kind"] == "design"); found = {i["name"]: i["value"] for i in d["inputs"]}
        assert abs(found["Gain"] - 2.4) < .05 and abs(found["Time constant"] - 9) < .5 and abs(found["Dead time"] - 4) < .3, found
        assert "'Temperature, °C': 121 numbers from" in json.dumps(seen[-1], ensure_ascii=False) or any("121 numbers" in json.dumps(q) for q in seen); assert [c["passed"] for c in d["show"] if c["kind"] == "check"] == [True, True]
        kept = call(f"/api/save?id={six}")[1]; seven, e = follow(call("/api/open", {"saved": kept, "from": "nucle"}, fay)); assert e[1]["kind"] == "design"
        _, e = follow(call("/api/edit", {"chat": seven, "values": {"gain": 3}, "from": "nucle"}, fay)); assert e[0]["effect"]["failed"] == ["The model follows the measured data"], e[0]["effect"]
        # A photo of a question: it is read into words that stay, and the one who solves and the one who checks both see the picture itself
        photo, gil = "data:image/jpeg;base64," + base64.b64encode(bytes(range(256)) * 40 + b"\xba\xe8\xa2" * 9).decode(), token("gil")
        for bad in ("x", [1], [{"name": "a", "data": "https://example.com/a.jpg"}], [{"name": "a", "data": "data:text/html;base64,AAAA"}]): assert ask("explain", gil, pictures=bad)[0] == 400, bad
        assert ask("explain", gil, pictures=[{"name": "a", "data": photo}] * 7)[0] == 413
        before = len(seen); eight, e = follow(ask("explain", gil, pictures=[{"name": "photo.jpg", "data": photo}])); assert [x["kind"] for x in e][:2] == ["run", "done"] and e[0]["title"] == "Read photo.jpg" and e[-1]["kind"] == "answer", e[:3]
        new = seen[before:]; look = [q for q in new if isinstance(q["messages"][1]["content"], list)]; assert len(look) == len(new) and all(q["messages"][1]["content"][1]["image_url"]["url"] == photo for q in look)
        assert "[unclear: 45 or 46]" in new[1]["messages"][1]["content"][0]["text"] and "Begin the written solution with the question" in new[1]["messages"][1]["content"][0]["text"]
        before = len(seen); follow(ask("explain part two", gil, chat=eight)); assert all(isinstance(q["messages"][-1]["content"], (str, type(None))) for q in seen[before:]) and "45 or 46" in json.dumps(seen[before]) and "base64" not in json.dumps(seen[before])
        kept = call(f"/api/save?id={eight}")[1]; assert "photo - what Nucle read.txt" in kept["body"] and "base64" not in kept["body"]
        # The daily limits: problems first, then all messages
        follow(ask("explain again", ada)); no = ask("explain once more", ada); assert no[0] == 429 and "3 new problems" in no[1]["error"], no
        for _ in range(3): follow(ask("explain more", ada, chat=one))
        assert ask("and more", ada, chat=one)[0] == 429 and ask("explain", token("cy"))[0] == 200
        print("Nucle's side passed")
    finally:
        server.terminate()

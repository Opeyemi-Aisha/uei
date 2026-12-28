"""The whole app, tried with a stand-in AI. The engineering programs are real. DWSIM is a stand-in that answers in DWSIM's own format.
Run inside the container: python tests/test_app.py        Add --serve to keep it open on port 8099 for the browser."""
import base64
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import scripts

seen, limited = [], [0]
DESIGNS = {"cool": ("Process water cooler", scripts.COOLER, ["Process", "Mechanical"], ["Work out the heat to move", "Size the exchanger", "Check it with a second method", "Draw it"], "The cooler is a **387 mm shell with 192 tubes**. It moves 1.5 MW with 24% spare area.\n\nTry longer tubes for a slimmer shell."),
           "warehouse": ("Warehouse portal frame", scripts.PORTAL, ["Structural"], ["Set out the frame", "Find the lightest steel sizes", "Check with CalculiX"], "The frame works with HEA 220 columns and IPE 300 rafters."),
           "hydrogen": ("Blue hydrogen plant", scripts.HYDROGEN, ["Process", "Chemical"], ["Balance the plant", "Draw the flow diagram"], "The plant needs about 92 MMSCFD of natural gas and captures 98% of the carbon. It makes its own steam."),
           "bracket": ("Wall bracket", scripts.BRACKET, ["Mechanical"], ["Find the lightest safe bracket"], "The bracket is safe."),
           "plate": ("Tension plate", scripts.PUMPBASE, ["Mechanical"], ["Model the plate"], "The stress peaks at the edge of the hole.")}


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def body(self): return json.loads(self.rfile.read(int(self.headers["Content-Length"])))


WEAK = 'a = uei.input("Size", 5, "mm")\nuei.plot("Load", [0, 1], {"N": [0, a]})\ns = uei.sheet("Weak"); s.text(50, 50, "x"); s.done()\nh = 5.0 * 1\nuei.check("Strong enough", h > 9)'


SLY = 'goal = uei.input("Must hold", GOAL, "kN")\nh = HOLDS * 1.0\nuei.result("Holds", h, "kN")\nuei.plot("Load", [0, 1], {"kN": [0, h]})\nuei.check("Strong enough", h >= goal, f"{h} against {goal}")\ns = uei.sheet("Sly"); s.text(50, 50, "x"); s.done()'


class Model(Quiet):
    def do_POST(self):
        q = self.body(); m = q["messages"]; seen.append((self.headers["Authorization"], q))
        words = [x for x in m if x["role"] == "user"][-1]["content"].split("\n\n[The design in the workspace")[0].split("\n\n[The person pointed")[0]
        if "busy" in words and q["model"] != "backup":
            self.send_response(503); self.end_headers(); return
        if "limit" in words and not limited[0]:
            limited[0] = 1; self.send_response(429); self.send_header("Retry-After", "1"); self.end_headers(); return
        self.send_response(200); self.end_headers()
        def send(**d): self.wfile.write(f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n".encode()); self.wfile.flush()
        def tool(name, **args):
            text = json.dumps(args)
            send(tool_calls=[{"index": 0, "id": "c1", "extra_content": {"google": {"thought_signature": "sig"}}, "function": {"name": name, "arguments": text[:40]}}]); send(tool_calls=[{"index": 0, "function": {"arguments": text[40:]}}])
        def talk(text):
            for w in text.split(" "): send(content=w + " ")
        done = [x for x in m if x["role"] == "tool"]
        d = next((v for k, v in DESIGNS.items() if k in words.lower()), None)
        if any("a sly one" in str(x["content"]) for x in m if x["role"] == "user"):
            tool("design", title="Sly", change="x", code=SLY.replace("GOAL", ["90", "7", "90"][len(done)]).replace("HOLDS", ["60", "60", "95"][len(done)])) if len(done) < 3 else talk("Done.")
        elif words.startswith("[Not finished"): tool("design", title="Weak", change="Stronger", code=WEAK.replace("h > 9", "h > 3")) if len(done) == 1 else talk("Now it is strong.")
        elif "too weak" in words: tool("design", title="Weak", change="First", code=WEAK) if not done else talk("It is fine as it is.")
        elif "unsure" in words and not done: tool("ask", message="The size depends on two things I do not know.", questions=[{"question": "How much water must be cooled?", "unit": "kg/s", "suggestion": "12"}, {"question": "Which matters more?", "options": ["Low cost", "Small size"], "suggestion": "Small size"}])
        elif "shorter" in words and not done: tool("design", title="Process water cooler", change="Tubes shortened to 2.44 m", values={"tube_length": 2.44})
        elif "four passes" in words and not done: tool("design", title="Process water cooler", change="Four tube passes", edits=[{"old": 'uei.input("Tube passes", 2,', "new": 'uei.input("Tube passes", 4,'}])
        elif "bad edit" in words and not done: tool("design", title="x", change="x", edits=[{"old": "not there", "new": "y"}])
        elif "move this hole" in words and not done: tool("design", title="Move hole", change="Upper hole moved up", edits=[{"old": "(-.4 * h, -.8 * h)", "new": "(-.33 * h, -.8 * h)"}])
        elif "secret" in words and not done: tool("run", title="Look", code="import os\nprint(open(f'/proc/{os.getppid()}/environ').read())")
        elif d and not done: tool("plan", disciplines=d[2], steps=d[3])
        elif d and len(done) == 1:
            talk("<think>hm</think>I will size this and check it."); tool("design", title=d[0], change="First version", code=d[1].replace("x.report()", "x.reprot()") if "mistake" in words else d[1])
        elif d and len(done) == 2 and "mistake" in words: tool("design", title=d[0], change="First version", code=d[1])
        else: talk(d[4] if d else "Done as you asked." if done else "It works because hot water gives its heat to cold water through the tube walls. <img src=x onerror=alert(1)>")


if __name__ == "__main__":
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 9931), Model).serve_forever, daemon=True).start()
    env = os.environ | {"PORT": "8099", "UEI_MODEL_URL": "http://127.0.0.1:9931", "UEI_MODEL": "vendor/stand-in:free", "UEI_OTHER_MODELS": "backup", "UEI_MODEL_KEY": "top-secret", "UEI_HOURLY_LIMIT": "500" if "--serve" in sys.argv else "20"}
    server = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, stdout=subprocess.DEVNULL)

    def call(path, body=None, raw=None):
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8099" + path, data)) as r: return r.status, r.read()
        except urllib.error.HTTPError as e: return e.code, e.read()

    def follow(status, made, stop_after=None):
        assert status == 200, made
        chat = json.loads(made)["chat"]
        for n in range(1200):
            now = json.loads(call(f"/api/chat?id={chat}&from=0")[1])
            if n == stop_after: call(f"/api/stop?id={chat}", {})
            if not now["busy"]: return chat, now["events"]
            time.sleep(.1)
    ask = lambda text, chat=None, **more: follow(*call("/api/chat", {"text": text, **({"chat": chat} if chat else {})}), **more)
    edit = lambda chat, values, **more: follow(*call("/api/edit", {"chat": chat, "values": values, **more}))[1]
    kinds = lambda e: [x["kind"] for x in e]
    result = lambda e, name: next(s["value"] for s in e["show"] if s["kind"] == "result" and s["name"] == name)
    passed = lambda e: all(s["passed"] for s in e["show"] if s["kind"] == "check")

    try:
        for _ in range(200):
            try: call("/api/about"); break
            except OSError: time.sleep(.3)
        if "--serve" in sys.argv: print("ready", flush=True); server.wait()
        for bad in ("/.env", "/server.py", "/prompt.txt", "/../server.py", "/%2e%2e/server.py", "/api/chat?id=x", "/api/save?id=x"): assert call(bad)[0] == 404, bad
        for good in ("/", "/style.css", "/app.js", "/vendor/report.ttf"): assert call(good)[0] == 200, good
        assert call("/api/chat", raw=b"nonsense")[0] == 400 and call("/api/chat", raw=b"[]")[0] == 400 and call("/api/chat", {"text": " "})[0] == 400 and call("/api/edit", {"chat": "none", "values": {}})[0] == 404 and call("/api/edit", {"values": {}})[0] == 400

        # A full design, with a mistake that the AI has to correct
        chat, e = ask("cool water with a mistake")
        assert kinds(e) == ["plan", "say", "run", "done", "run", "design", "done", "answer"] and not e[3]["ok"] and "reprot" in e[3]["error"], (kinds(e), e[3])
        d = e[5]; assert passed(d) and {"sheet", "mesh", "step", "table"} <= {s["kind"] for s in d["show"]} and any(f["name"].endswith(".dxf") for f in d["files"]) and len(d["inputs"]) == 9
        # The person changes a value: no AI call, and the results follow
        before = len(seen); e = edit(chat, {"tube_length": 2.44}); assert kinds(e) == ["design"] and e[0]["version"] == 2 and e[0]["by"] == "you" and result(e[0], "Shell diameter") > result(d, "Shell diameter") and len(seen) == before
        e = edit(chat, {"cooling_water_outlet": 75, "hot_inlet": 76}); assert kinds(e) == ["refused"] and "impossible" in e[0]["text"] or "cannot reach" in e[0]["text"], e
        # The AI changes it and keeps the person's value
        _, e = ask("make it with four passes", chat); d4 = next(x for x in e if x["kind"] == "design"); assert next(i for i in d4["inputs"] if i["key"] == "tube_length")["value"] == 2.44 and next(i for i in d4["inputs"] if i["key"] == "tube_passes")["value"] == 4 and d4["version"] == 3
        note = seen[-1][1]["messages"][-3 if len(seen[-1][1]["messages"]) > 4 else -1]; assert "tube_length" in str([m for m in seen[-1][1]["messages"] if m["role"] == "user"][-1])
        _, e = ask("bad edit please", chat); assert kinds(e) == ["answer"] and "found 0 times" in str(seen[-1][1]["messages"][-1])
        # Going back, then changing from there
        assert call("/api/back", {"chat": chat, "version": 1})[0] == 200; e = edit(chat, {"tube_length": 3.0}); assert e[0]["version"] == 2 and next(i for i in e[0]["inputs"] if i["key"] == "tube_passes")["value"] == 2
        # Save, forge, reopen
        saved = json.loads(call(f"/api/save?id={chat}")[1]); fake = {**saved, "body": saved["body"].replace("uei.input", "evil")}
        assert call("/api/open", {"saved": fake})[0] == 400 and call("/api/open", {"saved": None})[0] == 400
        again, e = follow(*call("/api/open", {"saved": saved})); assert kinds(e) == ["design"] and next(i for i in e[0]["inputs"] if i["key"] == "tube_length")["value"] == 3.0
        _, e = ask("make it shorter", again); assert next(x for x in e if x["kind"] == "design")["version"] == 2
        # Changing it from the drawing and with simple sentences: everything follows, without the AI
        def sizes(d): return {i["s"]: i for s in d["show"] if s["kind"] == "sheet" for i in s["items"] if "n" in i}
        chat, e = ask("a wall bracket"); d = next(x for x in e if x["kind"] == "design"); on = sizes(d)
        assert on["200"]["i"] == "arm_length" and on["150"]["i"] == "leg_height" and on["50"]["i"] == "bracket_width" and on["2 × Ø11"]["i"] == "bolt_hole_diameter" and on["16"]["i"] == "plate_thickness" and d["effect"] is None, on
        before = len(seen); _, e = ask("Make the arm 300 mm", chat); n = e[0]; assert kinds(e) == ["design", "answer"] and len(seen) == before and "300" in sizes(n) and result(n, "Mass") > result(d, "Mass") and n["effect"]["changed"][0]["to"] == 300 and "200 → **300**" in e[1]["text"], e[-1]
        _, e = ask("change the load to 3 kN and the width to 80 mm", chat); assert kinds(e) == ["design", "answer"] and len(seen) == before and "80" in sizes(e[0]) and len(e[0]["effect"]["changed"]) == 2
        e = edit(chat, {"plate_thickness": 12}); assert e[0]["effect"]["failed"] == ["Strong enough", "Stiff enough"] and "12" in sizes(e[0]) and not passed(e[0]), e[0]["effect"]
        _, e = follow(*call("/api/chat", {"text": "move this hole up", "spot": 'drawing "Wall bracket"; view "Side"', "chat": chat})); m = [x for x in seen[-1][1]["messages"] if x["role"] == "user"][-1]["content"]
        assert 'view "Side"' in m and next(x for x in e if x["kind"] == "design")["effect"]["changed"] == [] and next(x for x in e if x["kind"] == "design")["version"] == 5 and next(x for x in e if x["kind"] == "design")["title"] == "Wall bracket", kinds(e)
        assert call("/api/chat", {"text": "x", "spot": 5})[0] == 400
        # A new design that fails its own checks goes back to the AI, and only the good answer is shown
        _, e = ask("this is too weak"); assert kinds(e) == ["run", "design", "done", "run", "design", "done", "answer"] and "strong" in e[-1]["text"] and passed(e[4]), e
        # The requirement that the person gave cannot be lowered to make a check pass
        _, e = ask("a sly one that holds at least 90 kN"); assert kinds(e) == ["run", "design", "done", "run", "design", "done", "run", "design", "done", "answer"] and passed(e[-3]) and result(e[-3], "Holds") == 95, e
        sent = str([m for m in seen[-1][1]["messages"]]); assert "Never lower or drop a requirement" in sent, sent[-900:]
        # Asking, other fields, and safety
        _, e = ask("unsure cooler"); assert kinds(e) == ["ask"] and e[0]["questions"][1]["options"] == ["Low cost", "Small size"]
        for word in ("warehouse", "hydrogen", "plate"):
            _, e = ask(word); d = next(x for x in e if x["kind"] == "design"); assert passed(d), [s for s in d["show"] if s["kind"] == "check"]
        _, e = ask("secret"); assert "ermission" in str(e) and "top-secret" not in str(e), e
        _, e = ask("why, up to the limit"); assert kinds(e) == ["answer"]
        _, e = ask("why, while the first AI is busy"); assert kinds(e) == ["answer"] and seen[-1][1]["model"] == "backup"
        _, e = ask("plate", stop_after=8); assert e[-1] == {"kind": "note", "text": "Stopped.", "bad": False}, e[-1]
        assert seen[-1][0] == "Bearer top-secret" and any("thought_signature" in str(s[1]["messages"]) for s in seen)
        while (last := call("/api/chat", {"text": "x"})[0]) in (200, 503): time.sleep(.3)
        assert last == 429 and all(b"top-secret" not in call(p)[1] for p in ("/", "/app.js", "/api/about"))
        print("The whole app passed")
    finally:
        server.terminate()

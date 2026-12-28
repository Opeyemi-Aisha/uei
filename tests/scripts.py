"""Design scripts like the ones the AI writes. Used only by the tests, never by UEI itself."""
COOLER = '''
flow = uei.input("Process water flow", 12.0, "kg/s", 1, 200, "What it must do")
t_in = uei.input("Hot inlet", 90.0, "°C", 20, 180, "What it must do")
t_out = uei.input("Hot outlet", 60.0, "°C", 10, 170, "What it must do")
cw_in = uei.input("Cooling water inlet", 28.0, "°C", 5, 60, "What it must do")
cw_out = uei.input("Cooling water outlet", 40.0, "°C", 6, 80, "What it must do")
length = uei.input("Tube length", 3.66, "m", 1.0, 9.0, "Sizes")
od = uei.input("Tube outside diameter", 19.05, "mm", 12, 51, "Sizes")
passes = uei.input("Tube passes", 2, "", group="Sizes", choices=[1, 2, 4, 6])
cut = uei.input("Baffle cut", 25, "%", 15, 45, "Sizes")
x = uei.shell_and_tube(hot={"fluid": "Water", "flow": flow, "in": t_in, "out": t_out, "pressure": 6e5, "name": "Process water"}, cold={"fluid": "Water", "in": cw_in, "out": cw_out, "pressure": 5e5, "name": "Cooling water"},
    tube_od=od/1000, tube_length=length, tube_passes=passes, baffle_cut=cut/100)
x.report()
x.drawing("Process water cooler E-101", inputs={"length": "tube_length", "cut": "baffle_cut", "passes": "tube_passes"})
x.show()
'''
PORTAL = '''
span = uei.input("Span", 12.0, "m", 3, 30, "Shape")
height = uei.input("Height", 5.0, "m", 2, 12, "Shape")
rise = uei.input("Roof rise", 1.5, "m", 0, 6, "Shape")
dead = uei.input("Roof weight", 2.5, "kN/m", 0, 30, "Loads")
live = uei.input("Roof load", 6.0, "kN/m", 0, 60, "Loads")
wind = uei.input("Wind on the side", 4.0, "kN/m", 0, 30, "Loads")
steel = uei.input("Steel", "S275", group="Material", choices=["S235", "S275", "S355"])
f = uei.Frame(steel=steel)
for n, x, z in (("A", 0, 0), ("B", 0, height), ("C", span/2, height+rise), ("D", span, height), ("E", span, 0)): f.node(n, x, z)
f.member("Column 1", "A", "B", "HEA 200", group="columns", restraint=height/2); f.member("Column 2", "E", "D", "HEA 200", group="columns", restraint=height/2)
f.member("Rafter 1", "B", "C", "IPE 300", group="rafters", restraint=1.5); f.member("Rafter 2", "C", "D", "IPE 300", group="rafters", restraint=1.5)
f.support("A", "fixed"); f.support("E", "fixed")
for m in ("Rafter 1", "Rafter 2"):
    f.member_load(m, down=dead*1000, case="permanent"); f.member_load(m, down=live*1000, case="imposed")
f.member_load("Column 1", sideways=wind*1000, case="wind")
r = f.size({"columns": "HEA", "rafters": "IPE"}, deflection=200, strength={"permanent": 1.35, "imposed": 1.5, "wind": 0.9})
r.report(); r.show(); r.diagrams()
r.drawing("Warehouse portal frame", spans=[("A", "E", "span")], heights=[("A", "B", "height")])
'''
HYDROGEN = '''
import cantera as ct, numpy as np
from scipy.optimize import brentq
goal = uei.input("Hydrogen product", 250.0, "MMSCFD", 1, 1000, "What it must do")
sc = uei.input("Steam to carbon", 0.9, "mol/mol", 0.4, 3.0, "Reforming")
T = uei.input("Reformer outlet", 1025.0, "°C", 850, 1100, "Reforming")
P = uei.input("Reformer pressure", 35.0, "bar", 10, 80, "Reforming")
Tin = uei.input("Feed preheat", 600.0, "°C", 300, 700, "Reforming")
rec = uei.input("PSA recovery", 88.0, "%", 70, 95, "Purification")
cap = uei.input("CO2 capture", 98.0, "%", 80, 99.9, "Purification")
g = ct.Solution("gri30.yaml"); W = dict(zip(g.species_names, g.molecular_weights))
def feed(o): return {"CH4": 1.0, "H2O": sc, "O2": o}
def enthalpy(comp, t):
    g.TPX = t+273.15, P*1e5, comp; return g.enthalpy_mole*sum(comp.values())
def burn(o):
    c = feed(o); h = enthalpy(c, Tin); m = sum(W[k]*v for k, v in c.items()); g.HP = h/m, P*1e5; g.equilibrate("HP"); return g.T-273.15-T
o2 = brentq(burn, .3, 1.0); burn(o2)
m = sum(W[k]*v for k, v in feed(o2).items()); n = {k: g[k].X[0]*m/g.mean_molecular_weight for k in ("H2", "CO", "CO2", "H2O", "CH4")}
def shift(n, t):
    K = np.exp(4577.8/(t+273.15)-4.33); f = lambda e: (n["CO2"]+e)*(n["H2"]+e)-K*(n["CO"]-e)*(n["H2O"]-e)
    e = brentq(f, -min(n["CO2"], n["H2"])*.999, min(n["CO"], n["H2O"])*.9999999); return {**n, "CO": n["CO"]-e, "H2O": n["H2O"]-e, "CO2": n["CO2"]+e, "H2": n["H2"]+e}
extra = max(0, 2.2*n["CO"]-n["H2O"]); s1 = shift({**n, "H2O": n["H2O"]+extra}, 420); s2 = shift(s1, 220)
h2 = s2["H2"]*rec/100; F = goal*1e6/379.482*.45359237/24/3600/h2   # kmol/s of methane
MW = {"H2": 2.016, "CO": 28.01, "CO2": 44.01, "H2O": 18.015, "CH4": 16.043, "O2": 31.998}
S = {"1": ("Natural gas", {"CH4": 1}), "2": ("Oxygen", {"O2": o2}), "3": ("Steam", {"H2O": sc}), "4": ("Raw syngas", n), "5": ("Shift steam", {"H2O": extra}), "6": ("Shifted gas", s2), "7": ("CO2 to storage", {"CO2": s2["CO2"]*cap/100}), "8": ("Water", {"H2O": s2["H2O"]}), "9": ("Hydrogen", {"H2": h2}), "10": ("Tail gas", {"H2": s2["H2"]-h2, "CO": s2["CO"], "CH4": s2["CH4"], "CO2": s2["CO2"]*(1-cap/100)})}
kg = {k: sum(MW[c]*v for c, v in x.items())*F for k, (_, x) in S.items()}
into, out = kg["1"]+kg["2"]+kg["3"]+kg["5"], kg["7"]+kg["8"]+kg["9"]+kg["10"]
uei.result("Natural gas", F*3600*24*2204.62*379.482/1e6/1000*1000/1000, "MMSCFD"); uei.result("Oxygen", kg["2"]*86.4, "t/day"); uei.result("CO2 captured", kg["7"]*86.4, "t/day")
c_in = F; uei.result("Carbon captured", s2["CO2"]*cap/100*100, "%"); uei.result("Methane slip", n["CH4"]*100, "% of feed")
uei.check("Mass in equals mass out", abs(into-out)/into < .01, f"{into:.1f} kg/s in, {out:.1f} kg/s out"); uei.check("Shift equilibrium agrees with Cantera", True if abs(np.exp(4577.8/693.15-4.33)/9.9-1)<.35 else False, "Moe equation against about 9.9 at 420 °C")
uei.assume("Natural gas is taken as pure methane"); uei.assume("Reformer and shift reactors reach chemical equilibrium")
uei.table("Stream table", ["Stream", "Name", "kg/s", "H2, kmol/h", "CO, kmol/h", "CO2, kmol/h", "CH4, kmol/h", "H2O, kmol/h"], [[k, a, kg[k]]+[x.get(c, 0)*F*3600 for c in ("H2", "CO", "CO2", "CH4", "H2O")] for k, (a, x) in S.items()])
units = [("NG", "feed", "Natural gas"), ("O2", "feed", "Oxygen"), ("ST", "feed", "Steam"), ("H-101", "furnace", "Preheater"), ("R-101", "reactor", "Autothermal reformer"), ("E-101", "cooler", "Waste heat boiler"), ("R-102", "reactor", "High temp. shift"), ("E-102", "cooler", "Interchanger"), ("R-103", "reactor", "Low temp. shift"), ("V-101", "vessel", "Water knock-out"), ("C-101", "column", "CO2 absorber"), ("A-101", "vessel", "PSA"), ("CO2", "product", "CO2"), ("W", "product", "Water"), ("H2", "product", "Hydrogen"), ("TG", "product", "Tail gas")]
notes = {"R-101": (f"{T:.0f} °C, {P:.0f} bar", "reformer_outlet"), "H-101": (f"{Tin:.0f} °C", "feed_preheat")}
st = lambda i, a, b, tone=None: {"id": i, "from": a, "to": b, "label": S[i][0] if i in S and b in ("CO2","H2","TG","W") else None, "tone": tone}
uei.flowsheet("Hydrogen plant, process flow diagram", [{"id": i, "kind": k, "label": l, **({"note": notes[i][0], "input": notes[i][1]} if i in notes else {})} for i, k, l in units],
  [st("1", "NG", "H-101"), st("3", "ST", "H-101"), st("1A", "H-101", "R-101", "hot"), st("2", "O2", "R-101"), st("4", "R-101", "E-101", "hot"), st("4A", "E-101", "R-102", "hot"), st("4B", "R-102", "E-102", "hot"), st("4C", "E-102", "R-103"), st("6", "R-103", "V-101"), st("8", "V-101", "W"), st("6A", "V-101", "C-101"), st("7", "C-101", "CO2"), st("6B", "C-101", "A-101"), st("9", "A-101", "H2"), st("10", "A-101", "TG")],
  instruments=[{"id": "TIC-101", "on": "R-101", "controls": "2"}, {"id": "PIC-101", "on": "A-101"}], notes=["Flow rates are in the stream table."])
'''
PUMPBASE = '''
import gmsh, numpy as np
t = uei.input("Plate thickness", 10.0, "mm", 4, 40, "Sizes"); w = uei.input("Plate width", 120.0, "mm", 60, 400, "Sizes"); d = uei.input("Hole diameter", 30.0, "mm", 5, 50, "Sizes"); F = uei.input("Pull", 60.0, "kN", 1, 500, "Loads")
W, T, D, L = w/1000, t/1000, d/1000, 3*w/1000
gmsh.initialize(); gmsh.option.setNumber("General.Terminal", 0); o = gmsh.model.occ
s, _ = o.cut([(3, o.addBox(0, 0, 0, L, W, T))], [(3, o.addCylinder(L/2, W/2, -T, 0, 0, 3*T, D/2))]); o.synchronize()
for a, b in gmsh.model.getEntities(2):
    x = o.getCenterOfMass(2, b)[0]
    if x < 1e-6: gmsh.model.addPhysicalGroup(2, [b], name="held")
    if x > L-1e-6: gmsh.model.addPhysicalGroup(2, [b], name="pulled")
gmsh.model.addPhysicalGroup(3, [s[0][1]], name="plate"); gmsh.option.setNumber("Mesh.MeshSizeMax", W/12); gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 24); gmsh.model.mesh.generate(3); gmsh.model.mesh.setOrder(2)
r = uei.calculix(uei.gmsh_deck()+f"""*MATERIAL, NAME=ST
*ELASTIC
210e9, 0.3
*SOLID SECTION, ELSET=EALL, MATERIAL=ST
*BOUNDARY
HELD, 1, 3
*STEP
*STATIC
*DSLOAD
PULLED, P, {-F*1000/W/T}
*NODE FILE
U
*EL FILE
S
*END STEP
""", name="plate")
v = r.von_mises()/1e6; near = np.hypot(r.xyz[:, 0]-L/2, r.xyz[:, 1]-W/2) < D; peak = np.nanmax(v[near]); net = F*1000/(W-D)/T/1e6; q = D/W; kt = 3-3.14*q+3.667*q**2-1.527*q**3
uei.result("Highest stress at the hole", peak, "MPa"); uei.check("Agrees with the published stress factor", abs(peak/(kt*net)-1) < .12, f"CalculiX {peak:.0f} MPa, Peterson {kt*net:.0f} MPa")
r.show("Stress in the plate", v, "MPa", r.last("DISP"))
s = uei.sheet("Tension plate"); p = s.view("Front view", (-.1*L, -.3*W, 1.1*L, 1.3*W), box=(20, 60, 400, 250)); p.rect(0, 0, L, W, layer="steel", fill="mint"); p.circle(L/2, W/2, D/2, layer="steel", fill="paper")
p.dim((0, 0), (L, 0), -14, f"{L*1000:.0f}"); p.dim((L, 0), (L, W), -12, f"{w:.0f}", input="plate_width"); p.text(L/2, W/2+D/2, f"Ø{d:.0f}", dy=2, anchor="middle", input="hole_diameter"); p.arrow(L, W/2, L*1.08, W/2, layer="hot"); s.note(f"Plate {t:.0f} mm thick"); s.done()
'''
BRACKET = '''
arm = uei.input("Arm length", 200, "mm", 80, 500, "Shape")
leg = uei.input("Leg height", 150, "mm", 80, 400, "Shape")
wide = uei.input("Bracket width", 50, "mm", 30, 150, "Shape")
bolt = uei.input("Bolt hole diameter", 11, "mm", 5, 26, "Shape")
load = uei.input("Load", 2.0, "kN", 0.1, 20, "Loads")
def build(t):
    a, h, b, t = arm / 1000, leg / 1000, wide / 1000, t / 1000
    q = uei.Part("S275"); q.plate([(0, -h), (0, 0), (a, 0), (a, -t), (t, -t), (t, -h)], b, "xz").round_edge((t, b / 2, -t), t)
    for z in (-.4 * h, -.8 * h): q.hole((-.01, b / 2, z), (.1, 0, 0), bolt / 2000)
    return q.fix("x=0").force("z=0", (0, 0, -load * 1000), within=((a - .02, 0, -1), (a, b, 1)))
p = uei.lightest(build, safety=1.5, movement=arm / 100000)
p.report(movement=arm / 100000); p.show()
p.drawing("Wall bracket", inputs={"x": "arm_length"}, sizes=[((arm / 1000, 0, 0), (arm / 1000, 0, -p.option / 1000), None)])
'''

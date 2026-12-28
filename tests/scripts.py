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
G = uei.input("Hydrogen product", 250.0, "MMSCFD", 1, 1000, "What it must do"); goal = uei.input("Carbon captured, at least", 90.0, "%", 50, 98, "What it must do")
T = uei.input("Reformer outlet", 1025.0, "°C", 900, 1100, "Reforming"); sc = uei.input("Steam to carbon", 1.2, "mol/mol", 0.6, 3, "Reforming"); P = uei.input("Reformer pressure", 35.0, "bar", 15, 60, "Reforming")
cap = uei.input("CO2 removed by the absorber", 98.0, "%", 85, 99.9, "Purification"); rec = uei.input("PSA recovery", 89.0, "%", 75, 95, "Purification")
def build(p, T, sc, rec):
    gas = p.feed("Natural gas", {"CH4": .94, "C2H6": .04, "CO2": .01, "N2": .01}, 25, P + 4, 1000); carbon = gas["CH4"] + 2 * gas["C2H6"]; need = (sc + .9) * carbon
    hot_water = p.recycle("Hot boiler water", {"H2O": need}, T=200, P=P + 4); steam = p.recycle("Steam made in the plant", {"H2O": need}, T=390, P=P + 3.5); tail = p.recycle("Tail gas recycle", {"H2": 250, "CO": 40, "CH4": 40, "CO2": 30, "N2": 15}, T=100, P=P + 3.5)
    s1, s2 = p.split("S-101", steam, [sc / (sc + .9), .9 / (sc + .9)], label="Steam header", names=["Process steam", "Shift steam"])
    cold_feed = p.mix("M-101", [gas, s1, tail], label="Feed mixer"); warm = p.recycle("Warm feed", {**cold_feed.n}, T=370, P=cold_feed.P - .3)
    s = p.heat("H-101", warm, 600, by="fired", label="Feed heater"); s = p.autothermal("R-101", s, T, input="reformer_outlet")
    x = p.exchange("E-101", s, hot_water, cold_out=390, label="Process steam boiler", cold_name="Steam made in the plant"); p.close("Steam made in the plant", x.cold)
    x = p.exchange("E-102", x.hot, cold_feed, hot_out=330, label="Feed preheater", cold_name="Warm feed"); p.close("Warm feed", x.cold); s = x.hot
    s = p.reactor("R-102", [s, s2], reactions=["CO + H2O = CO2 + H2"], approach=15, label="High temperature shift"); s = p.heat("E-103", s, 205, by="steam raising", label="Shift boiler", steam_bar=10)
    s = p.reactor("R-103", s, reactions=["CO + H2O = CO2 + H2"], approach=10, label="Low temperature shift")
    water = p.recycle("Recovered water", {"H2O": .4 * need}, T=40, P=P + 1)
    w = p.pump("P-101", p.mix("M-102", [water, p.feed("Make-up water", {"H2O": 1}, 25, P + 1, max(need - water.total, 1))], label="Boiler water tank"), P + 4.4, label="Boiler feed pump")
    x = p.exchange("E-104", s, w, cold_out=200, label="Boiler water heater", cold_name="Hot boiler water"); p.close("Hot boiler water", x.cold)
    s = p.heat("E-105", x.hot, 130, by="reboiler", label="Solvent reboiler"); s = p.heat("E-106", s, 40, by="cooling water", label="Product cooler")
    v = p.flash("V-101", s, label="Water knock-out", liquid_name="Condensate"); out, back = p.split("S-102", v.liquid, [.03, .97], label="Blowdown", names=["Blowdown", "Recovered water"]); p.product("Blowdown water", out); p.close("Recovered water", p.pump("P-102", back, P + 1, label="Condensate pump"))
    c = p.separate("C-101", v.gas, {"CO2": cap/100}, removed_P=1.8, heat=1.2, power=30, label="CO2 absorber", removed_name="CO2", rest_name="Raw hydrogen"); p.product("CO2 to storage", p.compress("K-101", c.removed, 150, label="CO2 compressor"))
    a = p.separate("A-101", c.rest, {"H2": rec/100}, kind="psa", P=1.4, removed_P=P - 6, label="Hydrogen PSA", removed_name="Hydrogen", rest_name="Tail gas"); p.product("Hydrogen product", a.removed)
    f = p.share_fuel("S-103", a.rest); p.close("Tail gas recycle", p.compress("K-102", f.rest, P + 3.5, label="Tail gas compressor")); p.burn("F-101", [f.fuel], makeup={"CH4": 1}); p.scale(a.removed, "H2", G, "MMSCFD")
p = uei.Plant("Blue hydrogen plant", build, T=T, sc=sc, rec=rec)
p.report(main=p.stream("Hydrogen product"), captured=p.stream("CO2 to storage"), capture=goal, purity=99.9)
p.drawing(); p.show(sweeps=[("Effect of the reformer temperature", "T", [950, 975, 1000, 1025, 1050], {"Natural gas, MMSCFD": lambda q: q.stream("Natural gas").mmscfd}, "reformer outlet, °C", "MMSCFD")])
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
METHANOL = '''
P = uei.input("Loop pressure", 80, "bar", 50, 120, "Process"); n = uei.input("Methanol product", 1000, "t/day", 50, 10000, "What it must do"); purge = uei.input("Purge", 5, "%", 1, 30, "Process")
def build(p, P, purge):
    g = p.feed("Synthesis gas", {"H2": .68, "CO": .22, "CO2": .08, "CH4": .02}, 40, 25, 1000)
    g = p.compress("K-101", g, P, label="Make-up compressor")
    r = p.recycle("Loop gas", {"H2": 3000, "CO": 100, "CO2": 200, "CH4": 300}, T=45, P=P)
    s = p.mix("M-101", [g, r], label="Loop mixer"); s = p.heat("E-101", s, 225, by="steam", label="Loop heater")
    s = p.reactor("R-101", s, T=250, reactions=["CO + 2 H2 = CH3OH", "CO2 + H2 = CO + H2O"], approach=10, dp=3, label="Methanol reactor", input="loop_pressure")
    s = p.heat("E-102", s, 40, label="Condenser"); x = p.flash("V-101", s, gas_name="Loop gas"); p.product("Raw methanol", x.liquid)
    out, back = p.split("S-101", x.gas, [purge/100, 1-purge/100], label="Purge", names=["Purge gas", "Recycle gas"]); p.product("Purge gas", out)
    p.close("Loop gas", p.compress("K-102", back, P, label="Loop compressor")); p.scale(x.liquid, "CH3OH", n, "t/day")
p = uei.Plant("Methanol plant", build, P=P, purge=purge); p.report(); p.drawing(); p.show(sweeps=[("Effect of the purge", "purge", [2, 4, 6, 10, 15], {"Synthesis gas, t/h": lambda q: q.stream("Synthesis gas").mass/1000}, "purge, %", "t/h")])
'''

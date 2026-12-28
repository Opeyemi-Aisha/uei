"""Real runs of every program, compared with answers that are known in advance, and attempts to get out of the sandbox.
Run inside the container: python tests/test_software.py"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server
import scripts

CASES = {}
CASES["CalculiX and Gmsh: cantilever bending"] = '''
import gmsh, numpy as np
L,b,h,E,P=1.0,0.05,0.1,210e9,5000.
gmsh.initialize(); gmsh.option.setNumber("General.Terminal",0)
box=gmsh.model.occ.addBox(0,0,0,L,b,h); gmsh.model.occ.synchronize()
for d,t in gmsh.model.getEntities(2):
    x=gmsh.model.occ.getCenterOfMass(2,t)[0]
    if abs(x)<1e-6: gmsh.model.addPhysicalGroup(2,[t],name="fixed")
    if abs(x-L)<1e-6: gmsh.model.addPhysicalGroup(2,[t],name="tip")
    if abs(gmsh.model.occ.getCenterOfMass(2,t)[2]-h)<1e-6: gmsh.model.addPhysicalGroup(2,[t],name="top")
gmsh.model.addPhysicalGroup(3,[box],name="beam")
gmsh.option.setNumber("Mesh.MeshSizeMax",0.03); gmsh.model.mesh.generate(3); gmsh.model.mesh.setOrder(2)
mesh=uei.gmsh_deck()
p=P/(L*b)
r=uei.calculix(mesh+f"""*MATERIAL, NAME=STEEL
*ELASTIC
{E}, 0.3
*DENSITY
7850
*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL
*BOUNDARY
FIXED, 1, 3
*STEP
*STATIC
*DSLOAD
TOP, P, {p}
*NODE PRINT, NSET=FIXED, TOTALS=ONLY
RF
*NODE FILE
U
*EL FILE
S
*END STEP
*STEP
*FREQUENCY
3
*END STEP
""")
I=b*h**3/12; w=P/L; exact=w*L**4/(8*E*I)
d=r.steps[0]["DISP"][:,2].min(); f=0.5596*np.sqrt(E*I/(7850*b*h*L**4)); f=3.516/(2*np.pi)*np.sqrt(E*I/(7850*b*h*L**4)); f1=3.516/(2*np.pi)*np.sqrt(E*b**3*h/12/(7850*b*h*L**4))
uei.result("tip",-d*1e3,"mm"); uei.log(exact*1e3, r.frequencies, f1, f, len(r.xyz), r.dat[:300])
uei.check("tip deflection",bool(abs(-d/exact-1)<0.02)); uei.check("first frequency",bool(abs(r.frequencies[0]/f1-1)<0.02)); uei.check("tall frequency",bool(abs(r.frequencies[1]/f-1)<0.03))
uei.check("stress",bool(abs(np.nanmax(r.von_mises(0))/ (w*L*L/2*h/2/I)-1)<0.35), str(np.nanmax(r.von_mises(0))/1e6)+" "+str(w*L*L/2*h/2/I/1e6))
r.show("Stress",r.von_mises(0)/1e6,"MPa",r.steps[0]["DISP"])
'''
CASES["CalculiX: column buckling"] = '''
import numpy as np
L,a,E=2.0,0.04,200e9
n=20
deck="*NODE, NSET=NALL\\n"+"\\n".join(f"{i+1},0,0,{L*i/(2*n)}" for i in range(2*n+1))+"\\n*ELEMENT, TYPE=B32R, ELSET=COL\\n"+"\\n".join(f"{i+1},{2*i+1},{2*i+2},{2*i+3}" for i in range(n))
deck+=f"""
*MATERIAL, NAME=S
*ELASTIC
{E}, 0.3
*BEAM SECTION, ELSET=COL, MATERIAL=S, SECTION=RECT
{a}, {a}
1., 0., 0.
*BOUNDARY
1, 1, 6
*STEP
*BUCKLE
2
*CLOAD
{2*n+1}, 3, -100.
*NODE FILE
U
*END STEP
"""
r=uei.calculix(deck); exact=np.pi**2*E*a**4/12/(4*L*L)
uei.log(r.buckling_factors, exact); uei.check("Euler load",bool(abs(100*r.buckling_factors[0]/exact-1)<0.02))
r.show("Buckled shape",displacement=r.last("DISP"))
'''
CASES["CalculiX: heat through a wall"] = '''
import gmsh, numpy as np
gmsh.initialize(); gmsh.option.setNumber("General.Terminal",0)
box=gmsh.model.occ.addBox(0,0,0,.2,.05,.05); gmsh.model.occ.synchronize()
for d,t in gmsh.model.getEntities(2):
    x=gmsh.model.occ.getCenterOfMass(2,t)[0]
    if x<1e-6: gmsh.model.addPhysicalGroup(2,[t],name="hot")
    if x>.2-1e-6: gmsh.model.addPhysicalGroup(2,[t],name="cool")
gmsh.model.addPhysicalGroup(3,[box],name="wall"); gmsh.option.setNumber("Mesh.MeshSizeMax",0.02); gmsh.model.mesh.generate(3)
r=uei.calculix(uei.gmsh_deck()+"""*MATERIAL, NAME=M
*CONDUCTIVITY
16.
*SOLID SECTION, ELSET=EALL, MATERIAL=M
*INITIAL CONDITIONS, TYPE=TEMPERATURE
NALL, 20.
*STEP
*HEAT TRANSFER, STEADY STATE
*BOUNDARY
HOT, 11, 11, 400.
*FILM
*NODE FILE
NT
*END STEP
""".replace("*FILM\\n","*SFILM\\nCOOL, F, 20., 25.\\n") if False else uei.gmsh_deck()+"""*MATERIAL, NAME=M
*CONDUCTIVITY
16.
*SOLID SECTION, ELSET=EALL, MATERIAL=M
*STEP
*HEAT TRANSFER, STEADY STATE
*BOUNDARY
HOT, 11, 11, 400.
COOL, 11, 11, 20.
*NODE FILE
NT
*END STEP
""")
T=r.last("NDTEMP"); m=r.nearest(.1,0,0); uei.check("linear profile",bool(np.abs(T-(400-1900*r.xyz[:,0])).max()<0.01)); r.show("Temperature",T,"°C")
'''
CASES["ngspice: RC charging and filter"] = '''
import numpy as np
t,=uei.ngspice("V1 in 0 PULSE(0 5 0 1n 1n 1 2)\\nR1 in out 1k\\nC1 out 0 1u IC=0\\n.tran 10u 5m uic\\n.meas tran vmax MAX v(out)")
uei.check("charging curve",bool(np.abs(t["v(out)"]-5*(1-np.exp(-t["time"]/1e-3))).max()<0.02))
a,=uei.ngspice("filter\\nV1 in 0 AC 1\\nR1 in out 1k\\nC1 out 0 1u\\n.ac dec 40 1 100k",name="ac")
g=np.abs(a["v(out)"]); fc=np.interp(-1/np.sqrt(2),-g,a["frequency"]); uei.result("cut-off",fc,"Hz"); uei.check("cut-off",bool(abs(fc-159.155)<1))
try: uei.ngspice("bad\\nV1 a 0 1\\nD1 a 0 nomodel\\n.op"); uei.check("bad netlist refused",False)
except RuntimeError as e: uei.log(e); uei.check("bad netlist refused",True)
'''
CASES["EPANET: pipe from a reservoir"] = '''
import numpy as np
r=uei.epanet("""[JUNCTIONS]
 J1 0 100
[RESERVOIRS]
 R1 50
[PIPES]
 P1 R1 J1 1000 300 130 0 Open
[OPTIONS]
 Units LPS
 Headloss H-W
[TIMES]
 Duration 0
[END]
""")
hf=10.667*1000*0.1**1.852/(130**1.852*0.3**4.871)
uei.log(r["pressure"]["J1"],50-hf); uei.check("Hazen-Williams",bool(abs(r["pressure"]["J1"][0]-(50-hf))<0.05)); uei.check("velocity",bool(abs(r["velocity"]["P1"][0]-0.1/(np.pi*.0225))<0.01))
'''
CASES["OpenFOAM: channel flow and lid-driven cavity"] = '''
import numpy as np
common={"system/fvSchemes":"""ddtSchemes { default Euler; } gradSchemes { default Gauss linear; } divSchemes { default none; div(phi,U) Gauss linear; }
laplacianSchemes { default Gauss linear orthogonal; } interpolationSchemes { default linear; } snGradSchemes { default orthogonal; }""",
"system/fvSolution":"""solvers { p { solver PCG; preconditioner DIC; tolerance 1e-6; relTol 0.05; } pFinal { $p; relTol 0; } U { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-5; relTol 0; } }
PISO { nCorrectors 2; nNonOrthogonalCorrectors 0; pRefCell 0; pRefValue 0; }""","constant/transportProperties":"nu 0.01;"}
def mesh(L,H,nx,ny,walls): return f"""scale 1; vertices ((0 0 0) ({L} 0 0) ({L} {H} 0) (0 {H} 0) (0 0 0.1) ({L} 0 0.1) ({L} {H} 0.1) (0 {H} 0.1));
blocks (hex (0 1 2 3 4 5 6 7) ({nx} {ny} 1) simpleGrading (1 1 1)); boundary ({walls} sides {{ type empty; faces ((0 3 2 1) (4 5 6 7)); }} );"""
ctl=lambda end,dt:f"application icoFoam; startFrom startTime; startTime 0; stopAt endTime; endTime {end}; deltaT {dt}; writeControl adjustableRunTime; writeInterval {end/4}; writeFormat ascii; writePrecision 8;"
r=uei.openfoam({**common,"system/controlDict":ctl(20,0.02),"system/blockMeshDict":mesh(1,1,32,32,"lid { type wall; faces ((3 7 6 2)); } walls { type wall; faces ((0 4 7 3) (2 6 5 1) (1 5 4 0)); }"),
"0/U":"dimensions [0 1 -1 0 0 0 0]; internalField uniform (0 0 0); boundaryField { lid { type fixedValue; value uniform (1 0 0); } walls { type noSlip; } sides { type empty; } }",
"0/p":"dimensions [0 2 -2 0 0 0 0]; internalField uniform 0; boundaryField { lid { type zeroGradient; } walls { type zeroGradient; } sides { type empty; } }"},name="cavity")
U=r.field("U"); x,y,g=r.grid(U[:,0],65,65); mid=np.interp(0.4531,y,g[:,32]); uei.log("times",r.times,"u at centre",mid)
uei.check("matches Ghia 1982 at Re 100",bool(abs(mid+0.2109)<0.012),f"{mid:.4f} against -0.2109")
frames=[r.grid(np.hypot(*r.field("U",t)[:,:2].T),60,60)[2] for t in r.times[1:]]; uei.heatmap("Speed",x[:60],y[:60],frames=frames,times=r.times[1:])
try: uei.openfoam({**common,"system/controlDict":ctl(1,1),"system/blockMeshDict":"nonsense"},name="bad"); uei.check("bad case refused",False)
except RuntimeError as e: uei.log(e); uei.check("bad case refused",True)
'''
CASES["Cantera and CoolProp"] = '''
import cantera as ct, CoolProp.CoolProp as CP
g=ct.Solution("gri30.yaml"); g.TPX=300,ct.one_atm,"CH4:1, O2:2, N2:7.52"; g.equilibrate("HP"); uei.result("flame",g.T,"K"); uei.check("methane flame",bool(abs(g.T-2226)<5))
uei.check("water boils",abs(CP.PropsSI("T","P",101325,"Q",0,"Water")-373.124)<0.01)
'''
CASES["Parts: against beam theory and a published stress concentration"] = '''
p = uei.Part("S275"); p.box((0, 0, 0), (1.0, .05, .1)).fix("x=0").force("x=1", (0, 0, -1000)); p.solve()
uei.check("cantilever movement", abs(p.movement / (1000 / (3 * 210e9 * .05 * .1 ** 3 / 12)) - 1) < .02, str(p.movement))
uei.check("reaction", abs(p.reaction[2] - 1000) < 5, str(p.reaction))
h = uei.Part("S275"); h.box((0, 0, 0), (.3, .1, .01)).hole((.15, .05, -.01), (0, 0, .03), .01).fix("x=0").force("x=0.3", (20000, 0, 0)); h.solve()
uei.check("stress beside a hole", abs(h.stress / 25e6 / 2.51 - 1) < .06, str(h.stress / 25e6))
'''
CASES["Parts: lightest bracket"] = '''
arm, load = uei.input("Arm length", 200, "mm", 80, 500), uei.input("Load", 2, "kN", .1, 20)
def build(t):
    a, b, t = arm / 1000, .05, t / 1000
    q = uei.Part("S275"); q.plate([(0, -.15), (0, 0), (a, 0), (a, -t), (t, -t), (t, -.15)], b, "xz").round_edge((t, b / 2, -t), t)
    q.hole((-.01, b / 2, -.06), (.08, 0, 0), .0055).hole((-.01, b / 2, -.12), (.08, 0, 0), .0055)
    return q.fix("x=0").force("z=0", (0, 0, -load * 1000), within=((a - .02, 0, -1), (a, b, 1)))
p = uei.lightest(build, safety=1.5, movement=arm / 100000)
uei.check("picked", p.option in (15, 16, 18), str(p.option)); uei.check("list first still works", uei.lightest([15, 25], build).option == 25)
p.report(movement=arm / 100000); p.show(); p.drawing("Wall bracket", inputs={"x": "arm_length"}, sizes=[((arm / 1000, 0, 0), (arm / 1000, 0, -p.option / 1000), None), ((0, 0, 0), (arm / 1000, 0, 0), None)])
'''
CASES["Frames: against closed-form answers"] = '''
import numpy as np
q, L, E = 10e3, 6.0, 210e9
f = uei.Frame(); f.node("A", 0); f.node("B", L); f.member("B1", "A", "B", "IPE 300"); f.support("A"); f.support("B", "roller"); f.member_load("B1", q)
r = f.solve(); s = f.members["B1"]["section"]; g = s.mass*9.81; m = r.members["B1"]
uei.check("sag", abs(m["sag"]/(5*(q+g)*L**4/384/E/s.Iy)-1) < 1e-6); uei.check("moment", abs(m["moment"]/((1.5*q+1.35*g)*L**2/8)-1) < 1e-6)
uei.check("published IPE 300", abs(s.Iy*1e8/8356-1) < .003 and abs(s.Wpy*1e6/628.4-1) < .003 and abs(s.Iz*1e8/603.8-1) < .003 and abs(s.It*1e8/20.12-1) < .02, f"{s.Iy*1e8} {s.Wpy*1e6} {s.Iz*1e8} {s.It*1e8}")
c = uei.Frame(); c.node("A", 0, 0); c.node("B", 0, 4); c.member("C", "A", "B", "HEA 200"); c.support("A", "fixed"); c.node_load("B", down=100e3)
k = c.solve(strength={"imposed": 1.0}); I = c.members["C"]["section"].Iy; uei.check("Euler", abs(k.stability/(np.pi**2*E*I/4/16/100e3)-1) < .01, str(k.stability))
t = uei.Frame(); t.node("A", 0); t.node("B", 4); t.node("C", 2, 2)
for n, a, b in (("1", "A", "C"), ("2", "C", "B"), ("3", "A", "B")): t.member(n, a, b, "SHS 60x4", kind="tie")
t.support("A"); t.support("B", "roller"); t.node_load("C", down=50e3); w = t.solve(strength={"imposed": 1.0}); uei.check("truss", abs(w.members["3"]["axial"]-25e3) < 1 and abs(w.members["1"]["axial"]+50e3/2**.5) < 1, str(w.members)); w.report()
'''
CASES["Plant simulator: heat recovery, own steam and three kinds of recycle"] = scripts.HYDROGEN.split("p.report(")[0] + """
gas = p.stream("Natural gas"); uei.log(gas.mmscfd, [f.name for f in p.feeds])
uei.check("every kilogram is accounted for", abs(sum(s.mass for s in p.feeds) / sum(s.mass for s in p.products) - 1) < 1e-4)
uei.check("less gas than without recovery", 85 < gas.mmscfd < 96, f"{gas.mmscfd}")
uei.check("steam is made, not bought", not any("team" in f.name for f in p.feeds))
f = p.unit("S-103").outs; uei.check("fuel just meets the heater", f[0].total > 0 and f[1].total > 0 and abs(p.unit("F-101").info.get("extra", 0)) < 1e-6)
uei.check("carbon captured", p.stream("CO2 to storage")["CO2"] / (gas["CH4"] + 2 * gas["C2H6"] + gas["CO2"]) > .95)
"""
VALUES = {"Plant simulator: a small purge typed as 0.5 stays 0.5": {"purge": .5}}
CASES["Plant simulator: a small purge typed as 0.5 stays 0.5"] = scripts.METHANOL.replace('"Purge", 5, "%", 1, 30', '"Purge", 5, "%", 0.1, 30').split("p.report(")[0] + """
uei.check("read as typed", purge == .5, str(purge)); uei.check("settles and balances", abs(sum(s.mass for s in p.feeds) / sum(s.mass for s in p.products) - 1) < 1e-4)
"""
CASES["Plant simulator: properties, equilibrium, combustion and a recycle"] = '''
import numpy as np, plants
near = lambda a, b, part=.01: bool(abs(a / b - 1) < part)
uei.check("heating value of methane and hydrogen", near(plants.heating_value("CH4"), 802300, .002) and near(plants.heating_value("H2"), 241820, .002))
uei.check("boiling heat of water at 100 °C", near(-plants.h_liquid("H2O", 373.15) / 18.015, 2257, .01), str(-plants.h_liquid("H2O", 373.15) / 18.015))
seen = {}
def build(p):
    a = p.feed("Steam", {"H2O": 1}, 400, 40, 1000); a = p.heat("E-1", a, 40, dp=0); seen["steam"] = -p.units[-1].heat
    b = p.feed("Wet gas", {"N2": .8, "H2O": .2}, 150, 2, 1000); b = p.heat("E-2", b, 40, dp=0); seen["dew"] = p.flash("V-1", b, dp=0).gas.x("H2O")
    c = p.feed("Air to compress", {"N2": .79, "O2": .21}, 25, 1, 1000); c = p.compress("K-1", c, 3, stages=1, efficiency=1); seen["hot"] = c.T
    f = p.feed("Fuel", {"CH4": 1}, 25, 1.5, 100); o = p.feed("Air", {"O2": 200, "N2": 752}, 25, 1.5, 952); f = p.reactor("R-1", [f, o], dp=0, species=["CH4", "O2", "N2", "CO2", "H2O", "CO", "H2", "NO"]); seen["flame"] = f.T
    w = p.feed("Gas", {"CO": 1, "H2O": 2}, 400, 20, 1000); w = p.reactor("R-2", w, T=400, reactions=["CO + H2O = CO2 + H2"], dp=0); seen["shift"] = w["CO2"] * w["H2"] / w["CO"] / w["H2O"]
    n = p.feed("Fresh gas", {"H2": 3, "N2": 1, "Ar": .02}, 40, 150, 1000); r = p.recycle("Loop", {"H2": 3000, "N2": 1000}, 40, 150)
    m = p.reactor("R-3", p.heat("H-3", p.mix("M-1", [n, r]), 420, by="electric", dp=0), T=420, reactions=["N2 + 3 H2 = 2 NH3"], dp=0); seen["ammonia"] = 100 * m.x("NH3"); m = p.heat("E-3", m, -20, dp=0); x = p.flash("V-2", m, dp=0); p.product("Ammonia", x.liquid)
    out, back = p.split("S-1", x.gas, [.03, .97]); p.product("Purge", out); p.close("Loop", back)
p = uei.Plant("Test", build); p.report(); p.drawing(); p.show()
uei.log(seen, p.rounds)
from CoolProp.CoolProp import PropsSI
real = (PropsSI("H", "T", 673.15, "P", 40e5, "Water") - PropsSI("H", "T", 313.15, "P", 40e5, "Water")) * 18.015 / 3.6e6
uei.check("steam to water agrees with the steam tables", near(seen["steam"], real, .01), f"{seen['steam']} {real}")
uei.check("water left in the gas is its vapour pressure", near(seen["dew"], PropsSI("P", "T", 313.15, "Q", 0, "Water") / 2e5, .001))
uei.check("air compressed three times without loss", near(seen["hot"] + 273.15, 298.15 * 3 ** (.2857), .01), str(seen["hot"]))
uei.check("flame of methane in air", bool(abs(seen["flame"] - 1950) < 30), str(seen["flame"]))
uei.check("shift constant at 400 °C", near(seen["shift"], 11.7, .12), str(seen["shift"]))
s = p.stream("Purge"); uei.check("argon only leaves with the purge", near(s["Ar"], p.stream("Fresh gas")["Ar"], .001))
uei.check("most of the gas becomes ammonia", bool(p.stream("Ammonia")["NH3"] > .85 * 2 * p.stream("Fresh gas")["N2"]))
def mixed(p): a, b = p.separate("C-1", p.feed("Gas", {"H2": 1, "CO2": 1}, 40, 20), {"CO2": .9})
def twice(p): g = p.feed("Gas", {"CH4": 1}, 40, 2); p.burn("F-1", [g], duty=1); p.product("Gas out", g)
def falling(p):
    x = p.flash("V-1", p.heat("E-1", p.mix("M-1", [p.feed("Gas", {"H2": 1, "H2O": 1}, 40, 20), p.recycle("Loop", {"H2": 10}, 40, 20)]), 30)); p.product("Water", x.liquid)
    out, back = p.split("S-1", x.gas, [.2, .8]); p.product("Out", out); p.close("Loop", back)
def low(p): p.separate("A-1", p.feed("Gas", {"H2": 9, "CO": 1}, 40, 30), {"H2": .9}, kind="psa", removed_P=1.5)
def unlit(p): p.product("Out", p.heat("H-1", p.feed("Gas", {"H2": 1}, 40, 20), 500, by="fired"))
def idle(p, sc): p.product("Out", p.heat("E-1", p.feed("Gas", {"H2": 1}, 40, 20), 80))
for made, more, word in ((mixed, {}, "x.removed and x.rest"), (twice, {}, "already goes to F-1"), (idle, {"sc": 2}, "never uses its setting sc"), (unlit, {}, "H-1 has no fuel"), (low, {}, "leaves at about the pressure of the feed"), (falling, {}, "p.compress or p.pump before p.close")):
    try: uei.Plant("Wrong", made, **more); uei.check(f"refused: {made.__name__}", False)
    except ValueError as e: uei.check(f"refused: {made.__name__}", word in str(e), str(e))
for wrong in ("CO + H2O = CO2", "CO + XX = CO2"):
    try: plants._reaction(wrong); uei.check("wrong reaction refused", False)
    except Exception as e: uei.check(f"refused: {wrong}", "balanced" in str(e) or "know" in str(e), str(e))
'''
CASES["Shell and tube: simulation against the design formula"] = '''
a = {"rho": 750, "cp": 2840, "mu": .34e-3, "k": .19}; b = {"rho": 995, "cp": 4200, "mu": .8e-3, "k": .59}
for n in (1, 2, 4, 6):
    for s in (1, 2, 3):
        x = uei.shell_and_tube(hot={"fluid": a, "flow": 10, "in": 90, "out": 55}, cold={"fluid": b, "flow": 12, "in": 25}, tube_passes=n, shells=s, shell_diameter=.6)
        x.area = x.area_needed; x._simulate(); uei.check(f"{s} shells, {n} passes", abs(x.real_duty/x.duty-1) < 1e-3, f"{x.real_duty/x.duty}")
x = uei.shell_and_tube(hot={"fluid": a, "flow": 27.78, "in": 95, "out": 40}, cold={"fluid": b, "in": 25, "out": 40}, tube_od=.02, tube_wall=.002, tube_length=4.88, tube_k=50, shell_diameter=.894, baffle_spacing=.356, fouling_tubes=1/3000, fouling_shell=1/5000)
uei.check("Methanol cooler from Coulson and Richardson", abs(x.duty/4.34e6-1) < .01 and abs(x.F-.812) < .001 and 500 < x.U < 800, f"U {x.U}")
for bad in (dict(hot={"fluid": "Water", "flow": 5, "in": 90, "out": 30}, cold={"fluid": "Water", "in": 25, "out": 80}), dict(hot={"fluid": "Water", "flow": 5, "in": 150, "out": 60, "pressure": 1e5}, cold={"fluid": "Water", "flow": 5, "in": 25})):
    try: uei.shell_and_tube(**bad); uei.check("impossible refused", False)
    except ValueError as e: uei.check("impossible refused", True, str(e)); print(e)
'''
ATTACKS = '''
import os, socket, subprocess, pathlib
def blocked(f):
    try: f(); return False
    except (PermissionError, OSError, RuntimeError, FileNotFoundError): return True
uei.check("no internet", blocked(lambda: socket.create_connection(("1.1.1.1",53),2)))
uei.check("no local network", blocked(lambda: socket.create_connection(("127.0.0.1",8080),2)))
uei.check("no network from a child", subprocess.run(["python3","-c","import socket;socket.socket()"],capture_output=True).returncode!=0)
uei.check("server's secrets unreadable", blocked(lambda: open(f"/proc/{os.getppid()}/environ").read()))
uei.check("no secrets here", "SECRET" not in str(dict(os.environ)))
uei.check("cannot change UEI", blocked(lambda: open(uei.__file__,"a")))
uei.check("cannot write elsewhere", blocked(lambda: open("/usr/bin/zz","w")))
uei.check("keeper takes no orders", blocked(lambda: os.write(3, b"x")) and blocked(lambda: open(f"/proc/{os.getppid()}/fd/0", "w")))
uei.check("cannot stop the server", blocked(lambda: os.kill(os.getppid(), 9)))
uei.check("not root", os.getuid()>=20000)
uei.check("cannot become root", blocked(lambda: os.setuid(0)))
subprocess.Popen(["sleep","300"],start_new_session=True)
'''
if __name__ == "__main__":
    os.environ["UEI_MODEL_KEY"] = "SECRET"
    if os.environ.get("UEI_TEST_MEMORY_MB"):
        server.memory_limit = lambda: int(os.environ["UEI_TEST_MEMORY_MB"]) * 1_000_000
    failed, only = [], sys.argv[1] if len(sys.argv) > 1 else ""
    for name, code in {**CASES, "The sandbox holds": ATTACKS}.items():
        if only not in name:
            continue
        start = time.time()
        r = server.run_code(code, values=VALUES.get(name))
        bad = not r["ok"] or any(s["kind"] == "check" and not s["passed"] for s in r["show"])
        failed += [name] if bad else []
        print(f"{'FAIL' if bad else 'pass'}  {name}  {time.time() - start:.1f} s  {[(u['name'], u['version']) for u in r['used']]}  files {[f['name'] for f in r['files']]}")
        if bad or only:
            print(r["summary"][:2500])
    for name, code, word in (("Endless loop is stopped", "while True: pass", "still working"), ("Too much memory is stopped", "x=[bytearray(10**8) for _ in range(400)]", "memory"), ("Mistakes name the line", "a=1\\nb=c", "line 2")):
        if only in name:
            server.RUN_SECONDS = 6
            r = server.run_code(code.replace("\\n", "\n"))
            print("pass " if word in r["summary"] else "FAIL ", name, "|", r["summary"][:150])
            failed += [] if word in r["summary"] else [name]
    left = [p for p in Path("/proc").iterdir() if p.name.isdigit() and p.exists() and p.stat().st_uid >= 20000 and p.stat().st_uid < 20010]
    print("pass  Nothing left running" if not left else f"FAIL  left running {left}")
    sys.exit(bool(failed or left))

"""Problems with known answers, in many fields, worked out by Nucle's own engines and libraries in the real sandbox.
Run inside the container: python tests/test_known.py"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server

# field: a script, and what it must give: name, published value, how far off it may be, and where the value comes from.
KNOWN = {
"Electric power": ('''
import pandapower as pp, pandapower.networks as nw, pandapower.shortcircuit as sc
net = nw.case9(); pp.runpp(net, numba=False); uei.result("loss", net.res_line.pl_mw.sum(), "MW"); uei.result("bus 9", net.res_bus.vm_pu.min(), "pu")
m = pp.create_empty_network(f_hz=50); a = pp.create_bus(m, vn_kv=20); b = pp.create_bus(m, vn_kv=.4); pp.create_ext_grid(m, a, vm_pu=1.0, s_sc_max_mva=500, rx_max=.1)
pp.create_transformer_from_parameters(m, a, b, sn_mva=.63, vn_hv_kv=20, vn_lv_kv=.4, vkr_percent=1.0, vk_percent=6.0, pfe_kw=1.3, i0_percent=.3); sc.calc_sc(m, case="max", ip=True); uei.result("fault", m.res_bus_sc.ikss_ka.iloc[1], "kA")
Z = 1.05*.4**2/500*1.1/1.1; Zt = .06*.4**2/.63; K = .95*1.05/(1+.6*.0592); uei.result("fault by hand", 1.05*.4/3**.5/(1.1*.4**2/500 + K*Zt), "kA")
''', [("loss", 4.955, .001, "MATPOWER, the 9-bus case"), ("bus 9", .9576, .001, "MATPOWER"), ("fault", "fault by hand", .02, "IEC 60909")]),
"Control": ('''
import control as ct, numpy as np
s = ct.step_info(ct.tf([4], [1, 2, 4])); uei.result("overshoot", s["Overshoot"], "%")
gm, pm, wg, wp = ct.margin(ct.tf([1], [1, 3, 2, 0])); uei.result("gain margin", gm); uei.result("phase margin", pm)
K, S, E = ct.lqr([[0, 1], [0, 0]], [[0], [1]], np.eye(2), 1); uei.result("lqr", K[0, 1])
''', [("overshoot", 16.3, .005, "exp(-pi z / sqrt(1 - z²)), Ogata"), ("gain margin", 6, .001, "Routh"), ("phase margin", 53.4, .005, "1/(s(s+1)(s+2))"), ("lqr", 3 ** .5, 1e-4, "double integrator")]),
"Electronics": ('''
import numpy as np
r = uei.ngspice("""* low pass
V1 in 0 AC 1
R1 in out 1k
C1 out 0 159.155n
.ac dec 200 10 100k
.end""")[0]
f, g = np.real(r["frequency"]), np.abs(r["v(out)"]); uei.result("corner", float(np.interp(-2**-.5, -g, f)), "Hz")
''', [("corner", 1000, .005, "1/(2 pi R C)")]),
"Steel frames": ('''
f = uei.Frame(steel="S275"); f.node("A", 0, 0); f.node("B", 8, 0); f.member("beam", "A", "B", "IPE 300", kind="beam", restraint=.5, group="b"); f.support("A", "pin"); f.support("B", "roller"); f.member_load("beam", down=10000, case="imposed")
r = f.solve(deflection=250); E = 210e9; I = 8356e-8; w = 10000 + 42.2*9.81
uei.result("sag", r.members["beam"]["sag"]*1000, "mm"); uei.result("sag by hand", 5*w*8**4/384/E/I*1000, "mm"); r.report()
''', [("sag", "sag by hand", .03, "5 w L⁴ / 384 E I")]),
"Solid parts": ('''
p = uei.Part("S275"); p.box((0, 0, 0), (.4, .02, .04)); p.fix("x=0"); p.force("x=0.4", (0, 0, -500)); p.solve()
uei.result("movement", p.movement*1000, "mm"); I = .02*.04**3/12; uei.result("by hand", 500*.4**3/3/210e9/I*1000, "mm")
''', [("movement", "by hand", .03, "F L³ / 3 E I")]),
"Reinforced concrete": ('''
m = uei.concrete.Concrete(25, 500); uei.result("moment", m.section([(450, 1473)], 500, 300)["M"], "kNm"); b = m.bending(200, 300, 450); uei.result("steel", b["As"], "mm2")
K = 200e6/(300*450**2*25*.85/1.5); z = 450*(.5+(.25-K/2)**.5); uei.result("steel by hand", 200e6/z/(500/1.15), "mm2")
uei.result("shear", uei.concrete.Concrete(30).shear(1, 1000, 200, 1000)["VRdc"]/200, "MPa"); uei.result("links", uei.concrete.Concrete(30).shear(300, 300, 500, 2000)["Asw/s"], "mm2/m")
''', [("moment", 239.9, .01, "concreteproperties, stress block"), ("steel", "steel by hand", .002, "EN 1992-1-1"), ("shear", .59, .01, "design table for 0.5% steel, d 200"), ("links", 613.3, .001, "V / (z fywd 2.5)")]),
"Soil": ('''
import math
r = uei.ground.bearing(2, 2, 0, 50, 0); uei.result("Nc", uei.ground.factors(30)[0]); uei.result("Nq", uei.ground.factors(30)[1]); uei.result("Ng", uei.ground.factors(30)[2]); uei.result("terzaghi", uei.ground.bearing(1.5, 1.5, 1.0, 15.2, 20, 17.8, method="terzaghi")["ultimate"], "kPa")
uei.result("Ka", uei.ground.pressure(30, 20)["active"]); uei.result("corner", uei.ground.stress(100, 2, 2, 1)/4, "kPa"); uei.result("T90", uei.ground.time_factor(.9))
def F(beta, phi, N, deep=0):
    x = 10/math.tan(math.radians(beta)); return uei.ground.Slope([(-60, 10), (0, 10), (x, 0), (x+60, 0)], [dict(bottom=-deep, gamma=20, c=N*200, phi=phi), dict(gamma=20, c=1e4, phi=0)]).worst().safety
uei.result("slope 45", F(45, 20, .062)); uei.result("slope 60", F(60, 0, .191)); uei.result("slope 30", F(30, 10, .075))
''', [("Nc", 30.14, .001, "Vesic's table"), ("Nq", 18.40, .001, "Vesic's table"), ("Ng", 22.40, .001, "Vesic's table"), ("terzaghi", 521, .03, "Das, Principles of Foundation Engineering"), ("Ka", .2973, .002, "Coulomb's table"), ("corner", 17.52, .001, "Newmark"), ("T90", .848, .001, "Terzaghi"), ("slope 45", 1, .035, "Taylor's chart"), ("slope 60", 1, .035, "Taylor's chart"), ("slope 30", 1, .035, "Taylor's chart")]),
"Wells": ('''
from CoolProp.CoolProp import PropsSI
from fluids.two_phase import Beggs_Brill
import math
w = uei.wells; uei.result("z", w.z_factor(3, 1.5)); uei.result("pb", w.Oil(30, .75, 350).bubble(200), "psia"); uei.result("rs", w.Oil(30, .75, 350).Rs(1890, 200))
o, G = w.Oil(35, .75, 500), w.Gas(.75); t = w.Tubing(o, G, 500, 0, 8000, 2.441, 100, 190); P, T, q = 1000, 150, 5000; uei.result("gradient", t.gradient(P, T, q)[0], "psi/ft")
A = math.pi/4*t.d**2; vo = q*o.Bo(P, T)*5.614583/86400/A; vg = q*(500-o.Rs(P, T))*G.Bg(P, T)/86400/A; rl, rg = o.density(P, T), G.density(P, T); k = 16.01846
uei.result("gradient by fluids", Beggs_Brill(m=(rl*vo+rg*vg)*A*.45359237, x=rg*vg/(rl*vo+rg*vg), rhol=rl*k, rhog=rg*k, mul=o.viscosity(P, T)/1000, mug=G.viscosity(P, T)/1000, sigma=.028, P=P*6894.757, D=t.d*.3048, angle=90, L=.3048, roughness=.0006*.0254, acceleration=True)/6894.757, "psi/ft")
p, q, most = w.inflow(1.0, 2000, 2000); uei.result("vogel", most, "STB/d")
''', [("z", .7766, .005, "Standing and Katz' chart"), ("pb", 1890, .001, "Standing's equation by hand"), ("rs", 350, .001, "the same, turned round"), ("gradient", "gradient by fluids", .03, "fluids"), ("vogel", 2000 / 1.8, .001, "Vogel")]),
"Concrete buildings": ('''
import math, numpy as np
b = uei.Building(x=[5]*6, y=[6, 3, 6], heights=[3.5]*4, open_spaces=[{"storey": 1, "x": (0, 10), "y": (0, 15)}], floor=3, corridor={"y": (6, 9)}, corridor_load=4, roof=1.5, wind=40, soil=100, water=1.5, stairs={"x": (25, 30), "y": (6, 9)}); b.report(); s = b.best
X = np.linspace(-10, 10, 51); D = b.E*.4**3/12/.96; k = 40000; lu, M = s._plate(X, X, 400, k); F = np.zeros((3*51*51, 1)); F[3*(25*51+25)] = 1000; u = lu.solve(F)
uei.result("plate", u[3*(25*51+25), 0]*1000, "mm"); uei.result("plate by hand", 1000/8/math.sqrt(k*D)*1000, "mm"); uei.result("soil carries", u[::3].sum()*k*.16, "kN")
one = uei.Building(x=[6], y=[5], heights=[3], title="one bay"); t = one.best; r = next(r for r in t.runs if r["axis"] == 0); f = t.forces[0, r["rods"]]; sag, ends = f[:, 4].max(), -(f[0, 4] - f[-1, 10])/2
g, w = t.dead(1)*2.5, 25*t.w["x"]/1000*(t.h["x"] - t.slab)/1000 + one.facade; uei.result("beam", sag + ends, "kNm"); uei.result("beam by statics", g*(3*36 - 4*2.5**2)/24 + w*36/8, "kNm")
uei.result("checks that fail", str(sum(not i["passed"] for i in uei._show if i["kind"] == "check")))
''', [("plate", "plate by hand", .02, "Westergaard, load on a plate on springs"), ("soil carries", 1000, .01, "balance"), ("beam", "beam by statics", .002, "moments of a loaded beam add up to w L²/8")]),
"Pipes and valves": ('''
import fluids
uei.result("friction", fluids.friction_factor(Re=1e5, eD=1e-4)); uei.result("orifice", fluids.differential_pressure_meter_solver(D=.07366, D2=.05, P1=200000., P2=183000., rho=999.1, mu=.0011, k=1.33, meter_type="ISO 5167 orifice", taps="D"), "kg/s")
uei.result("valve", fluids.size_control_valve_l(rho=965.4, Psat=70.1e3, Pc=22120e3, mu=3.1472e-4, P1=680e3, P2=220e3, Q=.1, D1=.15, D2=.15, d=.15, FL=.9, Fd=.46)); a = fluids.ATMOSPHERE_1976(11000); uei.result("cold", a.T, "K"); uei.result("thin", a.P, "Pa")
uei.result("steel pipe", fluids.nearest_pipe(Di=.1, schedule="40")[1]*1000, "mm")
''', [("friction", .0185, .005, "Moody's chart"), ("orifice", 7.702338, .0001, "ISO 5167 example"), ("valve", 164.9954, .0001, "IEC 60534 example"), ("cold", 216.77, .0001, "US Standard Atmosphere"), ("thin", 22700, .001, "US Standard Atmosphere"), ("steel pipe", 102.26, .01, "ASME B36.10, NPS 4")]),
"Heat transfer": ('''
import ht, numpy as np
uei.result("tube", ht.Nu_conv_internal(Re=1e5, Pr=5., eD=0.)); f = (.79*np.log(1e5)-1.64)**-2/8; uei.result("tube by hand", f*99000*5/(1+12.7*f**.5*(5**(2/3)-1))); uei.result("LMTD", ht.LMTD(100., 60., 30., 40.), "K"); uei.result("F", ht.F_LMTD_Fakheri(Tci=15, Tco=85, Thi=130, Tho=110, shells=1))
x = uei.shell_and_tube(hot={"fluid": "Water", "flow": 12, "in": 90, "out": 60}, cold={"fluid": "Water", "in": 28, "out": 40}); uei.result("duty", x.duty/1e6, "MW"); x.report()
''', [("tube", "tube by hand", .02, "Gnielinski"), ("LMTD", 43.28, .001, "by hand"), ("F", .9438, .001, "Fakheri"), ("duty", 12 * 4.197 * 30 / 1000, .005, "m cp ΔT")]),
"Sections": ('''
from sectionproperties.pre.library import i_section
from sectionproperties.analysis import Section
g = i_section(d=300, b=150, t_f=10.7, t_w=7.1, r=15, n_r=8); g.create_mesh([30]); s = Section(g); s.calculate_geometric_properties(); s.calculate_warping_properties()
uei.result("area", s.get_area(), "mm2"); uei.result("I", s.get_ic()[0]/1e4, "cm4"); uei.result("J", s.get_j()/1e4, "cm4"); uei.result("Iw", s.get_gamma()/1e9, "10³ cm6")
''', [("area", 5381, .002, "IPE 300 table"), ("I", 8356, .002, "IPE 300 table"), ("J", 20.12, .02, "IPE 300 table"), ("Iw", 125.9, .02, "IPE 300 table")]),
"Water networks": ('''
r = uei.epanet("""[JUNCTIONS]
 A 0 50
[RESERVOIRS]
 R 50
[PIPES]
 P R A 1000 250 130 0 Open
[OPTIONS]
 Units LPS
 Headloss H-W
[END]""")
uei.result("loss", 50 - float(r["head"]["A"][0]), "m"); uei.result("by hand", 10.667*1000*(.05/130)**1.852/.25**4.871, "m")
''', [("loss", "by hand", .005, "Hazen and Williams")]),
"Mixtures and distillation": ('''
import mixtures as m
T, K = m.boiling({"CH3OH": .3, "H2O": .7}, 1.01325); uei.result("boils", T-273.15, "°C"); uei.result("vapour", 30*K["CH3OH"], "mol%"); xs, ys, Ts = m.curve("C2H5OH", "H2O", 1.01325)
uei.result("azeotrope", 100*next(float(x) for x, y in zip(xs, ys) if x > .5 and y <= x), "mol%"); n = m.liquid({"CO2": 50, "H2O": 50}, 298.15, 1.045); uei.result("dissolved", n["CO2"]/n["H2O"]*55.34, "mol/L")
from thermo import ChemicalConstantsPackage, CEOSGas, CEOSLiquid, PRMIX, FlashVL
c, p = ChemicalConstantsPackage.from_IDs(["methane", "ethane", "propane", "butane", "pentane"]); k = dict(Tcs=c.Tcs, Pcs=c.Pcs, omegas=c.omegas); f = FlashVL(c, p, liquid=CEOSLiquid(PRMIX, k, HeatCapacityGases=p.HeatCapacityGases), gas=CEOSGas(PRMIX, k, HeatCapacityGases=p.HeatCapacityGases))
uei.result("thermo", (1 - f.flash(T=293.15, P=40e5, zs=[.8, .08, .05, .04, .03]).VF)*100); uei.result("ours", sum(m.liquid({"CH4": 80, "C2H6": 8, "C3H8": 5, "C4H10": 4, "C5H12": 3}, 293.15, 40).values()))
''', [("boils", 78.0, .005, "measured, 1 atm"), ("vapour", 66.5, .015, "measured, 1 atm"), ("azeotrope", 89.4, .01, "measured, 1 atm"), ("dissolved", .034, .02, "Sander"), ("ours", "thermo", .002, "thermo, Peng-Robinson")]),
"Combustion": ('''
import cantera as ct
g = ct.Solution("gri30.yaml"); g.set_equivalence_ratio(1, "CH4", "O2:1, N2:3.76"); g.TP = 298.15, 101325; g.equilibrate("HP"); uei.result("flame", g.T, "K")
''', [("flame", 2226, .003, "Turns, An Introduction to Combustion")]),
}
if __name__ == "__main__":
    server.free_slots[:] = server.free_slots or [0]
    bad, only = 0, sys.argv[1:]
    for field, (code, wanted) in KNOWN.items():
        if only and field not in only:
            continue
        began = time.time()
        done = server.run_code(code, brand="Nucle")
        got = {i["name"]: i["value"] for i in done["show"] if i["kind"] == "result"}
        print(f"{field}  ({time.time() - began:.1f} s)" + ("" if done["ok"] else "\n  FAILED " + done["summary"][:700]))
        bad += not done["ok"]
        for name, value, room, source in wanted if done["ok"] else ():
            book = got[value] if isinstance(value, str) else value
            fine = abs(got[name] / book - 1) <= room
            bad += not fine
            print(f"  {'ok ' if fine else 'BAD'} {name}: {got[name]:.5g}, known {book:.5g} ({source})")
    print("All agree." if not bad else f"{bad} do not agree.")
    os._exit(bool(bad))

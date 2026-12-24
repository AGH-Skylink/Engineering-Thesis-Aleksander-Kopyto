"""Electrical coil characterization and experimental field-campaign report."""

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from textwrap import fill

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Rectangle
from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter
import numpy as np

from nv_lab.campaign_analysis import (Scan, analyze_series, audit_run, audit_csv, compare_readout,
                                      _page, _paragraph, _plot_style, _table, write_csv)
from nv_lab.core.coil import SquareCoil
from nv_lab.core.field_calibration import FieldSpectrum, fit_field_model, held_out_error
from nv_lab.core.fitting import measurement_series
from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT, ZeemanPair, magnitude_from_pair
from nv_lab.hardware.hmp4040 import MAX_COIL_CURRENT_A, MAX_COIL_SETPOINT_A


ROOT = Path(__file__).resolve().parents[1]
BLUE, ORANGE, GREEN = "#205fa6", "#b36b20", "#208975"


def logarithmic_fields(currents):
    positive=np.array(sorted({float(value) for value in currents if value>0}))
    if len(positive)<3:
        return False
    steps=np.diff(np.log(positive))
    return bool(np.allclose(steps,steps.mean(),rtol=.025,atol=.005))


def field_axis(axis, currents, field_factor, logarithmic=False):
    """Use the calibrated coil-induced field, including the zero-current reference."""
    axis.set_xlabel("Przyrost pola B (mT)")
    values=np.array(sorted({float(value)*field_factor for value in currents}))
    positive=values[values>0]
    if logarithmic and len(positive)>1:
        if values[0]==0:
            axis.set_xscale("symlog",linthresh=positive[0]/2)
            axis.set_xlim(0,positive[-1]*1.12)
        else:
            axis.set_xscale("log")
            axis.set_xlim(positive[0]*.85,positive[-1]*1.12)
        ticks=values if len(values)<=5 else np.unique(np.r_[values[::2],values[-1]])
        axis.xaxis.set_major_locator(FixedLocator(ticks))
        axis.xaxis.set_major_formatter(FuncFormatter(lambda value,_:f"{value:.3g}"))
        axis.xaxis.set_minor_formatter(NullFormatter())


def field_label(entry,field_factor):
    return f"{entry.get('measured_current_a',entry['current_a'])*field_factor:.3f} mT"


def load_runs(root):
    manifest = json.loads((root/"campaign.json").read_text(encoding="utf-8-sig"))
    runs = []
    fits = {}
    for entry in manifest["scans"]:
        if entry["state"] != "COMPLETED" or not entry.get("data"):
            continue
        path = root/entry["data"]
        document = json.loads(path.read_text(encoding="utf-8-sig"))
        series = measurement_series(document["config"],document["points"])
        audit = audit_run(document)
        audit["csv_consistent"] = audit_csv(path.with_suffix(".csv"),document,series)
        coil = document["coil_snapshot"]
        readings = [record[phase] for record in coil["points"] for phase in ("before","after")]
        final = coil.get("final", {})
        target = entry["current_a"]
        audit["coil_points"] = len(coil["points"])
        audit["coil_off"] = final.get("enabled") is False and abs(final.get("current_a", float("inf"))) <= .01
        audit["max_measured_current_a"] = max((abs(state["current_a"]) for state in readings), default=None)
        audit["max_current_setting_a"] = max((state["current_limit_a"] for state in readings), default=None)
        audit["max_measured_voltage_v"] = max((abs(state["voltage_v"]) for state in readings), default=None)
        audit["guardian_readbacks"] = final.get("monitoring",{}).get("readbacks")
        audit["guardian_max_current_a"] = final.get("monitoring",{}).get("max_abs_current_a")
        audit["max_resistance_ohm"] = max((state["resistance_ohm"] for state in readings if state.get("resistance_ohm") is not None), default=None)
        audit["coil_limit_verified"] = bool(readings) and all(
            abs(state["current_a"]) < MAX_COIL_CURRENT_A and state["current_limit_a"] <= MAX_COIL_SETPOINT_A
            for state in readings) and (audit["guardian_max_current_a"] is None or audit["guardian_max_current_a"] < MAX_COIL_CURRENT_A)
        audit["coil_current_verified"] = all(
            state["enabled"] == (target > 0) and abs(state["current_a"]-target) <= max(.003,target*.015)
            for state in readings)
        audit["valid"] &= (audit["csv_consistent"] and audit["coil_off"] and audit["coil_current_verified"]
                           and audit["coil_limit_verified"] and audit["coil_points"] == len(series.x))
        if audit["valid"]:
            try:
                fit = analyze_series(series, detailed_rabi=entry["mode"] == "RABI")
                fits[entry["name"]] = fit
                entry["analysis_fit"] = fit.summary()
            except (ValueError, RuntimeError) as exc:
                entry["analysis_fit_error"] = str(exc)
        runs.append((entry,document,series,audit))
    return manifest,runs,fits


def calibration_rows(runs, factor):
    rows=[]
    reference=None
    for entry,_,_,audit in runs:
        if entry["mode"]=="CW" and entry["current_a"]==0 and audit["valid"]:
            lines=(entry.get("calibration") or {}).get("lines",[])
            if len(lines)==1:
                reference=lines[0]
    for entry,doc,series,audit in runs:
        if entry["mode"]!="CW" or not audit["valid"]:
            continue
        cal=entry.get("calibration") or {}
        field=cal.get("field") or {}
        projections=field.get("projections_mt") or []
        indices=list(range(len(projections)))
        largest=max(indices,key=lambda i:projections[i]) if indices else None
        trace_magnitudes=[]
        if reference is not None and entry["current_a"]>0:
            for pair in cal.get("pairs",[]):
                try:
                    magnitude,std=magnitude_from_pair(ZeemanPair(**pair),reference["frequency_mhz"],reference.get("center_std_mhz"))
                except ValueError:
                    continue
                projection=(pair["high_mhz"]-pair["low_mhz"])/(2*GAMMA_MHZ_PER_MT)
                if magnitude+max(.1,2*(std or 0))>=projection:
                    trace_magnitudes.append((magnitude,std))
        trace_field=float(np.median([value for value,_ in trace_magnitudes])) if trace_magnitudes else None
        trace_uncertainties=[std for _,std in trace_magnitudes if std is not None]
        if len(trace_magnitudes)>1:
            trace_uncertainties.append(float(np.std([value for value,_ in trace_magnitudes])))
        trace_std=max(trace_uncertainties,default=None)
        rows.append({"current_a":entry["current_a"],"measured_current_a":entry.get("measured_current_a",entry["current_a"]),
                     "field_geometry_mt":factor*entry.get("measured_current_a",entry["current_a"]),
                     "line_count":len(cal.get("lines",[])),"pair_count":len(cal.get("pairs",[])),
                     "outer_projection_mt":projections[largest] if largest is not None else None,
                     "projection_std_mt":field["projection_std_mt"][largest] if largest is not None else None,
                     "magnitude_mt":field.get("magnitude_mt"),"magnitude_std_mt":field.get("magnitude_std_mt"),
                     "trace_magnitude_mt":trace_field,"trace_magnitude_local_std_mt":trace_std,"trace_pairs":len(trace_magnitudes),
                     "D_reference_mhz":reference["frequency_mhz"] if reference else None,
                     "target_frequency_mhz":cal.get("frequency_mhz"),"branch":cal.get("branch"),"R2":cal.get("r_squared"),"data":entry["data"]})
    return rows


def fit_slope(rows, key):
    valid=[row for row in rows if row[key] is not None and row["measured_current_a"]>0]
    groups={current:[row for row in valid if row["current_a"]==current] for current in sorted({row["current_a"] for row in valid})}
    if len(groups)<2:
        return None
    x=np.array([np.mean([row["measured_current_a"] for row in group]) for group in groups.values()])
    y=np.array([np.mean([row[key] for row in group]) for group in groups.values()])
    a=np.column_stack((x,np.ones_like(x)))
    if np.linalg.matrix_rank(a)<2:
        return None
    p=np.linalg.lstsq(a,y,rcond=None)[0];res=y-a@p
    cov=np.linalg.pinv(a.T@a)*(res@res/max(1,len(x)-2))
    variation=float(np.sum((y-y.mean())**2))
    return {"slope_mt_per_a":float(p[0]),"slope_std_mt_per_a":float(np.sqrt(cov[0,0])) if len(x)>2 else None,
            "intercept_mt":float(p[1]),"intercept_std_mt":float(np.sqrt(cov[1,1])) if len(x)>2 else None,
            "r_squared":float(1-res@res/variation) if variation>0 else None,"points":len(x),
            "current_range_a":[float(x.min()),float(x.max())]}


def joint_calibration(runs, projection, geometry_factor):
    cw={entry["current_a"]:(entry,series) for entry,_,series,audit in runs if entry["mode"]=="CW" and audit["valid"]}
    # Unresolved low-field spectra constrain linewidth as well as splitting.
    # Retain the established calibration until distinct outer groups at
    # multiple fields provide an independent projection slope.
    if len(cw)<4 or 0. not in cw or projection is None or projection["slope_mt_per_a"]<=0:
        return None
    entries=[cw[current] for current in sorted(cw)]
    baseline=(cw[0.][0].get("calibration") or {}).get("lines",[])
    if len(baseline)!=1:
        return None
    reference=baseline[0]["frequency_mhz"]
    scans=[FieldSpectrum(entry.get("measured_current_a",entry["current_a"]),series.x/1e6,series.y) for entry,series in entries]
    initial=projection["slope_mt_per_a"]*np.sqrt(1.5) if projection and projection["slope_mt_per_a"]>0 else geometry_factor*.7
    models=[];failures=[]
    for direction in ("100","110","111","free"):
        try:models.append(fit_field_model(scans,reference,initial,direction))
        except ValueError as exc:failures.append({"model":direction,"error":str(exc)})
    if not models:
        raise ValueError("Nie rozpoznano wspólnego modelu widm.")
    best=min(models,key=lambda model:model.bic)
    sensitivity=[]
    for variable_d,strain in ((True,0.),(False,1.5),(False,3.)):
        try:sensitivity.append(fit_field_model(scans,reference,best.magnitude_mt_per_a,best.direction,variable_d=variable_d,strain_mhz=strain))
        except ValueError as exc:failures.append({"model":best.direction,"variable_d":variable_d,"strain_mhz":strain,"error":str(exc)})
    validation=[]
    for index,scan in enumerate(scans):
        training=[value for i,value in enumerate(scans) if i!=index]
        try:
            fit=fit_field_model(training,reference,best.magnitude_mt_per_a,best.direction)
            validation.append({"held_out_current_a":scan.current_a,"magnitude_mt_per_a":fit.magnitude_mt_per_a,
                               "held_out_rmse_pp":held_out_error(fit,scan,reference)})
        except ValueError as exc:failures.append({"held_out_current_a":scan.current_a,"error":str(exc)})
    return {"reference_mhz":reference,"entries":entries,"scans":scans,"best":best,"models":models,
            "sensitivity":sensitivity,"validation":validation,"failures":failures}


def pulsed_projection_check(runs,calibration):
    cw={row["current_a"]:row for row in calibration}
    rows=[]
    for entry,_,_,audit in runs:
        if entry["mode"]!="PULSED_ODMR" or not audit["valid"]:
            continue
        row=cw.get(entry["current_a"],{})
        if row.get("outer_projection_mt") is None:
            continue
        fit=entry.get("analysis_fit") or {}
        lines=sorted((fit.get("field") or {}).get("lines",[]),key=lambda line:line["frequency_mhz"])
        if len(lines)<3 or not fit.get("identifiable"):
            continue
        low,high=lines[0],lines[-1];center=(low["frequency_mhz"]+high["frequency_mhz"])/2
        if row.get("D_reference_mhz") is None or abs(center-row["D_reference_mhz"])>4:
            continue
        projection=(high["frequency_mhz"]-low["frequency_mhz"])/(2*GAMMA_MHZ_PER_MT)
        std=math.hypot(low["center_std_mhz"],high["center_std_mhz"])/(2*GAMMA_MHZ_PER_MT) if low["center_std_mhz"] is not None and high["center_std_mhz"] is not None else None
        rows.append({"current_a":entry["current_a"],"cw_projection_mt":row["outer_projection_mt"],"cw_std_mt":row["projection_std_mt"],
                     "pulsed_projection_mt":projection,"pulsed_std_mt":std,"difference_mt":projection-row["outer_projection_mt"],
                     "pulsed_low_mhz":low["frequency_mhz"],"pulsed_high_mhz":high["frequency_mhz"],"source":entry["data"]})
    return rows


def pulsed_model_check(runs,joint):
    if not joint:
        return None
    pulsed={entry["current_a"]:(entry,series) for entry,_,series,audit in runs
            if entry["mode"]=="PULSED_ODMR" and audit["valid"]}
    if len(pulsed)<3:
        return None
    reference=(pulsed[0.][0].get("analysis_fit") or {}).get("parameters",{}).get("center_mhz") if 0. in pulsed else joint["reference_mhz"]
    if reference is None:
        return None
    spectra=[FieldSpectrum(entry.get("measured_current_a",entry["current_a"]),series.x/1e6,series.y)
             for entry,series in (pulsed[current] for current in sorted(pulsed))]
    models=[];failures=[]
    for direction in ("110","free"):
        try:
            models.append(fit_field_model(spectra,reference,joint["best"].magnitude_mt_per_a,direction))
        except ValueError as exc:
            failures.append({"model":direction,"error":str(exc)})
    if not models:
        return None
    best=min(models,key=lambda model:model.bic)
    return {"reference_mhz":reference,"selected":best.summary(),
            "candidates":[model.summary() for model in models],"failures":failures,
            "relative_difference_to_cw":best.magnitude_mt_per_a/joint["best"].magnitude_mt_per_a-1}


def format_value(value,digits=3):
    return "—" if value is None or not np.isfinite(value) else f"{value:.{digits}f}"


def reliable_fit(mode,fit):
    if not fit.get("identifiable"):
        return False
    if mode in ("T1","T2"):
        parameters=fit.get("parameters",{})
        return parameters.get("range_in_tau",0)>=2 and parameters.get("first_in_tau",1)<=.3
    return True


def preferred_scans(runs):
    selected={}
    for entry,_,_,audit in runs:
        if not audit["valid"]:
            continue
        fit=entry.get("analysis_fit") or {}
        key=(entry["mode"],entry["current_a"])
        score=(reliable_fit(entry["mode"],fit),audit["requested_averages"],fit.get("r_squared",-1.))
        if key not in selected or score>selected[key][0]:
            selected[key]=(score,entry["name"])
    return {name for _,name in selected.values()}


def coil_pages(pdf, profile, probe, factor, field_factor):
    coil=SquareCoil(**profile["geometry"])
    limit=profile["max_current_a"]
    fig=_page(plt,"Cewka kwadratowa · CH4","HMP4040 · 21.12.2026 · charakterystyka elektryczna",1)
    left=fig.add_axes([.09,.52,.39,.33]);left.set_aspect("equal");left.axis("off")
    left.add_patch(Rectangle((-.045,-.045),.09,.09,color="#b36b20",alpha=.7))
    left.add_patch(Rectangle((-.04,-.04),.08,.08,color="white"))
    left.plot(0,0,"o",color=BLUE,ms=6);left.text(0,-.006,"próbka",ha="center",va="top",fontsize=9)
    left.annotate("90 mm",(-.045,-.052),(.045,-.052),ha="center",arrowprops={"arrowstyle":"<->","color":"#405577"})
    left.annotate("80 mm",(-.04,.018),(.04,.018),ha="center",arrowprops={"arrowstyle":"<->","color":"#405577"})
    left.set(xlim=(-.06,.065),ylim=(-.064,.06))
    right=fig.add_axes([.56,.54,.35,.29])
    z=np.linspace(-.04,.04,120);right.plot(z*1000,[coil.field_factor_mt_per_a(float(v)) for v in z],color=BLUE,lw=2)
    right.axvline(0,color=GREEN,ls=":");right.set(xlabel="Położenie osiowe (mm)",ylabel="B/I (mT/A)");_plot_style(right)
    _table(fig,[.075,.29,.85,.18],["Wielkość","Wartość"],[
        ["Zwoje, wewnętrzny/zewnętrzny bok","100, 8/9 cm"],["Grubość osiowa (założenie)","2 cm"],
        ["Rezystancja, pomiar U/I",f"{profile['resistance_ohm']:.4f} Ω"],
        ["Długość przewodu, średnica szacowana",f"{profile['wire_estimate']['wire_length_m']:.1f} m · {profile['wire_estimate']['copper_diameter_mm']:.2f} mm"],
        ["Współczynnik modelowy w środku",f"{factor:.4f} mT/A"],[f"Pole modelowe przy {limit:g} A",f"{limit*factor:.3f} mT ({10*limit*factor:.2f} G)"],
        [f"Moc przy {limit:g} A",f"{limit**2*profile['resistance_ohm']:.2f} W"]],widths=[.61,.39],fontsize=9)
    y=_paragraph(fig,.25,"Wzór z sumy czterech odcinków Biota–Savarta: Bz = μ₀ I a²/[2π(z²+a²/4)√(z²+a²/2)]. Uśrednienie po szerokości nawinięcia i grubości osiowej daje podany współczynnik. Przyjęto próbkę w geometrycznym środku i równomierne rozłożenie zwojów.")
    _paragraph(fig,y,"Szacunek średnicy zakłada miedź w 20°C. Zmierzona rezystancja obejmuje również przewody przyłączeniowe. Źródła: Pavić i in. 2011 [L22], NBS Copper Wire Tables [L23].",size=9.6)
    pdf.savefig(fig);plt.close(fig)

    fig=_page(plt,"Pomiary oporu · kontrola prądu","HMP4040, odczyt napięcia i prądu",2)
    axis=fig.add_axes([.12,.60,.81,.25])
    for current in sorted(set(row["target_a"] for row in probe["records"])):
        values=[row for row in probe["records"] if row["target_a"]==current]
        axis.plot([row["elapsed_s"] for row in values],[row["current_a"]*field_factor for row in values],"o-",label=f"{current*field_factor:.3f} mT")
    axis.set(xlabel="Czas po włączeniu (s)",ylabel="Przyrost pola B (mT)");axis.legend(frameon=False,ncol=3,fontsize=9);_plot_style(axis)
    left=fig.add_axes([.12,.36,.38,.16]);right=fig.add_axes([.58,.36,.35,.16]);current=np.linspace(0,3,200)
    left.plot(current*field_factor,current*factor,color=BLUE,lw=2);left.set(xlabel="Pole z kalibracji (mT)",ylabel="Pole w środku (mT)");_plot_style(left)
    right.plot(current*field_factor,current**2*profile["resistance_ohm"],color=ORANGE,lw=2);right.set(xlabel="Pole z kalibracji (mT)",ylabel="Moc I²R (W)");_plot_style(right)
    y=_paragraph(fig,.307,"Odczyty prądu wymagają ustalenia, co widać w pierwszej sekundzie. Do estymacji rezystancji użyto odczytów ustalonych. Nadzorca zasilacza weryfikuje wartość prądu przed odczytem ODMR oraz po nim.")
    y=_paragraph(fig,y,"Przy końcu sekwencji ARB firmware SW2.21 powrócił do prądu około 1 A mimo wcześniejszego ustawienia statycznego 0 V. Kontroler stosuje jawne OUTP 0 oraz odczyt stanu i prądu. Oba testy ARB zakończono potwierdzonym OFF.")
    guard_r=profile.get("guard_resistance_ohm",profile["resistance_ohm"])
    _paragraph(fig,y,f"Granica prądu 3 A, nastawa do {limit:g} A. Przy 2,98 A specyfikowana dokładność nastawy HMP4040 daje ±8 mA, odczytu ±5 mA [S05, s. 9]. Wzrost oporu względem {guard_r:.4f} Ω pozwala monitorować nagrzewanie uzwojenia.",size=9.5)
    pdf.savefig(fig);plt.close(fig)


def monitor_summary(manifest):
    sessions=[*manifest.get("sessions",[]),manifest]
    monitors=[(session.get("coil_final") or {}).get("monitoring",{}) for session in sessions]
    if manifest["state"]=="RUNNING" and not monitors[-1]:
        started=manifest.get("resumed_utc",manifest["started_utc"])
        for entry in reversed(manifest["scans"]):
            state=entry.get("coil_final") or {}
            if state.get("read_at_utc","")>=started and state.get("monitoring"):
                monitors[-1]=state["monitoring"]
                break
    return {"readbacks":sum(item.get("readbacks",0) for item in monitors),
            "max_abs_current_a":max((item.get("max_abs_current_a",0) for item in monitors),default=0),
            "max_active_setpoint_a":max((item.get("max_active_setpoint_a",0) for item in monitors),default=0),
            "max_voltage_v":max((item.get("max_voltage_v",0) for item in monitors),default=0)}


def summary_page(pdf,manifest,runs,profile,field_factor,field_source,thermal_rows,page=3):
    start=datetime.fromisoformat(manifest["started_utc"]).astimezone()
    end=datetime.fromisoformat(manifest["ended_utc"]).astimezone() if manifest.get("ended_utc") else None
    date=f"{start:%d.%m.%Y %H:%M}"+(f" – {end:%d.%m.%Y %H:%M}" if end else " – w toku")
    fig=_page(plt,"Kampania w funkcji pola",f"{date} | {manifest['state']} | pomiary sprzętowe",page)
    valid=[record for record in runs if record[3]["valid"]]
    monitor=monitor_summary(manifest)
    maximum=max(monitor["max_abs_current_a"],max((audit["max_measured_current_a"] or 0 for _,_,_,audit in runs),default=0))
    max_voltage=max(monitor["max_voltage_v"],max((audit["max_measured_voltage_v"] or 0 for _,_,_,audit in runs),default=0))
    resistance_values=[audit["max_resistance_ohm"] for _,_,_,audit in runs if audit["max_resistance_ohm"] is not None]
    resistance_values.extend(row["resistance_ohm"] for row in thermal_rows)
    max_r=max(resistance_values,default=None)
    final=manifest.get("coil_final") or {}
    final_off=final.get("enabled") is False and abs(final.get("current_a",float("inf")))<=.01
    expected=len(manifest["currents_a"])+len(manifest["pulse_currents_a"])*(len(manifest["modes"])-1)
    combinations=len({(entry["current_a"],entry["mode"]) for entry,_,_,_ in valid})
    fig.text(.075,.855,f"{combinations}/{expected} kombinacji · {len(valid)}/{len(runs)} poprawnych skanów",fontsize=15,fontweight="bold",color=BLUE)
    fig.text(.075,.829,f"{sum(audit['points'] for _,_,_,audit in valid):,} poprawnych punktów".replace(","," "),fontsize=10,color="#405577")
    data=[]
    for mode in ("CW","RABI","PULSED_ODMR","T1","T2"):
        scans=[row for row in runs if row[0]["mode"]==mode]
        data.append([mode,len(scans),sum(row[3]["valid"] for row in scans),sum(row[3]["points"] for row in scans),
                     sum(reliable_fit(mode,row[0].get("analysis_fit") or {}) for row in scans)])
    _table(fig,[.075,.61,.85,.19],["Tryb","Ukończone","Poprawne","Punkty","Fit rozpoznany"],data,fontsize=9)
    axis=fig.add_axes([.12,.35,.81,.20])
    active=[(e,a) for e,_,_,a in runs if e["current_a"]>0]
    if active:
        axis.scatter([e["current_a"]*field_factor for e,a in active],[a["max_measured_current_a"]*field_factor for e,a in active],color=BLUE,s=15,label="Maks. pole z odczytu skanu")
    span=np.array([0.,profile["max_current_a"]])*field_factor;axis.plot(span,span,color=GREEN,ls="--",label="B zm. = B zad.")
    axis.axhline(MAX_COIL_CURRENT_A*field_factor,color=ORANGE,ls=":",label=f"Granica {MAX_COIL_CURRENT_A*field_factor:.3f} mT (3 A)")
    axis.set(xlabel="Pole zadane (mT)",ylabel="Pole z odczytu prądu (mT)",xlim=(-.02,3.05*field_factor),ylim=(-.02,3.15*field_factor));axis.legend(frameon=False,fontsize=8,loc="center left");_plot_style(axis)
    y=_paragraph(fig,.298,f"B/I = {field_factor:.4f} mT/A ({field_source}). HMP4040 CH4, RF −10 dBm. Maksymalny zarejestrowany prąd {maximum:.4f} A, napięcie {max_voltage:.3f} V, rezystancja {format_value(max_r,4)} Ω. Nastawa do {profile['max_current_a']:g} A, granica 3 A.",size=9.6)
    y=_paragraph(fig,y,f"Stan końcowy cewki: {'OFF, prąd '+format_value(final.get('current_a'),4)+' A' if final_off else 'pomiar w toku lub brak potwierdzenia OFF'}. Audyt ponownie oblicza sygnał z przebiegów, sprawdza metadane AVER/trigger, pliki CSV i odczyty cewki przed/po każdym punkcie.",size=9.6)
    if monitor["readbacks"]:
        y=_paragraph(fig,y,f"Nadzorca zarejestrował {monitor['readbacks']} odczytów, maksymalny odczyt {monitor['max_abs_current_a']:.4f} A, maksymalna aktywna nastawa {monitor['max_active_setpoint_a']:.4f} A.",size=9.6)
    failures=[entry for entry in manifest["scans"] if entry["state"] not in ("COMPLETED","RUNNING")]
    if failures:
        _paragraph(fig,y,f"Zachowano również {len(failures)} przerwanych prób. Powody i ścieżki danych są w tabeli statusów kampanii.",size=9.5)
    pdf.savefig(fig);plt.close(fig)


def experiment_pages(pdf,runs,rows,projection,magnitude,trace_fit,factor,fits,limit,field_factor,logarithmic=False):
    preferred=preferred_scans(runs)
    cw=[(entry,series) for entry,_,series,audit in runs if entry["mode"]=="CW" and entry["name"] in preferred]
    page=4
    if cw:
        fig=_page(plt,"CW ODMR w funkcji pola","Widma zmierzone i dopasowania Lorentza",page);page+=1
        axis=fig.add_axes([.12,.50,.81,.35])
        offset=0.
        for entry,series in cw:
            y=series.y
            line=axis.plot(series.x/1e6,y+offset,".",ms=2.2,alpha=.72,label=field_label(entry,field_factor))[0]
            fit=fits.get(entry["name"])
            if fit is not None:
                axis.plot(fit.x/1e6,fit.y+offset,lw=1.1,color=line.get_color())
            offset+=max(2.,float(np.ptp(y))*1.12)
        axis.set(xlabel="Częstotliwość (MHz)",ylabel="Kontrast + przesunięcie (p.p.)");axis.legend(frameon=False,fontsize=8,ncol=3);_plot_style(axis)
        data=[[format_value(row["measured_current_a"]*field_factor,3),format_value(row["field_geometry_mt"]),str(row["line_count"]),
               format_value(row["outer_projection_mt"]),format_value(row["magnitude_mt"])] for row in rows]
        _table(fig,[.075,.18,.85,min(.25,.027*(len(data)+1))],["B (mT)","B środek (mT)","Linie","B∥ grupy (mT)","|B| (mT)"],data,fontsize=8.5)
        _paragraph(fig,.13,"Pole B pochodzi z kalibracji ODMR, B w środku z geometrii cewki. Kolumna B∥ opisuje efektywną projekcję wyznaczoną z zewnętrznych linii. Nakładanie przejść różnych orientacji NV może przesuwać środki tych grup. Moduł z czterech par wymaga ich rozdzielenia.",size=9.6)
        pdf.savefig(fig);plt.close(fig)
        fig=_page(plt,"Kalibracja pola z ODMR","Weryfikacja projekcji i modeli pola",page);page+=1
        axis=fig.add_axes([.12,.49,.81,.35]);grid=np.linspace(0,limit,200)
        axis.plot(grid*field_factor,grid*factor,color=GREEN,ls="--",label="Model geometryczny")
        for key,uncertainty_key,fit,color,label in (("outer_projection_mt","projection_std_mt",projection,BLUE,"Zewnętrzna para grup"),
                                                       ("magnitude_mt","magnitude_std_mt",magnitude,ORANGE,"Moduł z czterech par"),
                                                       ("trace_magnitude_mt","trace_magnitude_local_std_mt",trace_fit,"#8551a0","Model spin-1, D stałe")):
            valid=[r for r in rows if r[key] is not None]
            if valid:
                axis.errorbar([r["measured_current_a"]*field_factor for r in valid],[r[key] for r in valid],
                              yerr=[r.get(uncertainty_key) or 0 for r in valid],fmt="o",color=color,label=label,capsize=2)
            if fit:
                fit_grid=np.linspace(*fit["current_range_a"],200)
                axis.plot(fit_grid*field_factor,fit["slope_mt_per_a"]*fit_grid+fit["intercept_mt"],color=color,lw=1.5)
        axis.set(ylabel="Pole (mT)");field_axis(axis,[r["measured_current_a"] for r in rows],field_factor,logarithmic);axis.legend(frameon=False,fontsize=9);_plot_style(axis)
        data=[]
        for name,fit in (("Projekcja",projection),("Moduł (4 pary)",magnitude),("Model spin-1 (D stałe)",trace_fit)):
            data.append([name,format_value(fit["slope_mt_per_a"]) if fit else "—",format_value(fit["slope_std_mt_per_a"]) if fit else "—",format_value(fit["r_squared"]) if fit else "—"])
        _table(fig,[.075,.27,.85,.15],["Współczynnik","mT/A","u (mT/A)","R²"],data,widths=[.37,.21,.23,.19],fontsize=9.1)
        y=_paragraph(fig,.235,"Z pary rezonansów oblicza się B∥ = (f+ − f−)/(2γₑ), a z czterech projekcji moduł |B| = √(3ΣB∥²/4). Dodatkowy model spin-1 wykorzystuje niezmiennik f₋² + f₊² − f₋ f₊ = D² + 3γₑ²B² przy E ≈ 0 i D z widma przy 0 A [L01, L24].")
        _paragraph(fig,y,"Wartość z niezmiennika jest warunkowa względem stałego D. Zmiana temperatury próbki i nierozdzielone linie mogą wpływać na to oszacowanie, więc podano je osobno jako kontrolę modelu geometrycznego.",size=9.4)
        pdf.savefig(fig);plt.close(fig)
        fig=_page(plt,"Śledzenie linii rezonansowych","Położenie linii CW wraz z niepewnością środka dopasowania",page);page+=1
        axis=fig.add_axes([.12,.40,.81,.45])
        for entry,_ in cw:
            current=entry.get("measured_current_a",entry["current_a"])
            for line in (entry.get("calibration") or {}).get("lines",[]):
                axis.errorbar(current*field_factor,line["frequency_mhz"],yerr=line.get("center_std_mhz"),fmt="o",color=BLUE,ms=4,capsize=2)
        for entry,_ in cw:
            cal=entry.get("calibration")
            if cal:
                axis.plot(entry.get("measured_current_a",entry["current_a"])*field_factor,cal["frequency_mhz"],"s",color=ORANGE,ms=5)
        axis.set(ylabel="Częstotliwość (MHz)");field_axis(axis,[r["measured_current_a"] for r in rows],field_factor,logarithmic);_plot_style(axis)
        _paragraph(fig,.34,"Niebieskie punkty oznaczają wszystkie rozpoznane linie, pomarańczowe kwadraty częstotliwości wybrane do kalibracji impulsu MW. Słabsze lub nakładające się przejścia mogą nie tworzyć rozdzielonej pary. Zbadaj ich ciągłość przy zmianie natężenia cewki przed przypisaniem osi NV.")
        pdf.savefig(fig);plt.close(fig)
    modes=("RABI","PULSED_ODMR","T1","T2")
    for mode in modes:
        scans=[(entry,series) for entry,_,series,audit in runs if entry["mode"]==mode and entry["name"] in preferred]
        scans.sort(key=lambda item:item[0]["current_a"])
        if not scans: continue
        fig=_page(plt,f"{mode} w funkcji pola","Moc generatora −10 dBm · pole z kalibracji ODMR",page);page+=1
        axis=fig.add_axes([.12,.48,.81,.37])
        scale=1e-6 if mode=="PULSED_ODMR" else 1e9 if mode=="RABI" else 1e3 if mode=="T1" else 1e6
        xlabel={"PULSED_ODMR":"Częstotliwość (MHz)","RABI":"Czas MW (ns)","T1":"τ (ms)","T2":"2τ (µs)"}[mode]
        for entry,series in scans:
            line=axis.plot(series.x*scale,series.y,".",ms=2.3,alpha=.65,label=field_label(entry,field_factor))[0]
            fit=fits.get(entry["name"])
            if fit is not None:
                axis.plot(fit.x*scale,fit.y,lw=1.2,color=line.get_color(),ls="-" if reliable_fit(mode,fit.summary()) else ":")
        axis.set(xlabel=xlabel,ylabel=f"Sygnał ({series.y_unit or 'ratio'})");axis.legend(frameon=False,fontsize=8,ncol=3);_plot_style(axis)
        data=[]
        for entry,_ in scans:
            fit=entry.get("analysis_fit") or {};p=fit.get("parameters",{}) if reliable_fit(mode,fit) else {};row=[format_value(entry["current_a"]*field_factor),format_value(entry.get("measured_current_a",entry["current_a"])*field_factor)]
            if mode=="RABI": row.extend([format_value(p.get("rabi_mhz")),format_value(p.get("first_max_ns"),1)])
            elif mode=="PULSED_ODMR": row.extend([format_value(p.get("center_mhz")),format_value(p.get("height"))])
            else: row.extend([format_value(p.get("decay_s",0)*scale if "decay_s" in p and fit.get("identifiable",False) else None),format_value(p.get("decay_std_s",0)*scale if p.get("decay_std_s") is not None and fit.get("identifiable",False) else None)])
            row.append(format_value(fit.get("r_squared")))
            data.append(row)
        columns=["B zad. (mT)","B zm. (mT)",*{"RABI":["fR (MHz)","π rob. (ns)","R²"],"PULSED_ODMR":["f₀ (MHz)","Kontrast (p.p.)","R²"],"T1":["T1 (ms)","u (ms)","R²"],"T2":["T2 (µs)","u (µs)","R²"]}[mode]]
        _table(fig,[.075,.18,.85,min(.25,.035*(len(data)+1))],columns,data,fontsize=8.5)
        _paragraph(fig,.125,"Wybrano najlepszą próbę na każdy prąd; wszystkie skany i reszty są w pliku fity_pola.pdf. Linie ciągłe oznaczają rozpoznane parametry, kropkowane dopasowania o ograniczonej wiarygodności. Każdy skan ma własną częstotliwość i kalibrację π.",size=9.5)
        pdf.savefig(fig);plt.close(fig)
    return page


def parameter_rows(runs,factor,calibration):
    field_by_current={row["current_a"]:row for row in calibration}
    preferred=preferred_scans(runs)
    rows=[]
    for entry,doc,series,audit in runs:
        fit=entry.get("analysis_fit") or {}
        parameters=fit.get("parameters",{})
        current=entry.get("measured_current_a",entry["current_a"])
        field=field_by_current.get(entry["current_a"],{})
        mode=entry["mode"]
        config=doc["config"]
        reliable=bool(audit["valid"] and reliable_fit(mode,fit))
        row={"mode":mode,"run_id":doc["run_id"],"source":entry["data"],"current_target_a":entry["current_a"],
             "current_measured_a":current,"current_sd_a":entry.get("current_sd_a"),"field_coil_geometry_mt":current*factor,
             "outer_projection_from_cw_mt":field.get("outer_projection_mt"),"magnitude_from_cw_mt":field.get("magnitude_mt"),
             "power_dbm":config["power_dbm"],"frequency_mhz":config.get("frequency_hz",0)/1e6 or None,
             "pi_ns":config.get("pi_ns"),"pi2_ns":config.get("pi2_ns"),"scope_averages":audit["requested_averages"],
             "axis_spacing":config.get("axis_spacing","linear"),"signal_start_ns":config.get("signal_start_ns"),"signal_stop_ns":config.get("signal_stop_ns"),
             "valid":audit["valid"],"fit_identifiable":bool(fit.get("identifiable")),"parameter_reliable":reliable,
             "preferred_for_summary":entry["name"] in preferred,
             "model":fit.get("model"),"R2":fit.get("r_squared"),"delta_bic":fit.get("delta_bic"),
             "fit_error":entry.get("analysis_fit_error"),"signal_max":float(np.max(series.y)),"signal_min":float(np.min(series.y)),
             "signal_unit":series.y_unit or "ratio"}
        for key in ("center_mhz","center_std_mhz","fwhm_mhz","fwhm_std_mhz","height","height_std","lines",
                    "rabi_mhz","rabi_std_mhz","first_max_ns","first_max_contrast","pi_half_period_ns","envelope_ns",
                    "decay_s","decay_std_s","amplitude","range_in_tau","first_in_tau"):
            row[key]=parameters.get(key)
        alt=parameters.get("stretched") or {}
        row.update(stretched_decay_s=alt.get("decay_s"),stretched_exponent=alt.get("exponent"),
                   stretched_bic_improvement=alt.get("bic_improvement"))
        rows.append(row)
    return rows


def relaxation_window_rows(runs,fits):
    preferred=preferred_scans(runs)
    scans=[Scan(entry,doc,series,audit,fits[entry["name"]])
           for entry,doc,series,audit in runs
           if entry["mode"] in ("T1","T2") and audit["valid"] and entry["name"] in fits]
    metadata={scan.entry["name"]:scan for scan in scans}
    rows=[]
    for window in ((700,1050),(700,1800),(700,2500),(700,3500),(1000,2500),(1500,4500)):
        for result in compare_readout(scans,window):
            scan=metadata[result["scan"]]
            rows.append({"current_a":scan.entry["current_a"],"averages":scan.audit["requested_averages"],
                         "preferred":result["scan"] in preferred,
                         **{key:value for key,value in result.items() if key!="fit"},
                         "new_identifiable":reliable_fit(scan.entry["mode"],result["fit"])})
    return rows


def relaxation_window_page(pdf,rows,page,field_factor):
    selected={}
    for row in rows:
        if not row["preferred"]:
            continue
        key=(row["mode"],row["current_a"])
        if key not in selected or row["new_r_squared"]>selected[key]["new_r_squared"]:
            selected[key]=row
    if not selected:
        return
    fig=_page(plt,"Wrażliwość na okno odczytu","Ponowna integracja zarejestrowanych przebiegów CH2",page)
    data=[]
    for (mode,current),row in sorted(selected.items()):
        scale=1e3 if mode=="T1" else 1e6
        data.append([mode,f"{current*field_factor:.3f}",str(row["averages"]),
                     f"{row['new_start_ns']/1000:g}–{row['new_stop_ns']/1000:g}",
                     format_value(row["original_r_squared"]),format_value(row["new_r_squared"]),
                     format_value(row["original_parameter"]*scale),
                     format_value(row["new_parameter"]*scale)])
    _table(fig,[.075,.45,.85,.35],["Tryb","B (mT)","AVER","Okno (µs)","R² gł.","R² alt.","τ gł.","τ alt."],data,fontsize=8.0 if len(data)>10 else 8.5)
    y=_paragraph(fig,.392,"Czasy τ podano w ms dla T1 i µs dla T2. W głównej analizie zastosowano zapisane okno 0,7–4,5 µs. Dla każdej serii pokazano alternatywne okno z największym R² spośród sześciu sprawdzonych wariantów. Wyniki opisują wrażliwość estymacji na całkowanie przebiegu.")
    _paragraph(fig,y,"Wyniki wszystkich porównań, w tym SNR, rozpoznawalność zaniku i identyfikatory prób, znajdują się w okna_odczytu_finalne.csv. Czasy przy niskim R² są parametrami próbnych dopasowań. Dobór okna na podstawie tych samych przebiegów ma charakter eksploracyjny i wymaga niezależnego pomiaru dla potwierdzenia poprawy.",size=9.6)
    pdf.savefig(fig);plt.close(fig)


def coil_temperature_rows(manifest,runs,root,field_factor):
    rows=[]
    documents={entry["name"]:doc for entry,doc,_,_ in runs}
    for entry in manifest["scans"]:
        if entry["current_a"]<=0 or not entry.get("data"):
            continue
        doc=documents.get(entry["name"])
        if doc is None:
            path=root/entry["data"]
            if not path.exists():
                continue
            doc=json.loads(path.read_text(encoding="utf-8-sig"))
        for point in (doc.get("coil_snapshot") or {}).get("points",[]):
            state=point["after"]
            if state.get("resistance_ohm") is not None and state.get("read_at_utc"):
                rows.append({"time_utc":state["read_at_utc"],"source":entry["name"],"state":entry["state"],
                             "kind":"punkt","current_a":state["current_a"],"field_mt":state["current_a"]*field_factor,
                             "resistance_ohm":state["resistance_ohm"]})
    log=root/"campaign.log"
    if log.exists():
        pattern=re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d+) \| INFO \| Cewka ([\d.]+) A: przerwa na ostygnięcie \(R=([\d.]+) Ω\)")
        with log.open(encoding="utf-8") as stream:
            for line in stream:
                match=pattern.match(line)
                if match:
                    stamp=datetime.strptime(match[1],"%Y-%m-%d %H:%M:%S,%f").astimezone(timezone.utc).isoformat()
                    current=float(match[2])
                    rows.append({"time_utc":stamp,"source":"campaign.log","state":"COOLING","kind":"próba po chłodzeniu",
                                 "current_a":current,"field_mt":current*field_factor,"resistance_ohm":float(match[3])})
    for path in root.glob("cold_probe_*.json"):
        probe=json.loads(path.read_text(encoding="utf-8"))
        rows.append({"time_utc":probe["time_utc"],"source":path.name,"state":"COOLING","kind":"kontrola zimnej cewki",
                     "current_a":probe["target_current_a"],"field_mt":probe["target_current_a"]*field_factor,
                     "resistance_ohm":probe["resistance_ohm"]})
    return sorted(rows,key=lambda row:datetime.fromisoformat(row["time_utc"]))


def coil_temperature_page(pdf,rows,profile,manifest,page):
    if not rows:
        return
    origin=datetime.fromisoformat(manifest["started_utc"])
    hours=np.array([(datetime.fromisoformat(row["time_utc"])-origin).total_seconds()/3600 for row in rows])
    resistance=np.array([row["resistance_ohm"] for row in rows])
    fields=np.array([row["field_mt"] for row in rows])
    cold=profile.get("guard_resistance_ohm",profile["resistance_ohm"])
    change=100*(resistance/cold-1)
    fig=_page(plt,"Nadzór temperatury uzwojenia","Zależność R = U/I podczas kampanii i przerw chłodzenia",page)
    axis=fig.add_axes([.12,.48,.73,.34])
    plot=axis.scatter(hours,change,c=fields,cmap="viridis",s=8,alpha=.72)
    fig.colorbar(plot,cax=fig.add_axes([.88,.48,.025,.34]),label="Pole (mT)")
    axis.axhline(5,color=ORANGE,ls="--",label="Przerwa chłodząca +5%")
    axis.axhline(8,color="#b73342",ls=":",label="Przerwanie +8%")
    axis.set(xlabel="Czas od początku kampanii (h)",ylabel="Zmiana oporu (%)")
    axis.legend(frameon=False,fontsize=8,loc="best");_plot_style(axis)
    cooling=[row for row in rows if row["kind"]!="punkt"]
    ref=fig.add_axes([.12,.23,.81,.16])
    if cooling:
        times=[(datetime.fromisoformat(row["time_utc"])-origin).total_seconds()/3600 for row in cooling]
        ref.plot(times,[row["resistance_ohm"] for row in cooling],".",color=BLUE,ms=3)
        ref.axhline(cold*1.05,color=ORANGE,ls="--")
        ref.set(xlabel="Czas od początku (h)",ylabel="R prób (Ω)",title="Próby gotowości po chłodzeniu")
        _plot_style(ref)
    else:
        ref.axis("off")
        ref.text(.5,.5,"Brak zarejestrowanych przerw z przekroczeniem progu chłodzenia",ha="center",va="center",fontsize=9)
    _paragraph(fig,.18,f"Zimny opór odniesienia {cold:.4f} Ω. Wzrost oporu jest wskaźnikiem termicznym uzwojenia. Progi dotyczą pomiaru U/I, a prąd pozostaje ograniczony sprzętowo. Tabela termika_cewki.csv zawiera także próby po przerwach i dane nieukończonych skanów.",size=9.6)
    pdf.savefig(fig);plt.close(fig)


def write_campaign_index(out,manifest,result):
    final=manifest.get("coil_final") or {}
    final_off=final.get("enabled") is False and abs(final.get("current_a",float("inf")))<=.01
    final_text=f"OFF, prąd {final['current_a']:.4f} A" if final_off else "oczekuje na końcowe potwierdzenie OFF"
    lines=["# Kampania pomiarowa w funkcji pola magnetycznego", "",
           f"Stan kampanii **{result['state']}**. Ukończono {result['valid_combinations']}/{result['expected_combinations']} zaplanowanych kombinacji, {result['valid_scans']} poprawnych skanów (łącznie z powtórzeniami) i {result['valid_points']} punktów.","",
           f"HMP4040 CH4, cewka 100 zwojów, RF −10 dBm. Maksymalna nastawa 2,98 A. Maksymalny zarejestrowany prąd {result['max_measured_current_a']:.4f} A, liczba odczytów nadzorcy {result['monitoring']['readbacks']}. Stan końcowy {final_text}.","",
           "## Kalibracja", ""]
    projection=result["projection_calibration"]
    if projection:
        uncertainty=projection["slope_std_mt_per_a"]
        lines.append(f"- Efektywna projekcja z rozszczepienia grup zewnętrznych {projection['slope_mt_per_a']:.5f}" + (f" ± {uncertainty:.5f}" if uncertainty is not None else "") + f" mT/A (R² = {format_value(projection['r_squared'],6)}).")
    joint=result["joint_spin1_calibration"]
    if joint:
        best=joint["selected"]
        factor=best["magnitude_mt_per_a"]
        uncertainty=best["magnitude_std_mt_per_a"]
        lines.append(f"- Moduł pola z modelu spin-1 {factor:.5f} mT/A" + (f" ± {uncertainty:.5f} mT/A (niepewność lokalnego fitu)." if uncertainty is not None else "."))
        lines.append(f"- Przy {max(manifest['currents_a']):g} A model daje {factor*max(manifest['currents_a']):.4f} mT w próbce. Geometria środka cewki daje {result['geometry_factor_mt_per_a']*max(manifest['currents_a']):.4f} mT.")
        validation=[row["magnitude_mt_per_a"] for row in joint["leave_one_current_out"]]
        if validation:
            lines.append(f"- Walidacja z pomijaniem całych widm daje zakres {min(validation):.5f}–{max(validation):.5f} mT/A. Model zakłada cztery orientacje NV i liniową zależność pola od prądu.")
        pulsed=result.get("pulsed_spin1_calibration")
        if pulsed:
            lines.append(f"- Niezależne dopasowanie widm impulsowych daje {pulsed['selected']['magnitude_mt_per_a']:.5f} mT/A ({100*pulsed['relative_difference_to_cw']:+.1f}% względem CW). Rozbieżność wskazuje na wrażliwość wspólnego modelu na kontrasty i szerokości linii.")
    else:
        factor=result.get("field_axis_factor_mt_per_a")
        if factor:
            lines.append(f"- Oś pola wykorzystuje współczynnik kalibracji odniesienia {factor:.5f} mT/A.")
    if result.get("logarithmic_fields"):
        lines.append("- Dodatnie wartości pola rozmieszczono logarytmicznie, a widmo przy 0 A stanowi odniesienie kalibracyjne.")
    preferred={(row["mode"],row["current_target_a"]):row for row in result["parameters"] if row["preferred_for_summary"]}
    fields={row["current_a"]:row for row in result["rows"]}
    lines.extend(["", "## Wyniki według prądu", "",
                  "| I (A) | B z modelu (mT) | B∥ grupy (mT) | Kontrast CW (%) | Kontrast Pulsed (%) | Rabi (MHz) | Pierwsze maks. (ns) | T1 (ms) | T2 (µs) |",
                  "|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
    def fitted(mode,current,key,scale=1.):
        row=preferred.get((mode,current),{})
        value=row.get(key)
        return format_value(value*scale,3) if row.get("parameter_reliable") and value is not None else "—"
    for current in manifest["currents_a"]:
        measured=fields.get(current,{}).get("measured_current_a",current)
        field=fields.get(current,{})
        values=[f"{current:g}",format_value(measured*factor if factor is not None else None,4),
                format_value(field.get("outer_projection_mt"),4),fitted("CW",current,"height"),
                fitted("PULSED_ODMR",current,"height"),fitted("RABI",current,"rabi_mhz"),fitted("RABI",current,"first_max_ns"),
                fitted("T1",current,"decay_s",1e3),fitted("T2",current,"decay_s",1e6)]
        lines.append("| "+" | ".join(values)+" |")
    lines.extend(["", "Kontrasty odpowiadają amplitudzie dominującej dopasowanej linii. Rabi porównuje parę odczytów z impulsem MW i bez niego. Pierwsze maksimum dopasowanej krzywej wyznacza robocze π, zaokrąglone do 5 ns przy konfigurowaniu kolejnych sekwencji.","",
                  "Wartości T1 i T2 obejmują rozpoznane dopasowania (R² ≥ 0,5, ΔBIC > 6, pierwszy punkt ≤ 0,3τ i zakres ≥ 2τ). Puste komórki oznaczają brak przewidzianego skanu albo brak rozpoznanego parametru. Przy rozdzieleniu widma kalibracja impulsów korzysta z wybranej gałęzi rezonansowej. Zależności od pola obejmują więc również zmianę wzbudzanej grupy NV.","",
                  "Dla małych pól wzrost T1 może być związany z osłabieniem relaksacji krzyżowej pomiędzy orientacjami NV, opisanej przez Mrózka i in. [L04] oraz Jarmolę i in. [L06]. Porównanie czasów T2 wymaga uwzględnienia też orientacji, struktury nadsubtelnej i składu próbki.","",
                  "## Pliki", "",
                  "- [Raport PDF](raport_cewki_i_pola.pdf) i [wszystkie dopasowania z resztami](fity_pola.pdf).",
                  "- [Parametry fitów](parametry_fitow.csv), [punkty pomiarowe](punkty_pola.csv), [audyt danych](wyniki_i_audyt.csv).",
                  "- [Kalibracja ODMR](kalibracja_odmr.csv), [model spin-1](model_spin1_pole.csv), [walidacja modelu](model_spin1_walidacja.csv), [dane kalibracji JSON](kalibracja.json).",
                  "- [Statusy wszystkich prób](status_skanow.csv).",
                  f"- Surowe CSV, JSON i dzienniki JSONL znajdują się w kampanii `{result['campaign']}`.",
                  "- [Publikacje i instrukcje sprzętu](../../../literatura/README.md), [schemat pracy inżynierskiej](../../../docs/SCHEMAT_PRACY_INZYNIERSKIEJ_20261223.pdf).","" ] )
    if (out/"okna_odczytu_finalne.csv").is_file():
        lines.append("- [Porównanie okien odczytu](okna_odczytu_finalne.csv).")
    if (out/"termika_cewki.csv").is_file():
        lines.append("- [Termika cewki i przerwy chłodzenia](termika_cewki.csv).")
    (out/"README.md").write_text("\n".join(lines),encoding="utf-8")


def spin_trend_page(pdf,parameters,page,model_factor,logarithmic=False):
    fig=_page(plt,"Parametry dynamiki spinu","Zmiana w funkcji pola · wartości z rozpoznanych dopasowań",page)
    trend_specs=(("RABI","rabi_mhz","rabi_std_mhz",1.,"Częstotliwość Rabiego (MHz)"),
                 ("RABI","first_max_ns",None,1.,"Czas pierwszego maksimum (ns)"),
                 ("T1","decay_s","decay_std_s",1e3,"T1 (ms)"),
                 ("T2","decay_s","decay_std_s",1e6,"T2 echo (µs)"))
    for index,(mode,key,std,scale,label) in enumerate(trend_specs):
        axis=fig.add_axes([.12+.45*(index%2),.59-.31*(index//2),.36,.24])
        rows=[row for row in parameters if row["mode"]==mode and row["parameter_reliable"] and row["preferred_for_summary"] and row.get(key) is not None]
        if rows:
            axis.errorbar([row["current_measured_a"]*model_factor for row in rows],[row[key]*scale for row in rows],
                         yerr=[(row.get(std) or 0)*scale for row in rows] if std else None,fmt="o",color=BLUE,capsize=3)
        else:
            axis.text(.5,.5,"Brak rozpoznanej wartości",ha="center",va="center",transform=axis.transAxes,fontsize=9,color="#52627a")
        axis.set(ylabel=label);field_axis(axis,[row["current_target_a"] for row in rows],model_factor,logarithmic);_plot_style(axis)
    _paragraph(fig,.205,"Dla czasów relaksacji wymagano dodatkowo zakresu obejmującego co najmniej 2τ dopasowanego zaniku i pierwszego punktu przed 0,3τ. Częstotliwość i długość π zależą od wybranej gałęzi rezonansowej oraz sprzężenia MW do jej osi NV. Niepewności słupków są lokalnymi niepewnościami dopasowania.")
    pdf.savefig(fig);plt.close(fig)


def odmr_trend_page(pdf,parameters,checks,page,model_factor,pulsed_model=None,logarithmic=False):
    fig=_page(plt,"Widma CW i impulsowe","Kontrast, szerokość i niezależna weryfikacja rozszczepienia",page)
    for index,(key,std,label) in enumerate((("height","height_std","Kontrast dominującej linii (%)"),("fwhm_mhz","fwhm_std_mhz","FWHM (MHz)"))):
        axis=fig.add_axes([.12+.45*index,.58,.36,.25])
        for mode,color in (("CW",BLUE),("PULSED_ODMR",ORANGE)):
            rows=[row for row in parameters if row["mode"]==mode and row["parameter_reliable"] and row["preferred_for_summary"] and row.get(key) is not None]
            if rows:
                axis.errorbar([row["current_measured_a"]*model_factor for row in rows],[row[key] for row in rows],
                              yerr=[row.get(std) or 0 for row in rows],fmt="o",color=color,label=mode,capsize=2)
        axis.set(ylabel=label);field_axis(axis,[row["current_target_a"] for row in parameters if row["mode"] in ("CW","PULSED_ODMR") and row["preferred_for_summary"]],model_factor,logarithmic);axis.legend(frameon=False,fontsize=8);_plot_style(axis)
    if checks:
        data=[[format_value(row["current_a"]*model_factor,3),format_value(row["cw_projection_mt"],4),format_value(row["pulsed_projection_mt"],4),format_value(row["difference_mt"],4)] for row in checks]
        _table(fig,[.075,.375,.85,.115],["B (mT)","B∥ CW (mT)","B∥ Pulsed (mT)","Różnica (mT)"],data,fontsize=9.0)
    y=_paragraph(fig,.33,"Przy małym prądzie kilka przejść nakłada się, dlatego szerokość dopasowanej pojedynczej linii rośnie. Dla większych prądów widma rozdzielają się na grupy rezonansowe. Model spin-1 uwzględnia to nakładanie się linii.")
    if checks:
        y=_paragraph(fig,y,"Przy rozdzielonej zewnętrznej parze Pulsed ODMR dostarcza niezależnego pomiaru rozszczepienia. Zestawienie wykorzystuje środki tej samej zewnętrznej grupy rezonansów w obu widmach, z uwzględnieniem różnic szerokości i kontrastu.",size=9.6)
    if pulsed_model:
        selected=pulsed_model["selected"]
        difference=100*pulsed_model["relative_difference_to_cw"]
        _paragraph(fig,y,f"Wspólny model spin-1 widm impulsowych daje B/I = {selected['magnitude_mt_per_a']:.4f} mT/A ({difference:+.1f}% względem CW). Różnica określa wrażliwość kalibracji na sposób wzbudzania i model amplitud przejść. Główna kalibracja korzysta z siedmiu widm CW.",size=9.6)
    pdf.savefig(fig);plt.close(fig)


def literature_page(pdf,parameters,page):
    def measured(mode,key,scale=1.):
        values=[row[key]*scale for row in parameters if row["mode"]==mode and row["parameter_reliable"] and row["preferred_for_summary"] and row.get(key) is not None]
        if not values:return "—"
        return f"{min(values):.3g}–{max(values):.3g}" if len(values)>1 else f"{values[0]:.3g}"

    fig=_page(plt,"Porównanie z literaturą","Wartości dla różnych próbek oraz warunków pola i MW",page);page+=1
    comparison=[
        ["CW ODMR FWHM (MHz)",measured("CW","fwhm_mhz"),"Mrózek i in. [L05], HPHT, ok. 10 MHz przy 28 G"],
        ["Pulsed FWHM (MHz)",measured("PULSED_ODMR","fwhm_mhz"),"Dréau i in. [L08], rys. 5–6, mechanizm ograniczenia poszerzenia mocowego"],
        ["Rabi (MHz)",measured("RABI","rabi_mhz"),"Mrózek i in. [L05], 1,2 i 1,6 MHz. Sewani i in. [L16], 2,69 ± 0,02 MHz"],
        ["π robocze (ns)",measured("RABI","first_max_ns"),"Sewani i in. [L16], 144 ns, π/2 = 72 ns"],
        ["T1 (ms)",measured("T1","decay_s",1e3),"Jarmola i in. [L06], ok. 6 ms przy 300 K i 25 G. Sewani i in. [L16], 1,64 ± 0,25 ms"],
        ["T2 echo (µs)",measured("T2","decay_s",1e6),"Yang i in. [L17], 11,7 ± 0,2 przy 1,3 mT oraz 63 ± 10 przy 5,84 mT"],
        ["T2 echo (µs)",measured("T2","decay_s",1e6),"Rubinas i in. [L18], 57 ± 4 i 58 ± 8, HPHT przy 8,65 mT"]]
    for row in comparison:
        row[2]=fill(row[2],58)
    _table(fig,[.075,.43,.85,.39],["Wielkość","Kampania","Wynik literaturowy"],comparison,widths=[.25,.17,.58],fontsize=8.5)
    y=_paragraph(fig,.385,"Wartości z kampanii są zakresami wiarygodnych dopasowań przy różnych prądach, wszystkie przy mocy zadanej −10 dBm. Przy porównaniu Rabi uwzględnij moc docierającą do anteny, orientację NV i odstrojenie. T1 i T2 silnie zależą od temperatury, stężeń domieszek oraz rekonstrukcji osi i pola.")
    y=_paragraph(fig,y,"Mrózek i in. [L04, rys. 6–7] obserwowali zwiększoną szybkość relaksacji podłużnej przy degeneracji przejść różnych orientacji NV. Rozdzielanie widma wraz z polem może ograniczać tę relaksację krzyżową. Jarmola i in. [L06, rys. 3] opisują analogiczny mechanizm także w okolicy pola zerowego. Zmiany T2 zależą od orientacji i koncentracji defektów [L10–L11], a oddziaływania nadsubtelne mogą modulować echo [L17].",size=9.6)
    _paragraph(fig,y,"Źródła i pliki PDF są w literatura/README.md (L04–L08, L10–L11, L16–L18). Identyfikacja próbki wymaga informacji ze stanowiska.",size=9.6)
    pdf.savefig(fig);plt.close(fig)


def joint_model_page(pdf,joint,factor,page,logarithmic=False):
    best=joint["best"];reference=joint["reference_mhz"];currents=np.array([scan.current_a for scan in joint["scans"]])
    magnitude=best.magnitude_mt_per_a;std=best.magnitude_std_mt_per_a
    fig=_page(plt,"Moduł pola · wspólny model spin-1","Wspólne dopasowanie oryginalnych widm CW dla wszystkich prądów",page)
    fig.text(.075,.848,f"B/I = {magnitude:.4f} mT/A"+(f" ± {std:.4f} (fit)" if std is not None else ""),fontsize=16,fontweight="bold",color=BLUE)
    axis=fig.add_axes([.12,.51,.81,.30])
    for group in range(best.frequency_mhz.shape[1]):
        for branch in range(2):
            axis.plot(currents*magnitude,best.frequency_mhz[:,group,branch],lw=1.3,alpha=.75)
    for (entry,_),current in zip(joint["entries"],currents):
        for line in (entry.get("calibration") or {}).get("lines",[]):
            axis.errorbar(current*magnitude,line["frequency_mhz"],yerr=line.get("center_std_mhz"),fmt="o",color="#253550",ms=3,capsize=2)
    axis.set(ylabel="Częstotliwość (MHz)");field_axis(axis,currents,magnitude,logarithmic);_plot_style(axis)
    labels={"100":"[100]","110":"[110]","111":"[111]","free":"Kierunek swobodny"}
    rows=[]
    for model in joint["models"]:
        rows.append([labels[model.direction],f"{model.magnitude_mt_per_a:.4f}",f"{model.bic-best.bic:.1f}",
                     f"{np.mean([value for value in model.scan_r_squared if value is not None]):.3f}"])
    for direction in labels:
        if not any(model.direction==direction for model in joint["models"]):
            rows.append([labels[direction],"—","—","brak zbieżności"])
    _table(fig,[.075,.325,.85,.13],["Kierunek modelu","B/I (mT/A)","ΔBIC","Śr. R²"],rows,widths=[.34,.22,.21,.23],fontsize=9)
    values=[row["magnitude_mt_per_a"] for row in joint["validation"]]
    sensitivity=[best.magnitude_mt_per_a]+[model.magnitude_mt_per_a for model in joint["sensitivity"]]
    v=best.vector_mt_per_a/magnitude
    y=_paragraph(fig,.285,f"Przy najwyższym prądzie {currents.max():.3f} A model daje {magnitude*currents.max():.3f} mT w próbce. Model geometryczny środka cewki daje {factor*currents.max():.3f} mT. Kierunek w jednej z równoważnych baz kryształu NV: [{v[0]:.3f}, {v[1]:.3f}, {v[2]:.3f}].")
    validation_text=(f"Walidacja {len(values)}/{len(currents)} pominiętych widm daje B/I od {min(values):.4f} do {max(values):.4f} mT/A. " if values else "")
    y=_paragraph(fig,y,f"{validation_text}Zbieżne warianty D/E dają zakres {min(sensitivity):.4f}–{max(sensitivity):.4f} mT/A. Kolorowe linie oznaczają przewidywane przejścia, ciemne punkty środki zmierzonych grup.",size=9.6)
    _paragraph(fig,y,"Założenia: pole cewki proporcjonalne do prądu, stałe D, E = 0, wspólne wagi orientacji i niezależne szerokości linii. Model odtwarza nakładające się przejścia; bez identyfikacji osi NV pozostaje symetria kierunku. Niepewność fitu nie obejmuje wszystkich efektów systematycznych [L01, L12, L24].",size=9.3)
    pdf.savefig(fig);plt.close(fig)


def fit_pages(path,runs,fits,field_factor):
    if not runs:return
    temporary=path.with_name(path.name+".tmp")
    with PdfPages(temporary,metadata={"Title":"Dopasowania skanów NV w funkcji pola"}) as pdf:
        for page,(entry,doc,series,audit) in enumerate(runs,1):
            mode=entry["mode"]
            scale,label={"CW":(1e-6,"Częstotliwość (MHz)"),"PULSED_ODMR":(1e-6,"Częstotliwość (MHz)"),
                         "RABI":(1e9,"Czas impulsu MW (ns)"),"T1":(1e3,"τ (ms)"),"T2":(1e6,"2τ (µs)")}[mode]
            fig=_page(plt,f"{mode} · {field_label(entry,field_factor)}",f"{doc['run_id']}   |   {audit['points']} pkt   |   {audit['requested_averages']}× AVER   |   −10 dBm",page)
            top=fig.add_axes([.12,.51,.81,.34]);bottom=fig.add_axes([.12,.34,.81,.12],sharex=top)
            top.plot(series.x*scale,series.y,".",ms=4,color=BLUE,label="Pomiar")
            fit=fits.get(entry["name"])
            if fit is not None:
                top.plot(fit.x*scale,fit.y,color=ORANGE,lw=1.5,label="Model")
                residual=series.y-np.interp(series.x,fit.x,fit.y)
                bottom.plot(series.x*scale,residual,".",color=BLUE,ms=3)
                bottom.axhline(0,color="#52627a",lw=.8)
                title=f"{fit.model} | R² {fit.r_squared:.3f} | ΔBIC {fit.delta_bic:.1f}"
            else:
                title="Brak dopasowania";bottom.text(.5,.5,entry.get("analysis_fit_error","Brak poprawnego audytu"),ha="center",va="center",transform=bottom.transAxes,fontsize=8,wrap=True)
            top.set(ylabel=f"Sygnał ({series.y_unit or 'ratio'})",title=title);top.legend(frameon=False,fontsize=9)
            bottom.set(xlabel=label,ylabel="Reszta");_plot_style(top);_plot_style(bottom)
            config=doc["config"]
            note=f"Prąd rzeczywisty {entry.get('measured_current_a',entry['current_a']):.4f} A, maksymalny {format_value(audit['max_measured_current_a'],4)} A. Audyt {'poprawny' if audit['valid'] else 'z błędami'}, cewka {'OFF' if audit['coil_off'] else 'brak OFF'}."
            if mode=="RABI":
                note+=f" MW {config['frequency_hz']/1e6:.4f} MHz, sweep szerokości impulsu."
                if entry.get("calibrated_pi_ns") is not None:
                    note+=f" Wyznaczone π robocze {entry['calibrated_pi_ns']} ns."
            elif mode not in ("CW","PULSED_ODMR"):
                note+=f" MW {config['frequency_hz']/1e6:.4f} MHz, π {config['pi_ns']} ns, π/2 {config['pi2_ns']} ns."
            if fit is not None:
                p=fit.parameters
                if mode in ("CW","PULSED_ODMR"):
                    values=[f"{line['frequency_mhz']:.3f} MHz (FWHM {line['fwhm_mhz']:.2f} MHz, H {line['amplitude']:.2f}%)" for line in (fit.field or {}).get("lines",[])]
                    note+=" Linie: "+", ".join(values)+"."
                elif mode=="RABI":
                    note+=f" fR {format_value(p.get('rabi_mhz'))} MHz, pierwsze maksimum {format_value(p.get('first_max_ns'),1)} ns."
                elif p.get("decay_s") is not None:
                    value=p["decay_s"]*scale
                    note+=f" Czas zaniku {value:.3g} {'ms' if mode=='T1' else 'µs'}, zakres w jednostkach czasu zaniku {p.get('range_in_tau',0):.2f}."
                if not fit.identifiable:
                    note+=" Model nie spełnia przyjętych kryteriów rozpoznania parametru."
            _paragraph(fig,.275,note,size=9.6)
            pdf.savefig(fig);plt.close(fig)
    temporary.replace(path)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile",type=Path,default=ROOT/"dist/kalibracja_cewki.json")
    parser.add_argument("--probe",type=Path,default=ROOT/"dist/hmp4040_coil_stability_20261221.json")
    parser.add_argument("--campaign",type=Path)
    parser.add_argument("--output",type=Path,default=ROOT/"dist/raport_pomiarowy/magnetyka_20261221")
    args=parser.parse_args(argv)
    profile=json.loads(args.profile.read_text(encoding="utf-8-sig"));probe=json.loads(args.probe.read_text(encoding="utf-8-sig"))
    coil=SquareCoil(**profile["geometry"]);factor=coil.field_factor_mt_per_a();out=args.output;out.mkdir(parents=True,exist_ok=True)
    reference_factor=(profile.get("calibration") or {}).get("joint_spin1",{}).get("magnitude_mt_per_a") or factor
    limit=min(profile["max_current_a"],MAX_COIL_SETPOINT_A)
    currents=[i for i in np.linspace(0,3,13) if i<limit]+[limit]
    write_csv(out/"model_cewki.csv",[{"current_a":float(i),"field_geometry_mt":float(i*factor),"power_w":float(i*i*profile["resistance_ohm"]),"maximum_zeeman_split_mhz":float(2*GAMMA_MHZ_PER_MT*i*factor)} for i in currents])
    write_csv(out/"odczyty_cewki.csv",probe["records"])
    plt.rcParams.update({"font.family":"DejaVu Sans","pdf.fonttype":42,"font.size":10})
    report=out/"raport_cewki_i_pola.pdf"
    temporary=report.with_name(report.name+".tmp")
    with PdfPages(temporary,metadata={"Title":"Cewka kwadratowa i pomiary NV w funkcji pola"}) as pdf:
        if args.campaign:
            manifest,runs,fits=load_runs(args.campaign)
            if not manifest["simulated"]:
                rows=calibration_rows(runs,factor);projection=fit_slope(rows,"outer_projection_mt");magnitude=fit_slope(rows,"magnitude_mt");trace_fit=fit_slope(rows,"trace_magnitude_mt")
                parameters=parameter_rows(runs,factor,rows)
                joint=None
                try:
                    joint=joint_calibration(runs,projection,factor)
                except (ValueError,RuntimeError) as exc:
                    print(f"Model wspólny pola: {exc}")
                model_factor=joint["best"].magnitude_mt_per_a if joint else reference_factor
                field_source="model spin-1 bieżącej kampanii" if joint else "kalibracja odniesienia z profilu cewki"
                logarithmic=logarithmic_fields(manifest["currents_a"])
                coil_pages(pdf,profile,probe,factor,model_factor)
                joint_summary=None
                checks=pulsed_projection_check(runs,rows)
                pulsed_model=pulsed_model_check(runs,joint)
                write_csv(out/"odmr_pulsed_kontrola_pola.csv",checks)
                if joint:
                    joint_summary={"reference_mhz":joint["reference_mhz"],"selected":joint["best"].summary(),
                                   "candidates":[model.summary() for model in joint["models"]],
                                   "sensitivity":[model.summary() for model in joint["sensitivity"]],"leave_one_current_out":joint["validation"],"failures":joint["failures"]}
                    write_csv(out/"model_spin1_walidacja.csv",joint["validation"])
                    best=joint["best"]
                    write_csv(out/"model_spin1_widma.csv",[{"current_a":scan.current_a,"frequency_mhz":float(x),"contrast_pp":float(y),"model_pp":float(pred)}
                              for scan,model in zip(joint["scans"],best.fitted) for x,y,pred in zip(scan.x_mhz,scan.y,model)])
                    write_csv(out/"model_spin1_pole.csv",[{"current_a":scan.current_a,"magnitude_model_mt":scan.current_a*best.magnitude_mt_per_a,
                              "geometry_center_mt":scan.current_a*factor,"predicted_transitions_mhz":best.frequency_mhz[i].tolist(),"D_mhz":float(best.zero_field_mhz[i]),"width_mhz":float(best.widths_mhz[i]),"R2":best.scan_r_squared[i]}
                              for i,scan in enumerate(joint["scans"])])
                    for row in parameters:
                        row["field_spin1_model_mt"]=row["current_measured_a"]*best.magnitude_mt_per_a
                for row in parameters:
                    row["field_mt"]=row["current_measured_a"]*model_factor
                    row["field_source"]=field_source
                for row in rows:
                    row["field_mt"]=row["measured_current_a"]*model_factor
                write_csv(out/"kalibracja_odmr.csv",rows)
                write_csv(out/"parametry_fitow.csv",parameters)
                readout_rows=relaxation_window_rows(runs,fits)
                write_csv(out/"okna_odczytu_finalne.csv",readout_rows)
                thermal_rows=coil_temperature_rows(manifest,runs,args.campaign,model_factor)
                write_csv(out/"termika_cewki.csv",thermal_rows)
                write_csv(out/"status_skanow.csv",[{"name":entry["name"],"mode":entry["mode"],"current_a":entry["current_a"],"state":entry["state"],"points":entry.get("points"),"expected_points":entry["config"]["points"],"error":entry.get("error"),"fit_error":entry.get("fit_error"),"data":entry.get("data"),"coil_final":entry.get("coil_final")} for entry in manifest["scans"]])
                write_csv(out/"wyniki_i_audyt.csv",[{"mode":entry["mode"],"current_a":entry["current_a"],"measured_current_a":entry.get("measured_current_a"),"data":entry["data"],**audit,"fit":entry.get("analysis_fit"),"calibration":entry.get("calibration")} for entry,doc,series,audit in runs])
                point_rows = []
                for entry,doc,series,audit in runs:
                    for x,y,record in zip(series.x,series.y,doc["coil_snapshot"]["points"]):
                        before,after = record["before"],record["after"]
                        actual = (before["current_a"]+after["current_a"])/2
                        point_rows.append({"run_id":doc["run_id"],"mode":entry["mode"],"data":entry["data"],"valid":audit["valid"],
                                           "index":record["index"],"x":float(x),"x_unit":"Hz" if entry["mode"] in ("CW","PULSED_ODMR") else "s",
                                           "signal":float(y),"signal_unit":series.y_unit or "ratio","current_target_a":entry["current_a"],
                                           "current_before_a":before["current_a"],"current_after_a":after["current_a"],
                                           "voltage_before_v":before["voltage_v"],"voltage_after_v":after["voltage_v"],
                                           "resistance_before_ohm":before.get("resistance_ohm"),"resistance_after_ohm":after.get("resistance_ohm"),
                                           "field_geometry_mt":actual*factor,"field_spin1_model_mt":actual*joint["best"].magnitude_mt_per_a if joint else None,
                                           "field_mt":actual*model_factor,"field_source":field_source})
                write_csv(out/"punkty_pola.csv",point_rows)
                summary_page(pdf,manifest,runs,profile,model_factor,field_source,thermal_rows)
                page=experiment_pages(pdf,runs,rows,projection,magnitude,trace_fit,factor,fits,limit,model_factor,logarithmic)
                if joint:
                    joint_model_page(pdf,joint,factor,page,logarithmic);page+=1
                odmr_trend_page(pdf,parameters,checks,page,model_factor,pulsed_model,logarithmic);page+=1
                spin_trend_page(pdf,parameters,page,model_factor,logarithmic);page+=1
                literature_page(pdf,parameters,page);page+=1
                relaxation_window_page(pdf,readout_rows,page,model_factor)
                coil_temperature_page(pdf,thermal_rows,profile,manifest,page+int(bool(readout_rows)))
                fit_pages(out/"fity_pola.pdf",runs,fits,model_factor)
                monitoring=monitor_summary(manifest)
                valid=[record for record in runs if record[3]["valid"]]
                result={"campaign":str(args.campaign),"state":manifest["state"],"geometry_factor_mt_per_a":factor,
                        "field_axis_factor_mt_per_a":model_factor,"field_axis_source":field_source,"logarithmic_fields":logarithmic,
                        "projection_calibration":projection,"magnitude_calibration":magnitude,
                        "spin1_constant_D_calibration":trace_fit,"joint_spin1_calibration":joint_summary,
                        "pulsed_projection_check":checks,"pulsed_spin1_calibration":pulsed_model,"coil_final":manifest.get("coil_final"),
                        "monitoring":monitoring,"max_measured_current_a":max(monitoring["max_abs_current_a"],
                            max((audit["max_measured_current_a"] or 0 for _,_,_,audit in runs),default=0)),
                        "valid_scans":len(valid),"valid_points":sum(audit["points"] for _,_,_,audit in valid),
                        "valid_combinations":len({(entry["current_a"],entry["mode"]) for entry,_,_,_ in valid}),
                        "expected_combinations":len(manifest["currents_a"])+len(manifest["pulse_currents_a"])*(len(manifest["modes"])-1),
                        "rows":rows,"parameters":parameters}
                (out/"kalibracja.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
                write_campaign_index(out,manifest,result)
            else:
                coil_pages(pdf,profile,probe,factor,reference_factor)
        else:
            coil_pages(pdf,profile,probe,factor,reference_factor)
    temporary.replace(report)
    print(report)


if __name__=="__main__":
    main()

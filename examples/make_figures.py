"""Rebuild manuscript figures from the bundled input and replay ledgers.

Optional dependency for figure production: matplotlib.
"""
import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle
from matplotlib.lines import Line2D


INK, BLUE, TEAL, GOLD, GRID = "#192a3a", "#346b98", "#196f70", "#aa6429", "#ced7de"
plt.rcParams.update({"font.size": 10, "font.family": "DejaVu Sans", "axes.labelcolor": INK,
                     "xtick.color": INK, "ytick.color": INK, "text.color": INK,
                     "pdf.fonttype": 42, "svg.fonttype": "none"})


def save(fig, folder, name):
    for fmt in ("png", "pdf"):
        fig.savefig(folder / f"{name}.{fmt}", dpi=285, bbox_inches="tight", pad_inches=.06, facecolor="white")
    plt.close(fig)


def architecture(folder, cfg):
    fig, ax = plt.subplots(figsize=(7.4, 3.55))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 5.1)
    ax.axis("off")
    ax.text(.06, 4.86, "A   Conveyor geometry in the replay", weight="bold", fontsize=11.8)
    left, right, scale = .42, 9.49, 4.05
    ax.add_patch(Rectangle((left,3.65),right-left,.40,ec=BLUE,fc="#f2f5f8",linewidth=1))
    x1=left+scale*cfg["window_in_m"]; x2=left+scale*cfg["window_out_m"]
    ax.add_patch(Rectangle((x1,3.65),x2-x1,.40,ec=TEAL,fc="#c5e2dc"))
    ax.plot([left,left],[3.38,4.17],color=INK,lw=1.2)
    ax.text(left,4.27,"Camera origin",ha="left",fontsize=9.5)
    ax.text((x1+x2)/2,4.27,"Pick window",ha="center",fontsize=9.5)
    ax.text(left,3.20,"0 m",ha="left",fontsize=9.3)
    ax.text((x1+x2)/2,3.20,f'{cfg["window_in_m"]:.2f}–{cfg["window_out_m"]:.2f} m',ha="center",fontsize=9.3)
    ax.annotate("",(5.77,3.85),(3.30,3.85),arrowprops=dict(arrowstyle="->",color=BLUE,lw=1.6))
    ax.text(4.52,4.12,f'Nominal {cfg["belt_m_s"]:.1f} m/s',ha="center",fontsize=9.2)
    ax.text(.06,2.61,"B   Information available to the scheduler and evaluator",weight="bold",fontsize=11.8)
    def box(x,y,w,h,s,fc):
        ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle="round,pad=0.025,rounding_size=0.10",
                                    fc=fc,ec="#8da4b4",lw=.9))
        ax.text(x+w/2,y+h/2,s,ha="center",va="center",fontsize=9.5,linespacing=1.15)
    box(.12,1.31,2.00,.77,"Time-aligned\ndetector boxes","#edf3f7")
    box(2.63,1.31,2.04,.77,"Suppression and\nbelt tracking","#edf3f7")
    box(5.21,1.31,1.90,.77,"Single-arm\nreservations","#e6f2ed")
    box(7.72,1.31,2.14,.77,"Contact and\nmiss ledger","#e6f2ed")
    box(7.72,.08,2.14,.72,"Object passages\nand reference encoder","#fcf4e9")
    for a,b in ((2.14,2.59),(4.70,5.17),(7.14,7.68)):
        ax.annotate("",(b,1.69),(a,1.69),arrowprops=dict(arrowstyle="->",color=INK,lw=1.15))
    ax.annotate("",(8.79,1.28),(8.79,.84),arrowprops=dict(arrowstyle="->",color=GOLD,lw=1.2))
    box(2.63,.08,4.48,.72,"Controller encoder packets at receipt time","#e8f2f3")
    for x in (3.64,6.15):
        ax.annotate("",(x,1.28),(x,.84),arrowprops=dict(arrowstyle="->",color=TEAL,lw=1.1))
    fig.subplots_adjust(left=.01,right=.99,top=.98,bottom=.01)
    save(fig,folder,"geometry_and_workflow")


def conflict(folder, examples):
    fig,ax=plt.subplots(figsize=(7.4,2.75))
    palette={"A":("#c9e4df",TEAL),"B":("#d9e5ee",BLUE)}
    for y,policy in ((1,"confidence"),(0,"deadline")):
        path=examples/"conflict_expected"/policy
        with (path/"contacts.csv").open(encoding="utf-8") as f:
            ids={r["track_id"]:r["object_id"] for r in csv.DictReader(f)}
        with (path/"decisions.csv").open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                k=ids[r["track_id"]]
                start,contact,end=(float(r[z]) for z in ("decision_s","contact_s","release_s"))
                fill,edge=palette[k]
                ax.barh(y,end-start,left=start,height=.38,color=fill,edgecolor=edge,zorder=2)
                ax.scatter([contact],[y],s=40,color=edge,edgecolor="#ffffff",lw=.65,zorder=3)
                ax.text((start+contact)/2,y+0.015,k,ha="center",va="center",weight="bold",color=edge)
    for x,lab in ((.44,"A exits 0.44 s"),(.74,"B exits 0.74 s")):
        ax.vlines(x,-.60,1.44,linestyles=(0,(3,3)),color="#747879",lw=.85,zorder=1)
        ax.text(x,1.58,lab,fontsize=9,ha="center")
    ax.set_xlim(.28,.93);ax.set_ylim(-.62,1.86)
    ax.set_yticks([1,0],["Confidence first","Earliest exit first"])
    ax.set_xticks([.3,.4,.5,.6,.7,.8,.9])
    ax.set_xlabel("Time from recording origin (s)",fontsize=10)
    ax.tick_params(axis="y",length=0,pad=7)
    ax.spines[["top","left","right"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.legend([Rectangle((0,0),1,1,fc="#e6ecef",ec="#718596"),
               Line2D([],[],marker="o",color=INK,lw=0,markersize=5)],
              ["Arm reserved","Modelled contact"],ncol=2,loc="upper center",
              bbox_to_anchor=(.52,-.29),frameon=False,fontsize=9)
    fig.subplots_adjust(left=.18,right=.97,top=.95,bottom=.32)
    save(fig,folder,"conflict_timeline")


def encoder_motion(folder, examples):
    path = examples / "encoder_slowdown"
    with (path / "encoder.csv").open(encoding="utf-8") as f:
        readings = list(csv.DictReader(f))
    times = [float(row["t_s"]) for row in readings]
    positions = [float(row["distance_m"]) for row in readings]
    cfg = json.loads((path / "config.json").read_text(encoding="utf-8"))
    with (examples / "encoder_slowdown_expected/deadline/decisions.csv").open(encoding="utf-8") as f:
        decision = next(csv.DictReader(f))
    tc, predicted = float(decision["contact_s"]), float(decision["x_m"])
    with (examples / "encoder_slowdown_expected/deadline/contacts.csv").open(encoding="utf-8") as f:
        measured = float(next(csv.DictReader(f))["belt_position_m"]) - positions[0]
    fig, ax = plt.subplots(figsize=(7.35,2.6))
    ax.axhspan(cfg["window_in_m"],cfg["window_out_m"],color="#e0eae7",zorder=0)
    ax.text(.015,2.02,"Pick window",va="center",fontsize=9,color=TEAL)
    ax.plot(times,[cfg["belt_m_s"]*t for t in times],color=BLUE,ls="--",lw=1.9,label="Nominal predictor")
    ax.plot(times,positions,color=TEAL,lw=2,marker="o",ms=3,label="Synthetic encoder")
    ax.vlines(tc,0,predicted,colors="#7b8587",linestyles=":",lw=1)
    ax.annotate("2.00 m planned",(tc,predicted),xytext=(.64,2.33),
                arrowprops=dict(arrowstyle="-",color=BLUE),color=BLUE,fontsize=9)
    ax.annotate(f"{measured:.2f} m reconstructed",(tc,measured),xytext=(.85,1.2),
                arrowprops=dict(arrowstyle="-",color=TEAL),color=TEAL,fontsize=9)
    ax.set_xlim(0,1.21)
    ax.set_ylim(0,3.17)
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Longitudinal position (m)")
    ax.set_yticks([0,1,2,3])
    ax.set_xticks([0,.2,.4,.6,.8,1,1.2])
    ax.spines[["top","right"]].set_visible(False)
    ax.grid(axis="y",color="#e4e8ea",lw=.55)
    ax.set_axisbelow(True)
    ax.legend(loc="upper left",ncol=2,frameon=False,fontsize=9)
    fig.subplots_adjust(left=.1,right=.98,top=.95,bottom=.26)
    save(fig,folder,"encoder_reference")


def delivery_timeline(folder, examples):
    fig, axes = plt.subplots(1, 2, figsize=(7.55, 2.65), sharey=True)
    for ax, subdir, title in zip(axes, ("async_buffer_expected", "async_drop_expected"),
                                 ("A  Wait for earlier frames", "B  Drop stale frames")):
        with (examples / subdir / "frame_timing.csv").open(encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        for row in rows:
            y, raw = int(row["frame"]), float(row["raw_ready_s"])
            ax.scatter(raw, y, s=70, facecolors="white", edgecolors=BLUE, linewidths=1.4, zorder=4)
            if row["tracker_ready_s"]:
                released = float(row["tracker_ready_s"])
                ax.plot([raw,released], [y,y], color=BLUE, lw=2.1, zorder=2)
                ax.scatter(released,y,marker="D",s=24,color=TEAL,zorder=5)
            else:
                ax.scatter(raw,y,marker="x",s=46,color=GOLD,linewidths=1.6,zorder=5)
        ax.axvline(.76,ls=":",lw=1,color="#69777b")
        ax.set(xlim=(-.025,.875),ylim=(2.5,-.52),xticks=[0,.2,.4,.6,.8])
        ax.set_yticks([0,1,2],["Frame 0","Frame 1","Frame 2"])
        ax.set_title(title,loc="left",fontsize=10,weight="bold",pad=7)
        ax.set_xlabel("Time from origin (s)",fontsize=9)
        ax.spines[["top","right","left"]].set_visible(False)
        ax.tick_params(axis="y",length=0)
        ax.grid(axis="y",lw=.6,color="#e5e9ec",zorder=0)
    legend = [Line2D([],[],marker="o",ls="",color=BLUE,markerfacecolor="white"),
              Line2D([],[],marker="D",ls="",color=TEAL,markersize=5),
              Line2D([],[],marker="x",ls="",color=GOLD)]
    fig.legend(legend,["Detector ready","Released to tracker","Discarded"],loc="lower center",
               bbox_to_anchor=(.52,.015),ncol=3,frameon=False,fontsize=8.7)
    fig.subplots_adjust(left=.105,right=.98,top=.83,bottom=.37,wspace=.18)
    save(fig,folder,"delivery_timeline")


def outlet_bounds(folder, examples):
    data = json.loads((examples/"outlet_trace_expected/outlets/summary.json").read_text(encoding="utf-8"))
    fig, ax = plt.subplots(figsize=(7.3, 2.48))
    labels, positions = [], [3.2, 2.25, 1.05, .10]
    for i, (group, unit) in enumerate((("target", "count"), ("target", "mass"),
                                       ("non_target", "count"), ("non_target", "mass"))):
        row = data[group]
        interval = row["count_reject_fraction"] if unit == "count" else row["mass"]["reject_fraction"]
        lo, hi = 100*interval["lower"], 100*interval["upper"]
        y = positions[i]
        color = TEAL if group == "target" else BLUE
        ax.hlines(y, lo, hi, color=color, lw=3)
        ax.scatter([lo,hi], [y,y], color=color, s=31, zorder=3)
        for x,align,dx in ((lo,"right",-2.1),(hi,"left",2.1)):
            ax.text(x+dx,y,f"{x:.1f}".rstrip("0").rstrip(".")+"%",ha=align,va="center",fontsize=8.6)
        category = "Target" if group == "target" else "Non-target"
        labels.append(category + (" objects" if unit == "count" else " mass"))
    ax.set_yticks(positions, labels)
    ax.set_ylim(-.45,3.72);ax.set_xlim(0,100)
    ax.set_xticks([0,20,40,60,80,100])
    ax.set_xlabel("Share of the incoming class routed to the reject outlet (%)")
    ax.tick_params(axis="y", length=0, pad=7)
    ax.spines[["top","right","left"]].set_visible(False)
    ax.grid(axis="x", color="#e1e7e8", lw=.7)
    ax.set_axisbelow(True)
    fig.subplots_adjust(left=.23,right=.98,bottom=.29,top=.97)
    save(fig,folder,"outlet_bounds")


def power_cycles(folder, examples):
    with (examples / "power_cycles/meter.csv").open(encoding="utf-8") as f:
        samples = list(csv.DictReader(f))
    with (examples / "power_cycles/cycles.csv").open(encoding="utf-8") as f:
        cycles = list(csv.DictReader(f))
    t = [float(r["t_s"]) for r in samples]
    watts = [float(r["active_power_w"]) for r in samples]
    fig, ax = plt.subplots(figsize=(7.4, 2.65))
    for c in cycles:
        start, end = float(c["start_s"]), float(c["end_s"])
        ax.axvspan(start, end, color="#E5EFF1", zorder=0)
        for edge in (start, end):
            ax.axvline(edge, color="#759095", ls=":", lw=1, zorder=1)
        ax.text((start+end)/2, 129, "Cycle "+c["cycle_id"], ha="center", va="center",
                color=TEAL, fontsize=10, fontweight="bold")
    ax.axhline(0, color="#69777b", lw=.8)
    ax.plot(t, watts, color=BLUE, lw=1.9, marker="o", markersize=4, zorder=3)
    ax.set(xlim=(-.015,1.215), ylim=(-126,151), xticks=[0,.2,.4,.6,.8,1,1.2],
           yticks=[-100,-50,0,50,100], xlabel="Time from recording origin (s)", ylabel="Signed active power (W)")
    ax.spines[["top","right"]].set_visible(False)
    ax.grid(axis="y", color="#e2e8ea", lw=.55)
    ax.set_axisbelow(True)
    fig.subplots_adjust(left=.105,right=.99,bottom=.25,top=.96)
    save(fig, folder, "power_cycles")


def clock_evidence(folder, examples):
    with (examples / "clock_study_results/deadlines.csv").open(encoding="utf-8") as stream:
        deadlines = list(csv.DictReader(stream))
    with (examples / "host_clock_results/checks.csv").open(encoding="utf-8") as stream:
        checks = list(csv.DictReader(stream))
    with (examples / "host_clock_measurement/readings_ns.csv").open(encoding="utf-8") as stream:
        times = {row["pair"]:int(row["device_ns"])/1e9 for row in csv.DictReader(stream)}
    fig, (a,b) = plt.subplots(1,2,figsize=(8.0,2.7))
    for y, mode in enumerate(("latest","midpoint","earliest")):
        for n, marker, color in [(1,"o",BLUE),(2,"s",TEAL)]:
            x = [float(r["central_ready_s"])*1000 for r in deadlines
                 if r["scenario"]==mode and int(r["modelled_contacts"])==n]
            a.scatter(x,[y]*len(x),marker=marker,s=22,facecolors=color if n==2 else "white",
                      edgecolors=color,linewidth=.9,zorder=3)
    a.set_title("A   Synthetic deadline sweep",loc="left",fontsize=11,fontweight="bold")
    a.set_yticks([0,1,2],["Latest","Midpoint","Earliest"])
    a.set(xlim=(296,404),ylim=(-.6,2.55),xticks=[300,325,350,375,400],xlabel="Central ready time (ms)")
    a.axvline(360,ls=":",lw=1,color="#6f7e85")
    a.legend([Line2D([],[],marker="s",ls="",color=TEAL),Line2D([],[],marker="o",ls="",color=BLUE,
              markerfacecolor="white")],["2 contacts","1 contact"],ncol=2,frameon=False,fontsize=8,
              loc="upper center",bbox_to_anchor=(.5,-.33),handlelength=.9)
    x=[times[r["pair"]] for r in checks]
    half=[float(r["bracket_width_us"])/2 for r in checks]
    residual=[float(r["midpoint_minus_bracket_center_us"]) for r in checks]
    b.vlines(x,[-h for h in half],half,color="#8b9ba5",lw=1.0)
    b.scatter(x,residual,s=10,color=TEAL,zorder=3)
    b.axhline(0,lw=.6,color="#6f7e85")
    b.set_title("B   Measured host clocks",loc="left",fontsize=11,fontweight="bold")
    b.set(xlabel="Elapsed device time (s)",ylabel="Time residual (µs)",xticks=[0,1,2,3,4])
    b.legend([Line2D([],[],color="#8b9ba5",lw=2),Line2D([],[],marker="o",ls="",color=TEAL,markersize=4)],
             ["Read bracket","Mapped midpoint"],ncol=2,frameon=False,fontsize=8,
             loc="upper center",bbox_to_anchor=(.5,-.33),handlelength=1.0)
    for ax in (a,b):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",color="#e3e8e9",lw=.55)
        ax.set_axisbelow(True)
        ax.tick_params(labelsize=8.8)
    fig.subplots_adjust(left=.09,right=.985,top=.85,bottom=.37,wspace=.43)
    save(fig,folder,"clock_evidence")



def plane_evidence(folder, examples):
    with (examples/"geometry_results/offset_sweep.csv").open(newline="") as stream:
        cases = [r for r in csv.DictReader(stream) if r["policy"] == "deadline"]
    with (examples/"geometry_results/board_summary.csv").open(newline="") as stream:
        views = [r for r in csv.DictReader(stream) if float(r["limit_mm"]) == 2.5]
    fig,(a,b) = plt.subplots(1,2,figsize=(8.5,2.95))
    fig.subplots_adjust(left=.08,right=.99,bottom=.25,top=.82,wspace=.33)
    for ax in (a,b):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",color=GRID,linewidth=.55,alpha=.8)
        ax.set_axisbelow(True)
    xx=[int(r["offset_mm"]) for r in cases]
    yy=[int(r["contacts"]) for r in cases]
    a.axvspan(-50,50,color=TEAL,alpha=.07)
    a.scatter(xx,yy,s=15,color=TEAL,zorder=3)
    a.set(xlim=(-85,85),ylim=(-.18,2.3),xticks=[-80,-40,0,40,80],yticks=[0,1,2],
          xlabel="Longitudinal offset (mm)",ylabel="Targets contacted")
    a.set_title("A   Two-target replay",loc="left",fontsize=11,weight="bold")
    vx=[int(r["view"]) for r in views]
    b.plot(vx,[float(r["rms_mm"]) for r in views],"o",color=TEAL,label="RMS",markersize=5)
    b.plot(vx,[float(r["max_mm"]) for r in views],"D",markerfacecolor="white",markeredgecolor=BLUE,
           label="Maximum",markersize=5)
    b.axhline(.5,color=GOLD,ls="--",lw=1.1)
    b.set(xlim=(.65,5.35),ylim=(0,1.05),xticks=vx,yticks=[0,.25,.5,.75,1],
          xlabel="Photographed board view",ylabel="Check error (mm)")
    b.legend(frameon=False,loc="lower left",ncol=2,handletextpad=.1,columnspacing=.8,fontsize=9)
    b.set_title("B   Held-out board corners",loc="left",fontsize=11,weight="bold")
    save(fig,folder,"plane_evidence")



def received_motion(folder, examples):
    with (examples/"motion_results/paired.csv").open(newline="") as stream:
        cases = list(csv.DictReader(stream))
    with (examples/"shaft_results/pooled.csv").open(newline="") as stream:
        data = list(csv.DictReader(stream))
    fig,(a,b) = plt.subplots(1,2,figsize=(8.7,3.1))
    fig.subplots_adjust(left=.08,right=.98,bottom=.24,top=.81,wspace=.43)
    for ax in (a,b):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",color=GRID,linewidth=.55)
        ax.set_axisbelow(True)
    xx=list(range(len(cases)))
    a.bar([x-.18 for x in xx],[int(r["nominal_contacts"]) for r in cases],.34,color="#c3cfda",label="Fixed speed")
    a.bar([x+.18 for x in xx],[int(r["feedback_contacts"]) for r in cases],.34,color=TEAL,label="Feedback")
    a.scatter([xx[-1]+.18],[0],marker="_",s=95,color=TEAL,clip_on=False)
    a.set(xticks=xx,xticklabels=[r["delay_ms"] for r in cases],yticks=[0,10,20,30,40],
          ylim=(0,41),xlabel="Packet delay (ms)",ylabel="Contacts / 40 cases")
    a.legend(frameon=False,fontsize=9,ncol=2,loc="upper center",columnspacing=.8)
    a.set_title("A   Synthetic conveyor",loc="left",fontsize=11,weight="bold")
    h=[int(r["horizon_ms"]) for r in data]
    b.plot(h,[float(r["fixed_mae_deg"]) for r in data],color=BLUE,marker="s",mfc="white",label="Fixed speed")
    b.plot(h,[float(r["receipt_mae_deg"]) for r in data],color=TEAL,marker="o",label="Two samples")
    b.set(xticks=h,yticks=[0,2,4,6],ylim=(-.15,6.65),xlabel="Forecast horizon (ms)",ylabel="Mean absolute error (°)")
    b.legend(frameon=False,fontsize=9,loc="upper left")
    b.set_title("B   Measured shaft rotation",loc="left",fontsize=11,weight="bold")
    save(fig,folder,"received_motion")


def reference_coverage_evidence(folder, examples):
    with (examples/"reference_gap_expected/deadline/reference_coverage/candidates.csv").open(newline="") as f:
        pairs=list(csv.DictReader(f))
    with (examples/"coverage_results/shaft_summary.csv").open(newline="") as f:
        groups=list(csv.DictReader(f))
    fig,(a,b)=plt.subplots(1,2,figsize=(8.65,3.18))
    fig.subplots_adjust(left=.10,right=.98,bottom=.23,top=.81,wspace=.39)
    for ax in (a,b):
        ax.spines[["top","right"]].set_visible(False)
        ax.set_axisbelow(True)
    gate=pairs[0]
    a.axvspan(float(gate["gate_low_m"]),float(gate["gate_high_m"]),color=GOLD,alpha=.25)
    a.text(2,1.53,"contact gate",ha="center",fontsize=9,color="#714f1b")
    for i,r in enumerate(pairs):
        low,high=float(r["x_low_m"]),float(r["x_high_m"])
        if low==high:
            a.scatter(low,1-i,s=34,color=TEAL,zorder=3)
        else:
            a.plot([low,high],[1-i,1-i],color=BLUE,linewidth=2,marker="|",markersize=9)
    a.set(xlim=(1.40,2.60),ylim=(-.50,1.82),yticks=[1,0],yticklabels=["A, 0.40 s","B, 0.70 s"],
          xticks=[1.5,1.75,2,2.25,2.5],xlabel="Object position (m)")
    a.set_title("A   Two recorded reservations",loc="left",fontsize=11,weight="bold")
    xs=[int(row["nominal_gap_ms"]) for row in groups]
    b.plot(xs,[float(row["median_span_deg"]) for row in groups],"o-",color=TEAL,label="Median interval width")
    b.plot(xs,[float(row["maximum_linear_error_deg"]) for row in groups],"s--",mfc="white",color=BLUE,
           label="Maximum linear error")
    b.grid(axis="y",color=GRID,linewidth=.55)
    b.set(xticks=xs,yticks=[0,3,6,9,12],ylim=(-.4,13.2),xlabel="Imposed outage (ms)",ylabel="Shaft angle (°)")
    b.legend(frameon=False,loc="upper left",fontsize=8.6)
    b.set_title("B   Withheld shaft readings",loc="left",fontsize=11,weight="bold")
    save(fig,folder,"reference_coverage")


def joint_evidence(folder, examples):
    base=examples/"joint_repeat_expected"/"deadline"
    def read(path):
        with path.open(newline="") as stream:
            return list(csv.DictReader(stream))
    requests=read(base/"reference_coverage/candidates.csv")
    dec=read(base/"decisions.csv")
    positions=read(base/"joint_geometry/positions.csv")
    budgets=read(examples/"joint_results/by_budget.csv")
    fig,(a,b)=plt.subplots(1,2,figsize=(8.7,3.16))
    fig.subplots_adjust(left=.09,right=.985,bottom=.24,top=.82,wspace=.36)
    for ax in (a,b):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",color=GRID,linewidth=.55)
        ax.set_axisbelow(True)
    times=[float(row["contact_s"]) for row in dec]
    pts={float(r["time_s"]):float(r["position_m"]) for r in positions}
    a.plot(times,[pts[t] for t in times],color=TEAL,lw=1.5,ls="--",label="One feasible trajectory")
    for j,r in enumerate(requests):
        lo=float(r["contact_position_low_m"]);hi=float(r["contact_position_high_m"])
        t=times[int(r["reservation_number"])-1]
        a.plot([t,t],[lo,hi],color=BLUE,lw=2.3,marker="_",ms=10,
               label="Required belt position" if j==0 else None)
        a.text(t,hi+.065,r["object_id"],ha="center",fontsize=9)
    a.set(xlim=(.35,.75),ylim=(.8,2.36),xticks=times,yticks=[1,1.5,2],
          xlabel="Reservation contact (s)",ylabel="Cumulative travel (m)")
    a.legend(frameon=False,loc="center",bbox_to_anchor=(.50,.43),fontsize=8.3)
    a.set_title("A   Repeated B, then A",loc="left",fontsize=11,weight="bold")
    x=list(range(len(budgets)))
    vals=[int(row["proved"]) for row in budgets]
    b.bar(x,vals,width=.58,color=[BLUE,BLUE,TEAL,TEAL])
    for j,k in enumerate(vals):
        b.text(j,k+4,str(k),ha="center",fontsize=9)
    b.set(xticks=x,xticklabels=[r["budget"] for r in budgets],ylim=(0,165),yticks=[0,48,96,144],
          xlabel="Matching-search node budget",ylabel="Cases proved / 144")
    b.set_title("B   Maximum established",loc="left",fontsize=11,weight="bold")
    save(fig,folder,"joint_evidence")



def speed_evidence(folder, examples):
    def read(path):
        with path.open(newline="") as stream:
            return list(csv.DictReader(stream))
    fig,(left,right)=plt.subplots(1,2,figsize=(8.7,3.25))
    fig.subplots_adjust(left=.09,right=.98,bottom=.22,top=.84,wspace=.36)
    for ax in (left,right):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",color=GRID,linewidth=.55)
        ax.set_axisbelow(True)
    for scene,colour,ls,label in (("speed_pair",BLUE,"--","2.5 m/s, one target"),
                                   ("speed_pair_boundary",TEAL,"-","3.0 m/s, two targets")):
        pos=read(examples/(scene+"_expected")/"deadline/joint_geometry/positions.csv")
        values={float(r["time_s"]):float(r["position_m"]) for r in pos}
        values.update({float(r["t_s"]):float(r["distance_m"]) for r in read(examples/scene/"encoder.csv")})
        knots=sorted((t,x) for t,x in values.items() if t>=0)
        left.plot([t for t,x in knots],[x for t,x in knots],color=colour,ls=ls,lw=1.6,label=label)
    candidates=read(examples/"speed_pair_expected/deadline/reference_coverage/candidates.csv")
    for t,row in zip((.4,.55,.70),candidates):
        lo=float(row["contact_position_low_m"]);hi=float(row["contact_position_high_m"])
        left.plot([t,t],[lo,hi],color=GOLD,marker="_",lw=2.2)
        left.annotate(row["object_id"],(t,hi),xytext=(2,4),textcoords="offset points",fontsize=8)
    left.set(xlabel="Time (s)",ylabel="Belt displacement (m)",xlim=(-.035,1.035),ylim=(.90,2.60),
             xticks=(0,.4,.7,1),yticks=(1,1.5,2,2.5))
    left.legend(frameon=False,loc="upper left",fontsize=8)
    left.set_title("A   Two feasible histories",loc="left",fontsize=11,weight="bold")
    shaft=read(examples/"speed_results/shaft_summary.csv")
    for dx,factor,color,label in ((-.18,"1.0",BLUE,"Training peak"),(.18,"1.25",TEAL,"1.25 × peak")):
        rows=[r for r in shaft if r["multiplier"]==factor]
        for j,r in enumerate(rows):
            h=float(r["median_midpoint_reduction_pct"])
            right.bar(j+dx,h,width=.33,color=color,label=label if j==0 else None)
            right.text(j+dx,h+2.1,f"{h:.0f}",ha="center",fontsize=8.4)
    right.set(xticks=(0,1,2),xticklabels=("1","800","1600"),xlabel="Held-out shaft record",
              ylabel="Median width reduction (%)",ylim=(0,91),yticks=(0,20,40,60,80))
    right.legend(frameon=False,loc="upper left",fontsize=8)
    right.set_title("B   Missing midpoint angle",loc="left",fontsize=11,weight="bold")
    save(fig,folder,"speed_evidence")



def bin_mass_evidence(folder, examples):
    from fractions import Fraction
    from itertools import combinations

    data = examples / "outlet_weighed_expected" / "outlets"
    report = json.loads((data / "mass_balance/summary.json").read_text())
    with (data / "objects.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    fixed = sum(float(r["mass_kg"]) for r in rows if r["outlet_status"] == "reject")
    unresolved = sorted((r["object_id"], float(r["mass_kg"])) for r in rows
                        if r["outlet_status"] not in ("product", "reject"))
    splits = []
    for count in range(len(unresolved)+1):
        for added in combinations(unresolved,count):
            splits.append((fixed+sum(m for _,m in added), " + ".join(k for k,_ in added) or "Neither"))
    splits.sort()
    fig,(a,b) = plt.subplots(1,2,figsize=(8.8,2.9))
    fig.subplots_adjust(left=.12,right=.97,top=.84,bottom=.28,wspace=1.0)
    for ax in (a,b):
        ax.spines[["top","right","left"]].set_visible(False)
        ax.tick_params(axis="y",length=0,pad=5,labelsize=9)
        ax.grid(axis="x",color=GRID,lw=.6);ax.set_axisbelow(True)
    net = [float(Fraction(x)) for x in report["net_intervals_kg"]["reject_kg"]]
    a.axvspan(*net,color="#c7e4df")
    for idx,(w,_) in enumerate(splits):
        a.plot(w,idx,"o",ms=7,color=TEAL if net[0]<=w<=net[1] else BLUE)
    a.set(yticks=range(len(splits)),yticklabels=[x[1] for x in splits],
          xticks=[7,8,9,10,11],xlim=(6.6,11.4),ylim=(3.55,-.55),
          xlabel="Reject bin (kg)")
    a.set_title("A  Pieces added to reject bin",loc="left",weight="bold",fontsize=10.5)
    labels=("Gangue removed","Coal lost","Gangue in reject","Gangue in product")
    metrics=("target_reject_mass_fraction","non_target_reject_mass_fraction","reject_target_mass_share","product_target_mass_share")
    for j,key in enumerate(metrics):
        old=report["event_only_bounds"][key]
        lo,hi=(float(Fraction(old[i]))*100 for i in ("lower","upper"))
        pt=float(Fraction(report["bounds"][key]["lower"]))*100
        b.plot([lo,hi],[j,j],color=BLUE,lw=2,marker="|",ms=8)
        b.plot(pt,j,marker="D",color=TEAL,ms=6)
    b.set(yticks=range(4),yticklabels=labels,xticks=[30,40,50,60,70],
          xlim=(26,74),ylim=(3.55,-.55),xlabel="Mass fraction (%)")
    b.set_title("B  Bounds from outlet records",loc="left",weight="bold",fontsize=10.5)
    fig.legend(handles=[Line2D([0],[0],color=BLUE,marker="|",label="Identified events"),
                        Line2D([0],[0],color=TEAL,marker="D",lw=0,label="With net bin weights")],
               loc="lower center",ncol=2,frameon=False,fontsize=8.6,bbox_to_anchor=(.52,-.02))
    save(fig,folder,"bin_mass_evidence")


def interval_mass_evidence(folder, examples):
    from fractions import Fraction

    with (examples/"interval_results/tolerance_scan.csv").open(newline="") as source:
        scan = list(csv.DictReader(source))
    scale = json.loads((examples/"interval_results/scale_check.json").read_text())
    fig, (a, b) = plt.subplots(1, 2, figsize=(8.7, 2.70), gridspec_kw={"width_ratios":[1.1, 1]})
    fig.subplots_adjust(left=.085, right=.975, top=.80, bottom=.26, wspace=.52)
    for ax in (a,b):
        ax.spines[["top","right"]].set_visible(False)
        ax.set_axisbelow(True)
        ax.grid(axis="y", color=GRID, lw=.65)
        ax.tick_params(labelsize=9)
    for count, key, colour, marker in ((1,"lower",BLUE,"o"), (2,"upper",TEAL,"s")):
        rows = [r for r in scan if int(r["components"]) >= count]
        x = [int(r["radius_g"]) for r in rows]
        y = [100*float(Fraction(r[key])) for r in rows]
        a.plot(x,y,color=colour,lw=1,marker=marker,ms=3.7)
        a.text(30.5,y[-1],f"{y[-1]:.2f}%",va="center",fontsize=8.5,color=colour)
    a.axvline(20,color=INK,linestyle=":",linewidth=.8,zorder=0)
    a.set(xlim=(-1,39),ylim=(56,74),xticks=(0,10,20,30),yticks=(60,65,70),
          xlabel="Assumed half-width per piece (g)",ylabel="Gangue in product (%)")
    a.set_title("A  Seven-piece synthetic batch",loc="left",fontsize=11,weight="bold")
    n=scale["held_out"]
    for j,(label,key) in enumerate((("Earlier min–max","historical_range"),("Earlier mean ± 3 SD","three_sample_sd"))):
        covered=scale["bands"][key]["inside"]
        b.barh(j,covered,height=.42,color=BLUE)
        b.barh(j,n-covered,left=covered,height=.42,color=GOLD)
        b.text(covered-2,j,f"{covered}/{n}",ha="right",va="center",color="white",fontsize=9,weight="bold")
        b.text(1,j-.31,label,va="center",fontsize=9)
    b.set(xlim=(0,120),ylim=(1.52,-.68),xticks=(0,30,60,90,120),yticks=[],xlabel="Later readings inside (blue) / outside (brown)")
    b.set_title("B  NIST check standard",loc="left",fontsize=11,weight="bold")
    save(fig,folder,"interval_mass_evidence")


def shared_scale_evidence(folder, examples):
    from fractions import Fraction

    fig,(a,b)=plt.subplots(1,2,figsize=(8.9,2.7))
    fig.subplots_adjust(left=.16,right=.97,bottom=.25,top=.82,wspace=.37)
    for ax in (a,b):
        ax.spines[["top","right"]].set_visible(False)
        ax.set_axisbelow(True)
        ax.tick_params(labelsize=9)
    names=("scale_split","scale_checked","scale_shared","scale_shift")
    labels=("Reject only","With check","Both bins","Shifted bins")
    for j,name in enumerate(names):
        path=examples/(name+"_expected")/"outlets/mass_balance/summary.json"
        for lo,hi in json.loads(path.read_text())["feasible_correction_ranges_kg"]:
            assert lo==hi
            a.plot(float(Fraction(lo))*1000,j,marker="o",color=TEAL,ms=7)
    a.set(xticks=(-20,-10,0,10),yticks=range(len(names)),yticklabels=labels,
          ylim=(3.6,-.6),xlim=(-23,13),xlabel="Admissible shared correction (g)")
    a.grid(axis="x",color=GRID,lw=.65)
    a.set_title("A  Zero per-reading residual",loc="left",weight="bold",fontsize=11)
    with (examples/"scale_results/repeatability_scan.csv").open(newline="") as f:
        scan=list(csv.DictReader(f))
    for name,col,ls,lab in (("scale_shared",BLUE,"-","8.00 / 10.02 kg"),("scale_conflict",GOLD,"--","8.01 / 10.01 kg")):
        rows=[r for r in scan if r["case"]==name]
        b.step([int(r["repeatability_g"]) for r in rows],[int(r["routes"]) for r in rows],
               where="post",color=col,ls=ls,lw=2.3,label=lab)
    b.set(xticks=(0,10,20,30),yticks=(0,1,2),xlim=(0,30),ylim=(-.18,2.27),
          xlabel="Individual residual limit (±g)",ylabel="Feasible routes")
    b.grid(axis="y",color=GRID,lw=.65)
    b.legend(frameon=False,loc="lower right",fontsize=8.5)
    b.set_title("B  Effect of repeatability",loc="left",weight="bold",fontsize=11)
    save(fig,folder,"shared_scale_evidence")


def inspection_tree(folder, examples):
    plan = json.loads((examples / "inspection_adaptive_plan" / "plan.json").read_text())
    fig, ax = plt.subplots(figsize=(7.2, 2.42))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    def draw(node, x, y, spread):
        if node["kind"] == "inspect":
            label = "Check " + node["object_id"]
            color, fill = INK, "#eef2f4"
            for direction, outlet in ((-1,"product"), (1,"reject")):
                next_x, next_y = x + direction * spread, y - .38
                ax.plot((x,next_x), (y-.036,next_y+.048), color="#8999a3", lw=1.2, zorder=0)
                mid_x, mid_y = (x+next_x)/2, (y+next_y)/2
                ax.text(mid_x, mid_y+.008, outlet, ha="center", va="center", fontsize=9,
                        bbox=dict(fc="white", ec="none", pad=.8))
                draw(node["branches"][outlet], next_x, next_y, spread/2)
        else:
            below = node["possible_outcomes"] == ["at_or_below_limit"]
            label = ("At or below 60%" if below else "Above 60%") + "\n"
            count = node["feasible_assignments"]
            label += f"{count} feasible route" + ("" if count == 1 else "s")
            color, fill = (TEAL,"#eaf4ee") if below else (GOLD,"#f8eee4")
        ax.text(x,y,label, ha="center",va="center",fontsize=9.8, color=color,
                weight="bold" if node["kind"]=="inspect" else "normal",
                bbox=dict(boxstyle="round,pad=.39", fc=fill, ec=color, lw=1))
    draw(plan["tree"], .5, .92, .25)
    save(fig, folder, "inspection_tree")


def inspection_time_cost(folder, examples):
    from fractions import Fraction
    with (examples / "inspection_time_results/opening_sweep.csv").open(newline="") as stream:
        sweep = list(csv.DictReader(stream))
    fig, (left, right) = plt.subplots(1, 2, figsize=(8.0, 2.64), gridspec_kw={"width_ratios":[1.05, 1]})
    fig.subplots_adjust(wspace=.40, bottom=.22, top=.78)
    xpos = [float(Fraction(r["archive_open_s"])) for r in sweep]
    for field, label, col, ls in (("best_two_s","At most two checks",BLUE,"-"),
                                  ("fastest_s","Any number of checks",TEAL,"--")):
        left.plot(xpos, [float(Fraction(r[field])) for r in sweep], color=col, lw=2.2, ls=ls, label=label)
    left.axvline(2,color="#71808c",lw=.85,ls=":")
    left.plot(2,9,"o",ms=4,color=INK)
    left.set(xlabel="Archive opening time (s)",ylabel="Worst active time (s)",xlim=(0,20.2),ylim=(5.5,28.5),
             xticks=[0,2,5,10,15,20],yticks=[7,9,15,21,27])
    left.legend(loc="upper left",frameon=False,fontsize=7.8)
    left.set_title("A   Cost of retrieving the archive",loc="left",weight="bold",fontsize=10.3,pad=10)
    for y, key in ((1,"pause"),(0,"overrun")):
        with (examples / ("inspection_audit_"+key) / "timing_steps.csv").open(newline="") as f:
            steps=list(csv.DictReader(f))
        last=0
        for row in steps:
            start,ready,end=[float(Fraction(row[k])) for k in ("start_s","ready_s","end_s")]
            for a,b,color in ((last,start,"#d7dbdc"),(start,ready,GOLD),(ready,end,TEAL)):
                if b>a:
                    right.barh(y,b-a,left=a,height=.32,color=color,edgecolor="white",linewidth=.8)
            last=end
        right.text(last+.12,y,str(int(last))+" s",va="center",fontsize=8.5)
    right.axvline(9,color=INK,ls=":",lw=1)
    right.set(xlabel="Time since review started (s)",xlim=(0,12.8),ylim=(-.52,1.55),
              xticks=[0,3,6,9,12],yticks=[0,1],yticklabels=["Slow steps","Pause"])
    right.set_title("B   Two recorded examples",loc="left",weight="bold",fontsize=10.3,pad=10)
    right.legend([Rectangle((0,0),1,1,color=c) for c in (GOLD,TEAL,"#d7dbdc")],
                 ["Open","Read","Wait"],loc="upper center",bbox_to_anchor=(.50,1.08),ncol=3,
                 frameon=False,fontsize=7,handlelength=1.1,columnspacing=.8)
    for ax in (left,right):
        ax.spines[["top","right"]].set_visible(False)
        ax.tick_params(labelsize=8.5)
    save(fig,folder,"inspection_time_cost")



def session_scenarios(folder, examples):
    with (examples/"session_scenario_results"/"illustrative_trees.csv").open(newline="") as file:
        points = list(csv.DictReader(file))
    fig, (left,right) = plt.subplots(1,2,figsize=(7.15,2.72),gridspec_kw={"width_ratios":[1,1.10]})
    fig.subplots_adjust(left=.20,right=.98,top=.84,bottom=.25,wspace=.70)
    first=json.loads((examples/"scenario_common"/"plan.json").read_text())["scenario_comparison"]
    terms=[("Known in advance","advance_information_lower_bound_s",BLUE),
           ("Common checklist","common_policy_worst_s",TEAL),
           ("Component maxima","componentwise_upper_bound_s",GOLD)]
    for index,(label,key,color) in enumerate(terms):
        y=2-index; value=int(first[key])
        left.hlines(y,0,value,color=color,lw=2.2)
        left.plot(value,y,"o",ms=6.3,color=color)
        left.text(value+.75,y,str(value),va="center",fontsize=9,color=INK)
    left.set(xlim=(0,17.8),ylim=(-.55,2.55),yticks=[2,1,0],yticklabels=[t[0] for t in terms],
             xticks=[0,5,10,15],xlabel="Worst active time (s)")
    left.tick_params(axis="y",length=0)
    left.set_title("A   Retrieval and reading",loc="left",fontsize=10,weight="bold",pad=9)
    costs={(int(r["condition_1_s"]),int(r["condition_2_s"])) for r in points if r["example"]=="branch_scenarios"}
    right.scatter(*zip(*sorted(costs)),s=20,c="#8d9eab",edgecolors="white",linewidths=.35,zorder=2)
    for x,y,name,color,dx,dy in [(7,13,"B",BLUE,.30,.15),(10,10,"C",TEAL,-.65,.35),(11,8,"D",GOLD,.28,-.16)]:
        right.scatter(x,y,s=47,c=color,edgecolor="white",linewidth=.6,zorder=4)
        right.text(x+dx,y+dy,name,color=color,fontsize=10,weight="bold",zorder=5)
    right.plot([6,10,10],[10,10,6.8],ls=":",lw=1,color=TEAL)
    right.set(xlim=(6,17.1),ylim=(6.8,20.5),xticks=[7,10,13,16],yticks=[8,10,13,16,19],
              xlabel="Station 1 worst time (s)",ylabel="Station 2 worst time (s)")
    right.set_title("B   Two review stations",loc="left",fontsize=10,weight="bold",pad=9)
    for ax in (left,right):
        ax.spines[["top","right"]].set_visible(False)
        ax.tick_params(labelsize=8.2)
        ax.xaxis.label.set_size(9);ax.yaxis.label.set_size(9)
    save(fig,folder,"session_scenarios")


def observed_times(folder, examples):
    """Separate the two measured components of a first reject observation."""
    from fractions import Fraction

    plan = json.loads((examples / "observed_time_plan/plan.json").read_text())
    first = plan["observed_policy"]["nodes"][0]
    bounds = first["time_bounds"]
    slow_read = bounds["slow_reading"]
    slow_open = bounds["slow_retrieval"]
    u1, v1 = map(int, (slow_read["opening_s"], slow_open["reject_read_s"]))
    u2, v2 = map(int, (slow_open["opening_s"], slow_read["reject_read_s"]))
    ids = {tuple(t["compatible_scenarios"]):plan["observed_policy"]["nodes"][t["next_node"]-1]["object_id"]
           for t in first["transitions"] if t["outlet"] == "reject"}

    fig, (left, right) = plt.subplots(1, 2, figsize=(7.5, 2.68),
                                     gridspec_kw={"width_ratios":[1, 1.04]})
    fig.subplots_adjust(left=.075, right=.978, top=.84, bottom=.27, wspace=.66)
    for x,y,width,height,fill in [(0,0,u1,v1,"#cbdae8"), (0,v1,u1,v2-v1,"#f9e5c9"),
                                  (u1,0,u2-u1,v1,"#d1e9e3"), (u1,v1,u2-u1,v2-v1,"#f2f2ef")]:
        left.add_patch(Rectangle((x,y),width,height,facecolor=fill,edgecolor="none"))
    left.plot([u1,u1],[0,v2],color="white",lw=1.6)
    left.plot([0,u2],[v1,v1],color="white",lw=1.6)
    labels=[(u1/2, v1/2, "Both", ids[("slow_reading","slow_retrieval")]),
            (u1/2, (v1+v2)/2, "Reading", ids[("slow_reading",)]),
            ((u1+u2)/2, v1/2, "Retrieval", ids[("slow_retrieval",)])]
    for x,y,txt,oid in labels:
        left.text(x,y,txt+"\nNext "+oid,ha="center",va="center",fontsize=8.4,linespacing=1.28)
    left.text((u1+u2)/2,(v1+v2)/2,"Outside both\nconditions",ha="center",va="center",fontsize=8.2)
    left.set(xlim=(0,u2),ylim=(0,v2),xticks=range(u2+1),yticks=range(v2+1),
             xlabel="Opening time (s)", ylabel="Reading time (s)")
    left.set_title("A   Conditions consistent with C",loc="left",weight="bold",fontsize=10,pad=9)
    labels=[]
    for y,stem in zip((2,1,0),("read_slow","open_slow","boundary")):
        path=examples/("observed_"+stem+"_audit")
        audit=json.loads((path/"timing_audit.json").read_text())
        with (path/"timing_steps.csv").open(newline="") as stream:
            step=next(csv.DictReader(stream))
        ready,start,end=[Fraction(step[k]) for k in ("ready_s","start_s","end_s")]
        spent=float(Fraction(audit["matched_work_s"]))
        left_to_do=float(Fraction(audit["remaining_worst_s"]))
        labels.append(f'{ready-start} + {end-ready} s  →  {audit["next_object_id"]}')
        right.barh(y,spent,height=.40,color=BLUE)
        right.barh(y,left_to_do,left=spent,height=.40,color=TEAL)
        for loc,value in ((spent/2,spent),(spent+left_to_do/2,left_to_do)):
            right.text(loc,y,f"{value:g}",ha="center",va="center",color="white",fontsize=8.1)
        right.text(spent+left_to_do+.20,y,audit["projected_finish_active_s"],va="center",fontsize=8.5)
    right.set(yticks=(2,1,0),yticklabels=labels,xlim=(0,12.2),ylim=(-.50,2.53),
              xticks=[0,3,6,9,12],xlabel="Total active time (s)")
    right.set_title("B   Next check and time bound",loc="left",weight="bold",fontsize=10,pad=9)
    right.legend([Rectangle((0,0),1,1,color=c) for c in (BLUE,TEAL)],["Measured","Remaining bound"],
                 frameon=False,loc="upper center",bbox_to_anchor=(.47,-.38),ncol=2,fontsize=7.7,
                 handlelength=1.0,columnspacing=.95)
    for ax in (left,right):
        ax.spines[["right","top"]].set_visible(False)
        ax.tick_params(labelsize=8.2)
        ax.xaxis.label.set_size(9);ax.yaxis.label.set_size(9)
    right.tick_params(axis="y",length=0)
    save(fig,folder,"observed_times")


def recording_layouts(folder, examples):
    """Compare which clip-ready signals matter for the worked batch."""
    from fractions import Fraction

    sampled=json.loads((examples/"observed_time_plan/plan.json").read_text())
    caps=sampled["observed_policy"]["nodes"][0]["time_bounds"]
    u1,v2=[int(caps["slow_reading"][k]) for k in ("opening_s","reject_read_s")]
    u2,v1=[int(caps["slow_retrieval"][k]) for k in ("opening_s","reject_read_s")]
    fig,(left,right)=plt.subplots(1,2,figsize=(7.25,2.9),gridspec_kw={"width_ratios":[1,1.02]})
    fig.subplots_adjust(left=.085,right=.96,top=.82,bottom=.20,wspace=.83)
    left.add_patch(Rectangle((0,0),u2,v1,facecolor="#d5e8e3",edgecolor="none"))
    left.add_patch(Rectangle((0,0),u1,v2,facecolor="#f4dfbc",edgecolor="none"))
    left.add_patch(Rectangle((0,0),u1,v1,facecolor="#cedde9",edgecolor="none"))
    left.plot([u1,u1,0],[0,v2,v2],color=GOLD,linewidth=.9)
    left.plot([0,u2,u2],[v1,v1,0],color=TEAL,linewidth=.9)
    left.plot([0,u2],[4,4-u2],linestyle="--",color="#545c64",linewidth=1.1)
    for name,color,dx,dy in [("read_slow",GOLD,-.40,.77),("open_slow",TEAL,.43,.25)]:
        path=examples/("observed_"+name+"_audit")
        result=json.loads((path/"timing_audit.json").read_text())
        with (path/"timing_steps.csv").open(newline="") as f:step=next(csv.DictReader(f))
        x=float(Fraction(step["opening_s"]));y=float(Fraction(step["reading_s"]))
        left.plot(x,y,"o",color=color,markeredgecolor="white",markeredgewidth=.7,markersize=6.5)
        left.text(x+dx,y+dy,"Next "+result["next_object_id"],color=INK,fontsize=8.3,ha="center")
    left.text(.50,.62,"Both",ha="center",fontsize=8.2)
    left.text(2.08,3.5,"Outside both",ha="center",fontsize=8.1,color="#63727c")
    left.text(2.37,.65,"Total 4 s",fontsize=8.0,color="#3c4851",ha="center")
    left.set(xlim=(0,u2+.15),ylim=(0,v2+.25),xlabel="Clip opening (s)",ylabel="Outlet identification (s)",
             xticks=range(u2+1),yticks=range(v2+1))
    left.set_title("A   A four-second check of C",loc="left",fontsize=10.1,weight="bold",pad=9)
    comp=json.loads((examples/"logging_layout_main/logging_design.json").read_text())
    lefts=[(set(), "Neither"),({"archive"}, "Archive"),({"local"}, "Local"),({"local","archive"}, "Both")]
    for j,(mask,label) in enumerate(lefts):
        row=next(q for q in comp["layouts"] if set(q["ready_sources"])==mask)
        t=int(row["minimum_worst_s"]);y=3-j;color=TEAL if row["time_result"]=="meets" else BLUE
        right.hlines(y,0,t,color=color,lw=4)
        right.plot(t,y,"o",ms=6,color=color)
        right.text(t+.38,y,f'{t} s',va="center",fontsize=8.5)
    right.axvline(int(comp["time_limit_s"]),color=TEAL,ls=":",lw=.9,zorder=0)
    right.set(xlim=(0,15.5),ylim=(-.65,3.65),xticks=[0,5,10,15],xlabel="Worst active review time (s)",
              yticks=[3,2,1,0],yticklabels=[label for _,label in lefts])
    right.set_title("B   Sources with a ready timestamp",loc="left",fontsize=10.1,weight="bold",pad=9)
    for ax in (left,right):
        ax.spines[["right","top"]].set_visible(False)
        ax.tick_params(labelsize=8.6)
        ax.xaxis.label.set_size(9);ax.yaxis.label.set_size(9)
    right.tick_params(axis="y",length=0)
    save(fig,folder,"recording_layouts")


def capture_cost_plot(folder, examples):
    """Price a marker against the review time that its information can save."""
    from fractions import Fraction

    with (examples/"capture_results/cost_sweep.csv").open(newline="") as f:
        rows=[r for r in csv.DictReader(f) if r["setup_s"]=="0" and r["prearmed"]=="False"]
    x=[float(Fraction(r["record_s"])) for r in rows]
    y=[float(Fraction(r["adaptive_s"])) for r in rows]
    paid=[float(Fraction(r["always_s"])) for r in rows]
    neutral=int(rows[0]["never_s"])
    fig,(a,b)=plt.subplots(1,2,figsize=(7.45,2.83),gridspec_kw={"width_ratios":[1.03,1]})
    fig.subplots_adjust(left=.08,right=.985,top=.85,bottom=.25,wspace=.50)
    a.axhline(neutral,color=BLUE,lw=1.5,ls="--",label="Start/end only",zorder=2)
    a.plot(x,paid,"^",ms=4.3,color=GOLD,label="Always mark",zorder=3)
    a.plot(x,y,color=TEAL,lw=2,label="Choose per check",zorder=4)
    a.plot(1,12,"o",color=TEAL,ms=5);a.plot(2,13,"o",color=TEAL,ms=5)
    a.annotate("12 s",(1,12),xytext=(.53,11.15),fontsize=8,color=TEAL)
    a.annotate("Tie",(2,13),xytext=(2.08,13.57),fontsize=8,color=TEAL)
    a.set(xlim=(-.07,3.08),ylim=(10.25,18.8),xticks=[0,1,2,3],yticks=[11,13,15,17],
          xlabel="Time to record one event (s)",ylabel="Worst active time (s)")
    a.set_title("A   When is a marker worth the time?",loc="left",fontweight="bold",fontsize=9.5,pad=8)
    a.legend(loc="upper left",frameon=False,fontsize=7.4,handlelength=1.45,handletextpad=.4,labelspacing=.28)
    with (examples/"capture_pause_audit/timing_steps.csv").open(newline="") as f:
        trace=list(csv.DictReader(f))
    for i,step in enumerate(trace):
        yy=2-i;start,work_start,end,finish=[float(Fraction(step[k])) for k in ("start_s","work_start_s","end_s","work_end_s")]
        if step["ready_s"]:
            ready=float(Fraction(step["ready_s"]))
            b.barh(yy,ready-start,left=start,height=.42,color=BLUE)
            b.barh(yy,end-ready,left=ready,height=.42,color=TEAL)
        else:
            b.barh(yy,end-start,left=start,height=.42,color=TEAL)
        if finish>end:b.barh(yy,finish-end,left=end,height=.42,color=GOLD)
        gap=float(Fraction(step["gap_s"]))
        if gap:
            b.axvspan(work_start-gap,work_start,color="#e4e7e9",zorder=0)
            b.text(work_start-gap/2,2.53,"Wait",ha="center",fontsize=7.4,color=INK)
    b.set(xlim=(-.15,14.45),ylim=(-.61,2.91),xticks=[0,2,4,6,8,10,12,14],yticks=[2,1,0],
          yticklabels=[r["object_id"] for r in trace],xlabel="Time since session start (s)")
    b.set_title("B   One recorded path to a decision",loc="left",fontweight="bold",fontsize=9.5,pad=8)
    b.legend([Rectangle((0,0),1,1,color=c) for c in (BLUE,TEAL,GOLD)],["Open","Inspect","Record"],
             frameon=False,loc="upper center",bbox_to_anchor=(.51,-.35),ncol=3,fontsize=7.4,columnspacing=.65,handlelength=1.05)
    for ax in (a,b):
        ax.spines[["right","top"]].set_visible(False);ax.tick_params(labelsize=8)
        ax.xaxis.label.set_size(9);ax.yaxis.label.set_size(9)
    b.tick_params(axis="y",length=0)
    save(fig,folder,"capture_cost")


def deadline_coverage_plot(folder, examples):
    from fractions import Fraction
    from matplotlib.ticker import FuncFormatter

    def read(name):
        with (examples/name).open(newline="") as stream:
            return list(csv.DictReader(stream))

    records = [r for r in read("deadline_results/curves.csv")
               if r["profile"] == "inspection_times" and r["wait_s"] == "0" and Fraction(r["deadline_s"]) <= 10]
    x = [float(Fraction(r["deadline_s"])) for r in records]
    fig, (left,right) = plt.subplots(1,2,figsize=(8.15,3.05),gridspec_kw={"width_ratios":[1,1.06]})
    fig.subplots_adjust(left=.075,right=.975,bottom=.205,top=.82,wspace=.76)
    left.step(x,[int(r["covered"]) for r in records],where="post",label="Choose for deadline",color=TEAL,lw=2.2)
    left.step(x,[int(r["full_tree_cut_short"]) for r in records],where="post",label="Stop full checklist early",
              color=BLUE,ls="--",lw=1.4)
    for r in read("deadline_results/main.csv"):
        t,n=int(r["deadline_s"]),int(r["certified"])
        left.plot(t,n,"o",color=TEAL,ms=4)
        left.annotate("First "+r["first_id"],(t,n),xytext=(2,6),textcoords="offset points",color=TEAL,fontsize=7.6)
    left.legend(loc="upper left",frameon=False,fontsize=7.7,handlelength=1.8,borderaxespad=.12,labelspacing=.25)
    left.set(xlim=(-.15,10.7),ylim=(-.2,9.35),xticks=[0,3,5,7,9],yticks=[0,2,4,6,8],
             xlabel="Session deadline (s)",ylabel="Routings classified (of 8)")
    left.set_title("A   Which piece comes first?",loc="left",fontweight="bold",fontsize=10.0,pad=10)
    leaves=read("deadline_seven/deadline_leaves.csv")
    labels=[]
    right.axvline(60,color=INK,ls=":",lw=1.05)
    for row,y in zip(leaves,range(len(leaves)-1,-1,-1)):
        facts=json.loads(row["checked_outlets"])
        other=next(i for i in facts if i!="C")
        labels.append("C "+facts["C"]+"\n"+other+" "+facts[other])
        lower,upper=[100*float(Fraction(row[k])) for k in ("fraction_min","fraction_max")]
        color=GOLD if row["action"]=="defer" else TEAL
        form="D" if row["action"]=="defer" else "o"
        right.plot([lower,upper],[y,y],color=color,lw=2,solid_capstyle="round")
        right.plot([lower,upper],[y,y],form,color=color,ms=4.1)
        if row["action"]=="defer":
            right.text((lower+upper)/2,y+.13,"Defer",color=GOLD,fontsize=7.7,ha="center",va="bottom")
    right.set_title("B   What remains possible at 7 s?",loc="left",fontweight="bold",fontsize=10.0,pad=10)
    right.set(xlim=(46.5,93),ylim=(-.44,3.48),xticks=[50,60,70,80,90],yticks=[3,2,1,0],yticklabels=labels,
              xlabel="Product gangue mass fraction")
    right.xaxis.set_major_formatter(FuncFormatter(lambda n,pos:f"{n:.0f}%"))
    right.tick_params(axis="y",length=0)
    for ax in (left,right):
        ax.spines[["right","top"]].set_visible(False)
        ax.tick_params(labelsize=8)
        ax.xaxis.label.set_size(9);ax.yaxis.label.set_size(9)
    save(fig,folder,"deadline_coverage")


def priority_tradeoffs_plot(folder, examples):
    from fractions import Fraction

    def read(case, table):
        with (examples/case/(table+'.csv')).open(newline='') as stream:
            return list(csv.DictReader(stream))

    cold = read('priority_over','priority_frontier')
    colors = {'A':BLUE,'D':TEAL}
    ranges = read('priority_over','priority_sensitivity')
    boundary = float(Fraction(ranges[0]['above_weight_max']))
    fig,(left,right)=plt.subplots(1,2,figsize=(8.25,3.12))
    fig.subplots_adjust(left=.075,right=.975,bottom=.2,top=.83,wspace=.46)
    left.axvline(boundary,ls=':',color=INK,lw=1.05,zorder=0)
    for record in sorted(cold,key=lambda r:r['first_object_id'],reverse=True):
        first=record['first_object_id']
        slope,intercept=int(record['above_limit']),int(record['at_or_below_limit'])+int(record['empty_product'])
        xs=[0,5]; ys=[slope*x+intercept for x in xs]
        left.plot(xs,ys,color=colors[first],linestyle='-' if first=='D' else '--',lw=2,label='Inspect '+first+' first')
    tie=int(cold[0]['above_limit'])*boundary+int(cold[0]['at_or_below_limit'])
    left.scatter([boundary],[tie],marker='o',s=26,facecolor='white',edgecolor=INK,zorder=4)
    left.annotate('Tie at 3',xy=(boundary,tie),xytext=(9,-18),textcoords='offset points',fontsize=8)
    left.set(xlim=(0,5.12),ylim=(-.3,15.8),xticks=range(6),yticks=[0,3,6,9,12,15],
             xlabel='Weight for an above-limit routing',ylabel='Weighted score')
    left.legend(frameon=False,loc='upper left',borderaxespad=.15,fontsize=8,labelspacing=.4,handlelength=2)
    left.set_title('A   Value of the first check at 6 s',loc='left',fontweight='bold',fontsize=10,pad=10)

    joint=json.loads((examples/'inspection_adaptive/priority_joint.json').read_text())['minimum_certified']
    x_min,y_min=joint['above_limit'],joint['at_or_below_limit']
    right.add_patch(Rectangle((x_min,y_min),4.55-x_min,4.55-y_min,facecolor='#edf4ef',edgecolor='none',zorder=0))
    right.plot([x_min,x_min,4.55],[4.55,y_min,y_min],ls=':',lw=1.25,color='#52725b')
    for r in cold:
        name=r['first_object_id']; x,y=int(r['above_limit']),int(r['at_or_below_limit'])
        right.scatter(x,y,color=colors[name],s=31,zorder=4)
        right.annotate(name+' first, 6 s',(x,y),xytext=(-6,7) if name=='A' else (-5,8),textcoords='offset points',ha='right',fontsize=7.9)
    for case,mark,offset in [('priority_extension','D',(6,6)),('priority_joint_ten','s',(-3,7))]:
        chosen=next(r for r in read(case,'priority_frontier') if r['earliest_witness']=='True')
        x,y=int(chosen['above_limit']),int(chosen['at_or_below_limit'])
        right.scatter(x,y,marker=mark,color=GOLD,s=34,zorder=3)
        right.annotate(chosen['first_object_id']+' first, '+chosen['latest_finish_s']+' s',(x,y),xytext=offset,
                       textcoords='offset points',ha='right' if offset[0]<0 else 'left',fontsize=7.9)
    right.set(xlim=(-.13,4.55),ylim=(-.28,4.55),xticks=range(5),yticks=range(5),xlabel='Above-limit routings classified',
              ylabel='At-or-below-limit routings classified')
    right.set_title('B   Meeting both review minima',loc='left',fontweight='bold',fontsize=10,pad=10)
    for axis in (left,right):
        axis.spines[['right','top']].set_visible(False)
        axis.tick_params(labelsize=8)
        axis.xaxis.label.set_size(9);axis.yaxis.label.set_size(9)
    save(fig,folder,'priority_tradeoffs')


def blinded_audit_plot(folder, examples):
    def records(case, name):
        with (examples/case/(name+'.csv')).open(newline='') as stream:
            return list(csv.DictReader(stream))
    clean=records('review_complete','policy_summary')
    disrupted=next(r for r in records('review_disrupted','paired_comparisons') if r['reference_group']=='all')
    fig,(left,right)=plt.subplots(1,2,figsize=(8.2,3.18),gridspec_kw={'width_ratios':[1,.96]})
    fig.subplots_adjust(left=.095,right=.985,bottom=.19,top=.84,wspace=.77)
    for name,color,offset,label in [('coverage',TEAL,-.18,'D first'),('above4',BLUE,.18,'A first')]:
        values=[int(next(r for r in clean if r['policy']==name and r['reference_group']==g)['correct'])
                for g in ('above_limit','at_or_below_limit')]
        left.bar([i+offset for i in (0,1)],values,width=.32,color=color,label=label)
        for i,value in enumerate(values):
            left.text(i+offset,value+.08,str(value),ha='center',va='bottom',fontsize=9,color=INK)
    left.set(xlim=(-.52,1.52),ylim=(0,4.2),xticks=[0,1],xticklabels=['Above limit','At or below'],yticks=range(5),
             ylabel='Correct by 6 s (of 4 per outcome)')
    left.legend(frameon=False,loc='upper center',ncol=2,fontsize=8,handlelength=1,columnspacing=.9,borderaxespad=.12)
    left.set_title('A   Complete records, eight batches',loc='left',fontweight='bold',fontsize=9.6,pad=10)
    right.axvline(0,color='#80909a',ls=':',lw=1.1)
    anchor=int(disrupted['difference_on_pairs'])
    ranges=[(anchor,anchor,INK),(int(disrupted['log_only_lower_difference']),int(disrupted['log_only_upper_difference']),BLUE),
            (int(disrupted['lower_difference']),int(disrupted['upper_difference']),TEAL)]
    for y,(lo,hi,c) in zip((2,1,0),ranges):
        right.plot([lo,hi],[y,y],color=c,lw=3,solid_capstyle='butt')
        right.scatter([lo,hi],[y,y],color=c,marker='o',s=30,zorder=3)
    right.set(xlim=(-2.65,.47),ylim=(-.48,2.44),xticks=[-2,-1,0],yticks=[2,1,0],
              yticklabels=['Observed pairs\n(4 batches)','Logs alone\n(6 batches)','Logs + checklists\n(6 batches)'],
              xlabel='Correct batches, A first minus D first')
    right.set_title('B   Disrupted records, six gradable',loc='left',fontweight='bold',fontsize=9.6,pad=10)
    for ax in (left,right):
        ax.spines[['right','top']].set_visible(False)
        ax.tick_params(labelsize=8)
        ax.xaxis.label.set_size(9);ax.yaxis.label.set_size(9)
    right.tick_params(axis='y',length=0)
    save(fig,folder,'blinded_review')


def enrolled_review_plot(folder, examples):
    from fractions import Fraction

    def case(name):
        return json.loads((examples/('enrolled_'+name)/'audit.json').read_text())['all_batches']

    baseline=case('uncertain')
    p=baseline['pairs'][0]
    fig,(left,right)=plt.subplots(1,2,figsize=(8.2,3.13),gridspec_kw={'width_ratios':[.96,1.05]})
    fig.subplots_adjust(left=.122,right=.982,top=.83,bottom=.235,wspace=.58)
    lo,hi=p['separate_reference_min'],p['separate_reference_max']
    left.plot([lo,hi],[1,1],color='#8795a1',lw=2)
    left.scatter([lo,hi],[1,1],facecolor='white',edgecolor='#697b88',s=32,zorder=3)
    exact=range(p['difference_min'],p['difference_max']+1,p['difference_stride'] or 1)
    left.scatter(list(exact),[0]*p['attainable_count'],color=TEAL,s=48,zorder=3)
    left.axvline(0,color='#a8afb4',ls=':',lw=1,zorder=0)
    left.text(0,-.27,'No tie',ha='center',va='top',fontsize=8,color=INK)
    left.set(xlim=(-2.48,2.48),ylim=(-.66,1.52),xticks=[-2,-1,0,1,2],yticks=[0,1],
             yticklabels=['Shared\nreference','Separate\nbounds'],xlabel='Correct batches, A first minus D first')
    left.set_title('A   Which differences can occur?',loc='left',fontweight='bold',fontsize=9.6,pad=10)
    check=baseline['followups'][0]['sufficient_item_checks'][0]
    boundary=float(Fraction(check['threshold_kg']))
    below=case('lighter')['pairs'][0]['difference_min']
    equal=case('boundary')['pairs'][0]['difference_min']
    right.plot([boundary-.026,boundary],[below,below],color=TEAL,lw=2.2)
    right.plot([boundary,boundary+.026],[equal,equal],color=BLUE,lw=2.2)
    right.axvline(boundary,color='#8695a0',ls=':',lw=1,zorder=0)
    right.scatter([boundary],[below],s=45,facecolor='white',edgecolor=TEAL,lw=1.6,zorder=3)
    right.scatter([boundary],[equal],s=40,facecolor=BLUE,edgecolor=BLUE,zorder=3)
    right.text(boundary-.013,below+.18,'A first ahead',ha='center',fontsize=8,color=TEAL)
    right.text(boundary+.013,equal+.18,'D first ahead',ha='center',fontsize=8,color=BLUE)
    right.set(xlim=(boundary-.026,boundary+.026),ylim=(-1.43,1.55),
              xticks=[boundary-.02,boundary-.01,boundary,boundary+.01,boundary+.02],yticks=[-1,0,1],
              xticklabels=['5.98','5.99','6.00','6.01','6.02'],yticklabels=['−1','0','+1'],
              xlabel='Independent mass of coal piece K0 (kg)',ylabel='Difference in correct batches')
    right.set_title('B   Reweigh batch 06',loc='left',fontweight='bold',fontsize=9.6,pad=10)
    for ax in (left,right):
        ax.spines[['top','right']].set_visible(False)
        ax.tick_params(labelsize=8)
        ax.xaxis.label.set_size(8.8);ax.yaxis.label.set_size(8.8)
    left.tick_params(axis='y',length=0)
    save(fig,folder,'enrolled_review')


def cohort_scale_plot(folder, examples):
    from fractions import Fraction

    def result(case):
        return json.loads((examples/('cohort_scale_'+case)/'audit.json').read_text())['shared_scale']

    base = result('session')['pairs'][0]
    checked = result('positive_check')['pairs'][0]
    fig, (left, right) = plt.subplots(1, 2, figsize=(8.3, 3.05),
                                      gridspec_kw={'width_ratios': [1, 1.13]})
    fig.subplots_adjust(left=.19, right=.986, top=.83, bottom=.24, wspace=.46)
    for y, values, color in [(2, base['independent_batch_differences'], '#82919a'),
                             (1, base['attainable_differences'], TEAL),
                             (0, checked['attainable_differences'], BLUE)]:
        left.scatter(values, [y]*len(values), color=color, s=39, zorder=4)
    left.axvline(0, color='#c0c8cd', ls=':', zorder=0, lw=.9)
    left.set(xlim=(-2.5,2.5), ylim=(-.55,2.5), xticks=[-2,0,2], xticklabels=['−2','0','+2'],
             yticks=[0,1,2], yticklabels=['Checked offset','One shared offset','Separate offsets'],
             xlabel='Correct batches, A first minus D first')
    left.tick_params(axis='y', length=0)
    left.set_title('A   Feasible differences', loc='left', fontsize=10, weight='bold', pad=9)
    regions = result('residual')['pair_regions']
    for delta, color in [(-2,BLUE), (0,'#61737e'), (2,TEAL)]:
        spans = []
        for r in regions:
            step = r['difference_stride'] or 1
            if delta not in range(r['difference_min'],r['difference_max']+1,step):
                continue
            lo, hi = [1000*float(Fraction(r[k])) for k in ['low_kg','high_kg']]
            if spans and lo==spans[-1][1] and (spans[-1][3] or r['low_inclusive']):
                spans[-1][1], spans[-1][3] = hi, r['high_inclusive']
            else:
                spans.append([lo,hi,r['low_inclusive'],r['high_inclusive']])
        for lo,hi,lclosed,hclosed in spans:
            right.plot([lo,hi],[delta,delta],lw=2.2,color=color,zorder=3)
            right.scatter([lo,hi],[delta,delta],facecolors=[color if lclosed else 'white',color if hclosed else 'white'],
                          edgecolors=color,s=32,linewidths=1.45,zorder=4)
    band = [1000*float(Fraction(x)) for x in result('checked_residual')['admissible_kg']]
    right.axvspan(*band,color='#e4eeea',zorder=0)
    right.text(sum(band)/2, 1.5, 'Check\nrange', ha='center', va='center', color='#486658', fontsize=7.6)
    right.axvline(0,color='#bac4ca',ls=':',lw=.9,zorder=1)
    right.set(xlim=(-22,22),ylim=(-2.65,2.65),xticks=[-20,-5,0,5,20],yticks=[-2,0,2],
              yticklabels=['−2','0','+2'],xlabel='Common correction (g)',ylabel='Difference in correct batches')
    right.set_title('B   With ±5 g per reading',loc='left',fontsize=10,weight='bold',pad=9)
    for ax in (left,right):
        ax.spines[['top','right']].set_visible(False)
        ax.tick_params(labelsize=8)
        ax.xaxis.label.set_size(8.7)
        ax.yaxis.label.set_size(8.7)
    save(fig,folder,'cohort_scale')


def retare_plot(folder, examples):
    from fractions import Fraction

    def audit(name):
        return json.loads((examples / ('retare_' + name) / 'audit.json').read_text())['retare']

    fig, axes = plt.subplots(1, 2, figsize=(7.45, 2.48), gridspec_kw={'width_ratios': [1, 1.12]})
    left, right = axes
    for y, case in enumerate(('one_tare', 'reset', 'opposite_checks')):
        ds = audit(case)['pairs'][0]['attainable_differences']
        left.scatter(ds, [y] * len(ds), color=BLUE if y < 2 else TEAL, s=47, zorder=3)
    left.set(yticks=[0, 1, 2], yticklabels=['One tare', 'Reset', 'Checked reset'],
             xticks=[-2, 0, 2], xlim=(-2.55, 2.55), ylim=(2.5, -.5),
             xlabel='Correct batches, A first minus D first')
    left.set_title('A   Same two batch records', loc='left', fontsize=10, fontweight='bold')
    left.grid(axis='x', color=GRID, lw=.7)
    end = audit('spanning_boundary')['witnesses'][0]
    start = audit('spanning_below')['witnesses'][0]
    threshold = 1000 * Fraction(end['correction_kg']['T1'])
    interior = 1000 * Fraction(start['correction_kg']['T1'])
    t = float(threshold)
    right.hlines(start['difference'], 15, t, color=TEAL, linewidth=2.7)
    right.hlines(end['difference'], t, 18.5, color=BLUE, linewidth=2.7)
    right.axvline(t, color=GRID, ls=':', lw=1.2, zorder=0)
    right.scatter([t], [start['difference']], s=51, facecolor='white', edgecolor=TEAL, lw=1.6, zorder=3)
    right.scatter([t], [end['difference']], s=52, color=BLUE, zorder=4)
    right.scatter([float(interior)], [start['difference']], s=25, color=TEAL, zorder=4)
    right.set(xticks=[15, 16, t, 18], xticklabels=['15', '16', '16⅔', '18'],
              yticks=[0, 2], yticklabels=['Tie (0)', 'A leads (+2)'], ylim=(-.55, 2.55),
              xlim=(15, 18.5), xlabel='Correction before reset (g)')
    right.set_title('B   One batch spans the reset', loc='left', fontsize=10, fontweight='bold')
    for ax in axes:
        ax.tick_params(labelsize=8.6)
        ax.xaxis.label.set_size(8.7)
        ax.spines[['top', 'right']].set_visible(False)
    fig.tight_layout(w_pad=1.05)
    save(fig, folder, 'retare')


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    examples=Path(__file__).resolve().parent
    config=json.loads((examples/"conflict"/"config.json").read_text(encoding="utf-8"))
    architecture(args.output,config)
    conflict(args.output,examples)
    encoder_motion(args.output,examples)
    delivery_timeline(args.output,examples)
    outlet_bounds(args.output,examples)
    bin_mass_evidence(args.output,examples)
    interval_mass_evidence(args.output,examples)
    shared_scale_evidence(args.output,examples)
    inspection_tree(args.output,examples)
    inspection_time_cost(args.output,examples)
    session_scenarios(args.output,examples)
    observed_times(args.output,examples)
    recording_layouts(args.output,examples)
    capture_cost_plot(args.output,examples)
    deadline_coverage_plot(args.output,examples)
    priority_tradeoffs_plot(args.output,examples)
    blinded_audit_plot(args.output,examples)
    enrolled_review_plot(args.output,examples)
    cohort_scale_plot(args.output,examples)
    retare_plot(args.output,examples)
    power_cycles(args.output,examples)
    clock_evidence(args.output,examples)
    plane_evidence(args.output,examples)
    received_motion(args.output,examples)
    reference_coverage_evidence(args.output,examples)
    joint_evidence(args.output,examples)
    speed_evidence(args.output,examples)

"""Vary downstream motion after the last detector frame, keeping the same reservation."""
import argparse
from pathlib import Path
from ganguereplay import EncoderTrace, assess, replay
from ganguereplay.files import load_scene, write_csv


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    frames,truth,cfg=load_scene(Path(__file__).resolve().parent/"encoder_slowdown")
    decisions,_,_=replay(frames,cfg)
    rows=[]
    for speed in (1.5,2.35,2.375,2.5,2.625,2.65,3.5):
        readings=[]
        for i in range(13):
            t=i/10
            x=cfg.belt_m_s*min(.4,t) + speed*max(0,t-.4)
            readings.append((t,x))
        encoder=EncoderTrace(readings,cfg.encoder_max_gap_s)
        scored=assess(decisions,truth,cfg,encoder=encoder)
        d=decisions[0]
        rows.append(dict(downstream_m_s=speed,contact_s=d.contact_s,scheduled_x_m=d.x_m,
                         reference_x_m=encoder.at(d.contact_s)-encoder.at(truth[0].zero_s),
                         outcome=scored.contacts[0]["outcome"]))
    write_csv(args.output,list(rows[0]),rows,mode="x")
    print(args.output)


if __name__=="__main__":
    main()

"""Convert one fingertip's normalized, displayed-frame coordinates to signed orbital phase."""
import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np


def read_points(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    rows = doc if isinstance(doc, list) else doc["samples"]
    values = np.asarray([[float(r[k]) for k in ("t","x","y")] for r in rows])
    if len(values) < 6 or not np.isfinite(values).all():
        raise ValueError("Provide at least six finite, chronological points from one fingertip.")
    t, x, y = values.T
    if np.any(np.diff(t) <= 0) or np.any((values[:, 1:] < 0) | (values[:, 1:] > 1)):
        raise ValueError("Times must be strictly increasing; normalized display coordinates must lie in [0,1].")
    return t, np.column_stack((x, y))


def fit_ellipse(xy):
    """Algebraic fit in normalized coordinates; downweight unevenly repeated hand positions."""
    # One stationary fingertip should not dominate the geometric fit.
    lo, hi = np.percentile(xy, [2, 98], axis=0)
    scale = (hi-lo)/2
    if np.any(scale < 0.001):
        raise ValueError("Trajectory is almost straight or stationary; mark a visible circular gesture.")
    origin = (lo+hi)/2
    uv = (xy-origin)/scale
    _, idx = np.unique(np.rint(uv*18).astype(int), axis=0, return_index=True)
    xyfit = uv[np.sort(idx)]
    if len(xyfit) < 6:
        raise ValueError("Need at least six distinct positions around the orbit.")
    x, y = xyfit.T
    design = np.column_stack((x*x, 2*x*y, y*y, x, y, np.ones_like(x)))
    weights = np.ones(len(x))
    for _ in range(4):
        norm = np.sqrt(weights)[:, None]
        coeff = np.linalg.svd(norm*design, full_matrices=False)[2][-1]
        a,b,c,d,e,f = coeff
        mat = np.array([[a,b],[b,c]])
        if np.linalg.cond(mat) > 1e7:
            raise ValueError("Ill-conditioned orbit. Supply the visible center with --center x,y.")
        center = np.linalg.solve(mat, [-d/2,-e/2])
        size = center @ mat @ center - f
        if abs(size) < 1e-9:
            raise ValueError("No identifiable orbit. Review points or supply --center x,y.")
        shape = mat/size
        if np.min(np.linalg.eigvalsh(shape)) <= 0:
            raise ValueError("A closed ellipse could not be fitted. Mark the center with --center x,y.")
        radius = np.sqrt(np.einsum("ij,jk,ik->i",xyfit-center,shape,xyfit-center))
        residual = abs(radius-1)
        limit = max(0.05, 2.5*float(np.median(residual)))
        weights = np.minimum(1.,limit / np.maximum(residual,1e-9))
    return origin+center*scale, shape / np.outer(scale, scale)


def centered_shape(xy, center):
    # For a partial arc, the user-supplied true center fixes the translation.
    dxy=xy-center
    scale=np.max(abs(dxy),axis=0)
    if np.min(scale)<1e-4:
        raise ValueError("No measurable two-dimensional movement.")
    dx,dy=(dxy/scale).T
    design=np.column_stack((dx*dx,2*dx*dy,dy*dy))
    a,b,c=np.linalg.lstsq(design,np.ones(len(dx)),rcond=None)[0]
    mat=np.array([[a,b],[b,c]])
    if np.min(np.linalg.eigvalsh(mat))<=0 or np.linalg.cond(mat)>1e6:
        # A supplied center still defines signed circular phase when the tilt is ambiguous.
        mat=np.eye(2)
    return mat/np.outer(scale,scale)


def measure(t, xy, center=None):
    if center is None:
        center, shape = fit_ellipse(xy)
        auto=True
    else:
        shape=centered_shape(xy,center)
        auto=False
    dx,dy=(xy-center).T
    # Positive-determinant deshear: screen right is angle zero after leveling the plane.
    a,b,c=shape[0,0],shape[0,1],shape[1,1]
    u=dx*math.sqrt(a-b*b/c)
    v=(dy+b/c*dx)*math.sqrt(c)
    raw=np.arctan2(v,u)
    if auto:
        uniq=np.sort(np.unique(raw))
        empty_arc=np.max(np.diff(np.r_[uniq,uniq[0]+2*np.pi]))
        if empty_arc>np.deg2rad(148):
            raise ValueError("Only part of the circle is visible; use --center x,y for this arc.")
    if np.percentile(np.hypot(u,v), 8) < 0.25:
        raise ValueError("The fingertip repeatedly crosses the fitted center: split or re-track the gesture.")
    phases=np.unwrap(raw)
    steps=np.diff(phases)
    dt=np.diff(t)
    warnings=[]
    for i in np.flatnonzero(abs(steps)>2.85):
        neighbors=steps[max(0,i-1):min(len(steps),i+2)]
        if len(neighbors)<3 or np.any(neighbors*np.sign(steps[i])<0.05) or dt[i]>3*np.median(dt):
            raise ValueError("Ambiguous near-half-turn jump. Add intermediate or corrected fingertip positions.")
        if not warnings:
            warnings.append("A rapid arc approaches half a turn between two samples; verify against the source.")
    if len(dt)>=3 and max(dt)>4*np.median(dt):
        warnings.append("Uneven tracking coverage. Verify the direction across the largest time gap.")
    if np.percentile(abs(np.hypot(u,v)-1), 75)>.32:
        warnings.append("The gesture deviates from a single ellipse; check the phase against the visible hand.")
    rows=[{"t":float(k),"x":float(x),"y":float(y),"angle":round(float(ang),7)} for k,(x,y),ang in zip(t,xy,phases)]
    return {"samples":rows,"center":center.tolist(),"warnings":warnings}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--points",type=Path,required=True,help='JSON array, or {"samples":[...]}; each row has t,x,y.')
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--center",help="Optional observed orbit center, normalized x,y; useful for a partial arc.")
    args=p.parse_args()
    try:
        center=None
        if args.center:
            center=np.array([float(v) for v in args.center.split(",")])
            if center.shape!=(2,) or not np.isfinite(center).all() or not ((center>=0)&(center<=1)).all():
                raise ValueError("--center requires normalized x,y in [0,1].")
        result=measure(*read_points(args.points),center)
        with args.out.open("x",encoding="utf-8") as fp:
            json.dump(result,fp,ensure_ascii=False,indent=2)
            fp.write("\n")
        for msg in result["warnings"]:
            print(msg,file=sys.stderr)
    except (ValueError, OSError, TypeError, KeyError, np.linalg.LinAlgError) as exc:
        p.exit(1,f"{p.prog}: {exc}\n")


if __name__=="__main__":
    main()

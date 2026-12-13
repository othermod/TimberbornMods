#!/usr/bin/env python3
"""Generates the Spurge plant's seven .timbermesh models into NaturalResources/.

The spurge is the vanilla succulent's badwater-drinking desert cousin: a
sculpted Euphorbia candelabra rising from an armored scaly woody caudex
into a stout 5-ribbed central leader and flared, pinched-segment 4-ribbed
arms. Rib flanks map the Succulent atlas's green-to-burgundy leaf cell so
every rib crest carries a natural hand-painted crimson edge, and the woody
caudex wraps the atlas's V-scale armor at crisp tile density.

Ready-to-tap harvestable sap lives on a real 3D child mesh (`#Sap`) inside
SpurgeMature and SpurgeMatureDry: viscous liquid sap runs clinging down the
upper ribs and joints and swelling into heavy, glossy amber-crimson hanging
teardrops, exported collapsed for placement previews and toggled on event by
SpurgeSapVisual.

Every vertex color stays strictly within [0, 1] so Unity's Color32 baking
matches software previews. python3, stdlib only; deterministic.
"""

import math
import sys
from pathlib import Path

MOD_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from plantmesh import NULL_UV2, WIND_BEND_MAX, WIND_U, Node, mottle, write_model  # noqa: E402

MESH_DIR = MOD_ROOT / "NaturalResources" / "Trees" / "Spurge" / "Mesh"
MATERIAL = "Succulent"

# ---------------------------------------------------------------- atlas regions
# Verified alpha=255 pixel regions on Succulent_D (1024x1024).

# Rib flank sweep: u runs valley (sage green) -> flank -> crest (burgundy rim),
# staying strictly inside the opaque oval (v 0.71..0.84 alive, 0.21..0.34 dry).
RIB_U_VALLEY = 0.215
RIB_U_FLANK = 0.345
RIB_U_CREST = 0.445
RIB_V_ALIVE = (0.720, 0.835)
RIB_V_DRY = (0.220, 0.335)

# Plump crown-bud leaf mapping (inside the leaf cell with its red tip rim).
BUD_UV_ALIVE = ((0.180, 0.745), (0.310, 0.675), (0.440, 0.780), (0.310, 0.865))
BUD_UV_DRY = tuple((u, v - 0.5) for u, v in BUD_UV_ALIVE)

# Bright warm-neutral petiole patch (24x24 opaque, mean rgb 159/144/112) for
# vivid 3D sap droplets and dried latex stump pith.
SAP_PATCH = (0.070, 0.088, 0.585, 0.603)

# Scale-field bark strip (right half of Succulent_D, u 0.50..1.00).
SCALE_U0, SCALE_U1 = 0.504, 0.996

# ---------------------------------------------------------------- vector helpers


def _add(a, b, k=1.0):
    return (a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit(v):
    l = math.sqrt(_dot(v, v)) or 1.0
    return (v[0] / l, v[1] / l, v[2] / l)


def _clamp01(c):
    return tuple(max(0.0, min(1.0, x)) for x in c)


def _lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _mul(*factors):
    out = (1.0, 1.0, 1.0)
    for f in factors:
        out = tuple(x * y for x, y in zip(out, f))[:3] if isinstance(f, tuple) \
            else tuple(x * f for x in out)
    return _clamp01(out)


def _wind_uv(y):
    return (WIND_U, max(0.0, y) / 1.35 * WIND_BEND_MAX + 0.0005)


def _rodrigues(v, k, ang):
    ca, sa = math.cos(ang), math.sin(ang)
    kv = _cross(k, v)
    kd = _dot(k, v)
    return tuple(v[i] * ca + kv[i] * sa + k[i] * kd * (1.0 - ca) for i in range(3))


def _cr(p0, p1, p2, p3, t):
    t2, t3 = t * t, t * t * t
    return tuple(0.5 * ((2 * p1[k]) + (-p0[k] + p2[k]) * t
                        + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                        + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3)
                 for k in range(len(p1)))


def _sample_spline(ctrl, steps=16):
    out = []
    n = len(ctrl)
    for i in range(n - 1):
        p0 = ctrl[max(i - 1, 0)]
        p1 = ctrl[i]
        p2 = ctrl[i + 1]
        p3 = ctrl[min(i + 2, n - 1)]
        for j in range(steps):
            q = _cr(p0, p1, p2, p3, j / steps)
            out.append((q[:3], max(0.012, q[3])))
    out.append((ctrl[-1][:3], max(0.012, ctrl[-1][3])))
    return out


def _stations(ctrl, seg=0.22, cap=True):
    """Stations along (x, y, z, r) preserving every control point (waists,
    elbows) with parallel-transport frames."""
    steps = 16
    dense = _sample_spline(ctrl, steps)
    arc = [0.0]
    for (a, _), (b, _) in zip(dense, dense[1:]):
        arc.append(arc[-1] + math.dist(a, b))
    total = arc[-1]

    def at(s):
        s = max(0.0, min(total, s))
        lo, hi = 0, len(arc) - 2
        while lo < hi:
            mid = (lo + hi) // 2
            if arc[mid + 1] < s:
                lo = mid + 1
            else:
                hi = mid
        f = (s - arc[lo]) / max(arc[lo + 1] - arc[lo], 1e-9)
        p = _add(dense[lo][0], _sub(dense[lo + 1][0], dense[lo][0]), f)
        r = dense[lo][1] + (dense[lo + 1][1] - dense[lo][1]) * f
        return p, r

    marks = []
    for i in range(len(ctrl) - 1):
        s0, s1 = arc[i * steps], arc[(i + 1) * steps]
        k = max(1, math.ceil((s1 - s0) / seg))
        for j in range(k):
            marks.append(s0 + (s1 - s0) * j / k)
    marks.append(total)

    sts = []
    for s in marks:
        p, r = at(s)
        p0, _ = at(max(0.0, s - 0.015))
        p1, _ = at(min(total, s + 0.015))
        t = _unit(_sub(p1, p0))
        sts.append({"p": p, "r": r, "t": t, "arc": s, "cap": False})

    if cap:
        top = sts[-1]
        R = top["r"]
        for h_f, r_f in ((0.30, 0.78), (0.50, 0.40)):
            sts.append({"p": _add(top["p"], top["t"], h_f * R),
                        "r": max(R * r_f, 0.008), "t": top["t"],
                        "arc": top["arc"] + h_f * R, "cap": True})

    t0 = sts[0]["t"]
    ref = (1.0, 0.0, 0.0) if abs(t0[0]) < 0.85 else (0.0, 0.0, 1.0)
    e1 = _unit(_add(ref, t0, -_dot(ref, t0)))
    e2 = _unit(_cross(t0, e1))
    sts[0]["e1"], sts[0]["e2"] = e1, e2
    for i in range(1, len(sts)):
        t_prev, t_cur = sts[i - 1]["t"], sts[i]["t"]
        axis = _cross(t_prev, t_cur)
        al = math.sqrt(_dot(axis, axis))
        if al > 1e-6:
            ax = tuple(x / al for x in axis)
            ang = math.atan2(al, max(-1.0, min(1.0, _dot(t_prev, t_cur))))
            e1 = _rodrigues(e1, ax, ang)
        e1 = _unit(_add(e1, t_cur, -_dot(e1, t_cur)))
        e2 = _unit(_cross(t_cur, e1))
        sts[i]["e1"], sts[i]["e2"] = e1, e2
    return sts


# ---------------------------------------------------------------- palette
# All vertex tints live strictly in [0.0, 1.0].

COL_VALLEY_ALIVE = (0.44, 0.62, 0.56)   # deep cool desert shadow-teal-sage
COL_FLANK_ALIVE = (0.74, 0.93, 0.80)    # dusty desert jade-sage (cooler than Succulent)
COL_CREST_ALIVE = (0.98, 0.70, 0.60)    # warm burgundy-terracotta crest on red rim
COL_BLUSH_ALIVE = (0.62, 0.34, 0.33)    # badwater-maroon transition into caudex
COL_CROWN_ALIVE = (0.88, 0.99, 0.78)    # fresh pale-sage crown tip

COL_VALLEY_DRY = (0.52, 0.48, 0.32)
COL_FLANK_DRY = (0.88, 0.78, 0.52)      # sun-bleached olive-ochre
COL_CREST_DRY = (0.84, 0.52, 0.40)      # scorched rust crest
COL_BLUSH_DRY = (0.58, 0.38, 0.30)
COL_CROWN_DRY = (0.86, 0.74, 0.48)

COL_BARK_ROOT = (0.40, 0.30, 0.28)
COL_BARK_BODY = (0.60, 0.46, 0.41)
COL_BARK_LIP = (0.68, 0.50, 0.44)
COL_BARK_DRY = (0.68, 0.58, 0.48)
COL_DEAD_DARK = (0.58, 0.54, 0.50)      # sun-bleached desert driftwood husk
COL_DEAD_LIGHT = (0.84, 0.80, 0.74)

# 3D Sap liquid gradient (over SAP_PATCH rgb ~159/144/112):
# dark badwater-crimson seep -> molten amber run -> luminous golden-latex belly.
SAP_SEEP = (0.56, 0.13, 0.07)
SAP_RUN = (0.94, 0.40, 0.08)
SAP_BELLY = (1.00, 0.78, 0.22)
SAP_TIP = (1.00, 0.92, 0.46)
SAP_SPEC = (1.00, 0.98, 0.84)

# ---------------------------------------------------------------- woody caudex


def woody_caudex(node, ctrl, *, n_sides=8, buttresses=4, phase=0.2,
                 dry=False, dead=False, cut=False, col_id=0):
    """Armored V-scale woody base with flared root buttresses and collar lip."""
    sts = _stations(ctrl, seg=0.18, cap=False)
    rings = []
    for i, st in enumerate(sts):
        t_h = i / max(1, len(sts) - 1)
        flare = max(0.0, 1.0 - t_h * 2.0) ** 1.5
        pts = []
        for s in range(n_sides):
            ang = phase + s * 2.0 * math.pi / n_sides
            b_wave = 0.5 + 0.5 * math.cos(buttresses * (ang - phase))
            r = st["r"] * (1.0 + 0.25 * flare * b_wave)
            d = _add(tuple(x * math.cos(ang) for x in st["e1"]),
                     tuple(x * math.sin(ang) for x in st["e2"]))
            pts.append(_add(st["p"], d, r))
        rings.append(pts)

    nrms = []
    for i, pts in enumerate(rings):
        row = []
        for s in range(n_sides):
            e_prev = _sub(pts[s], pts[(s - 1) % n_sides])
            e_next = _sub(pts[(s + 1) % n_sides], pts[s])
            p0 = _unit(_cross(sts[i]["t"], e_prev))
            p1 = _unit(_cross(sts[i]["t"], e_next))
            rad = _sub(pts[s], sts[i]["p"])
            if _dot(p0, rad) < 0:
                p0 = tuple(-x for x in p0)
            if _dot(p1, rad) < 0:
                p1 = tuple(-x for x in p1)
            row.append(_unit(_add(p0, p1)))
        nrms.append(row)

    v_total = sts[-1]["arc"]
    for i in range(len(sts) - 1):
        t0 = sts[i]["arc"] / max(v_total, 1e-6)
        t1 = sts[i + 1]["arc"] / max(v_total, 1e-6)
        v0 = 0.14 + 0.68 * t0
        v1 = 0.14 + 0.68 * t1
        for s in range(n_sides):
            s1 = (s + 1) % n_sides
            u_span = SCALE_U1 - SCALE_U0
            half = n_sides // 2
            seg_u0 = SCALE_U0 + ((s % half) / half) * u_span
            seg_u1 = SCALE_U0 + (((s % half) + 1) / half) * u_span
            pts = [rings[i][s], rings[i][s1], rings[i + 1][s1], rings[i + 1][s]]
            uv = [(seg_u0, v0), (seg_u1, v0), (seg_u1, v1), (seg_u0, v1)]
            ns = [nrms[i][s], nrms[i][s1], nrms[i + 1][s1], nrms[i + 1][s]]

            def bark_c(ti, si):
                j = 0.90 + 0.16 * mottle(col_id, ti + 11, si + 3)
                if dead:
                    base = _lerp(COL_DEAD_DARK, COL_DEAD_LIGHT, ti)
                elif dry:
                    base = _lerp(COL_BARK_ROOT, COL_BARK_DRY, ti)
                else:
                    base = _lerp(COL_BARK_ROOT, COL_BARK_BODY, min(1.0, ti * 1.15))
                    if ti > 0.72:
                        base = _lerp(base, COL_BARK_LIP, (ti - 0.72) / 0.28)
                return _mul(base, j)

            tint = [bark_c(t0, s), bark_c(t0, s1), bark_c(t1, s1), bark_c(t1, s)]
            out_n = _unit(_add(_add(ns[0], ns[1]), _add(ns[2], ns[3])))
            node.quad(*pts, uv, tint, NULL_UV2, outward=out_n, normals=ns)

    top_ring = rings[-1]
    top_st = sts[-1]
    if cut:
        # Concentric cut bowl: dark bark bevel -> dried creamy latex ring -> amber pith.
        mid_ring = [_add(_add(top_st["p"], _sub(p, top_st["p"]), 0.72), top_st["t"], -0.018)
                    for p in top_ring]
        in_ring = [_add(_add(top_st["p"], _sub(p, top_st["p"]), 0.36), top_st["t"], -0.052)
                   for p in top_ring]
        center = _add(top_st["p"], top_st["t"], -0.068)
        up = top_st["t"]
        u0, u1, v0, v1 = SAP_PATCH
        uv_q = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        for s in range(n_sides):
            s1 = (s + 1) % n_sides
            node.quad(top_ring[s], top_ring[s1], mid_ring[s1], mid_ring[s], uv_q,
                      [(0.52, 0.38, 0.30), (0.52, 0.38, 0.30), (0.92, 0.80, 0.56), (0.92, 0.80, 0.56)],
                      NULL_UV2, outward=up)
            node.quad(mid_ring[s], mid_ring[s1], in_ring[s1], in_ring[s], uv_q,
                      [(0.96, 0.86, 0.62), (0.96, 0.86, 0.62), (0.76, 0.44, 0.22), (0.76, 0.44, 0.22)],
                      NULL_UV2, outward=up)
            node.tri_n(in_ring[s], in_ring[s1], center,
                       [(u0, v0), (u1, v0), ((u0 + u1) * 0.5, v1)],
                       [(0.72, 0.38, 0.18), (0.72, 0.38, 0.18), (0.56, 0.24, 0.12)],
                       NULL_UV2, [up, up, up], up)
    else:
        apex = _add(top_st["p"], top_st["t"], 0.03)
        u0, u1, v0, v1 = (0.60, 0.68, 0.32, 0.40)
        for s in range(n_sides):
            s1 = (s + 1) % n_sides
            node.tri_n(top_ring[s], top_ring[s1], apex,
                       [(u0, v0), (u1, v0), (u1, v1)],
                       COL_BARK_ROOT, NULL_UV2, [top_st["t"]] * 3, top_st["t"])

    bot_ring = rings[0]
    bot_st = sts[0]
    bot_pt = _add(bot_st["p"], bot_st["t"], -0.05)
    dn = tuple(-x for x in bot_st["t"])
    u0, u1, v0, v1 = (0.60, 0.66, 0.30, 0.36)
    for s in range(n_sides):
        s1 = (s + 1) % n_sides
        node.tri_n(bot_ring[s1], bot_ring[s], bot_pt,
                   [(u0, v0), (u1, v0), (u1, v1)],
                   (0.18, 0.14, 0.14), NULL_UV2, [dn] * 3, dn)
    return sts


# ---------------------------------------------------------------- ribbed arms
# Crisp deep 3-vertex-per-rib star cross-section (crest, valley) OR 4-vertex
# (crest, flank, valley, flank): 3-vertex-per-rib keeps low-poly Timberborn
# crispness AND cuts triangle counts nearly in half while keeping deep flutes!

RIB_PROFILE = (
    (0.00, 1.00, "crest"),
    (0.26, 0.77, "flank"),
    (0.50, 0.58, "valley"),
    (0.74, 0.77, "flank"),
)


def _ring_points(st, n_ribs, phase, valley_depth=0.58, scallop=0.0):
    pts, roles = [], []
    cap_flat = 0.55 if st["cap"] else 0.0
    step = 2.0 * math.pi / n_ribs
    for k in range(n_ribs):
        base = phase + k * step
        for frac, _, role in RIB_PROFILE:
            ang = base + frac * step
            if role == "valley":
                rs = valley_depth
            elif role == "flank":
                rs = 0.5 * (1.0 + valley_depth) + 0.015
            else:
                rs = 1.0 + scallop
            rs = rs + (1.0 - rs) * cap_flat
            d = _add(tuple(x * math.cos(ang) for x in st["e1"]),
                     tuple(x * math.sin(ang) for x in st["e2"]))
            pts.append(_add(st["p"], d, st["r"] * rs))
            roles.append(role)
    return pts, roles


def _rib_normals(sts, rings):
    n_st = len(sts)
    n_p = len(rings[0][0])
    qn = []
    for i in range(n_st - 1):
        row = []
        pA, pB = rings[i][0], rings[i + 1][0]
        t_mid = _unit(_add(sts[i]["t"], sts[i + 1]["t"]))
        for s in range(n_p):
            s1 = (s + 1) % n_p
            e_ring = _sub(pA[s1], pA[s])
            e_up = _sub(pB[s], pA[s])
            n = _unit(_cross(e_ring, e_up))
            out_ref = _unit(_cross(e_ring, t_mid))
            if _dot(n, out_ref) < 0:
                n = tuple(-x for x in n)
            row.append(n)
        qn.append(row)

    corner_n = []
    for i in range(n_st - 1):
        row = []
        roles = rings[i][1]
        for s in range(n_p):
            s1 = (s + 1) % n_p
            s_prev = (s - 1) % n_p
            s_next = (s + 1) % n_p

            def vnorm(ri, si, face_n, side_idx):
                acc = face_n
                if ri == i and i > 0:
                    acc = _add(acc, qn[i - 1][s], 0.78)
                elif ri == i + 1 and i + 1 < n_st - 1:
                    acc = _add(acc, qn[i + 1][s], 0.78)
                w_h = 0.78 if roles[si] == "flank" else 0.22
                acc = _add(acc, qn[i][side_idx], w_h)
                return _unit(acc)

            fn = qn[i][s]
            row.append((vnorm(i, s, fn, s_prev), vnorm(i, s1, fn, s_next),
                        vnorm(i + 1, s1, fn, s_next), vnorm(i + 1, s, fn, s_prev), fn))
        corner_n.append(row)
    return corner_n


def ribbed_arm(node, ctrl, *, n_ribs=4, phase=0.0, col_id=0,
               blush_y=0.45, dry=False, dead=False, broken=False,
               valley_depth=0.58, seg=0.22):
    """Sculpted deeply-ribbed Euphorbia column with crimson rib edges and dome cap."""
    sts = _stations(ctrl, seg=seg, cap=not broken)
    rings = []
    total_arc = sts[-1]["arc"]
    for st in sts:
        sc = 0.0 if (st["cap"] or dead) else 0.06 * math.sin(st["arc"] * 17.0 + col_id * 1.9)
        vd = valley_depth - (0.04 if dry else 0.0) - (0.07 if dead else 0.0)
        rings.append(_ring_points(st, n_ribs, phase, valley_depth=vd, scallop=sc))

    cn = _rib_normals(sts, rings)
    n_p = len(rings[0][0])
    v_lo, v_hi = RIB_V_DRY if dry else RIB_V_ALIVE
    top_y = sts[-3]["p"][1] if not broken else sts[-1]["p"][1]

    for i in range(len(sts) - 1):
        pA, rA = rings[i]
        pB, rB = rings[i + 1]
        f0 = sts[i]["arc"] / max(total_arc, 1e-6)
        f1 = sts[i + 1]["arc"] / max(total_arc, 1e-6)
        v0 = v_lo + (v_hi - v_lo) * (0.5 - 0.5 * math.cos(f0 * math.pi * 2.0))
        v1 = v_lo + (v_hi - v_lo) * (0.5 - 0.5 * math.cos(f1 * math.pi * 2.0))

        for s in range(n_p):
            s1 = (s + 1) % n_p
            pts = [pA[s], pA[s1], pB[s1], pB[s]]
            n00, n01, n11, n10, fn = cn[i][s]

            if dead:
                half = max(1, n_p // 2)
                u0 = SCALE_U0 + ((s % half) / half) * (SCALE_U1 - SCALE_U0)
                u1 = SCALE_U0 + (((s % half) + 1) / half) * (SCALE_U1 - SCALE_U0)
                dv0 = 0.16 + 0.65 * (f0 % 0.5) * 2.0
                dv1 = 0.16 + 0.65 * (f1 % 0.5) * 2.0
                if dv1 < dv0:
                    dv0, dv1 = 0.16, 0.81
                uv = [(u0, dv0), (u1, dv0), (u1, dv1), (u0, dv1)]
            else:
                def u_for(role):
                    if role == "crest":
                        return RIB_U_CREST
                    if role == "flank":
                        return RIB_U_FLANK
                    return RIB_U_VALLEY

                ua, ub = u_for(rA[s]), u_for(rA[s1])
                uv = [(ua, v0), (ub, v0), (ub, v1), (ua, v1)]

            def vert_tint(pt, role, ri, si):
                j = 0.92 + 0.12 * mottle(col_id * 13 + 5, ri, si)
                if dead:
                    h_f = max(0.0, min(1.0, (pt[1] + 0.05) / 1.15))
                    base = _lerp(COL_DEAD_DARK, COL_DEAD_LIGHT, h_f)
                    if role == "valley":
                        base = _mul(base, 0.74)
                    return _mul(base, j)
                if dry:
                    base = COL_CREST_DRY if role == "crest" else (
                        COL_FLANK_DRY if role == "flank" else COL_VALLEY_DRY)
                    blush = COL_BLUSH_DRY
                    crown = COL_CROWN_DRY
                else:
                    base = COL_CREST_ALIVE if role == "crest" else (
                        COL_FLANK_ALIVE if role == "flank" else COL_VALLEY_ALIVE)
                    blush = COL_BLUSH_ALIVE
                    crown = COL_CROWN_ALIVE
                b_f = max(0.0, min(1.0, (blush_y + 0.18 - pt[1]) / 0.24))
                c = _lerp(base, blush, b_f * b_f * (3 - 2 * b_f) * 0.72)
                c_f = max(0.0, min(1.0, (pt[1] - (top_y - 0.24)) / 0.30))
                if role != "crest":
                    c = _lerp(c, crown, c_f * 0.55)
                return _mul(c, j)

            tint = [
                vert_tint(pts[0], rA[s], i, s),
                vert_tint(pts[1], rA[s1], i, s1),
                vert_tint(pts[2], rB[s1], i + 1, s1),
                vert_tint(pts[3], rB[s], i + 1, s),
            ]
            node.quad(*pts, uv, tint, NULL_UV2, outward=fn, normals=[n00, n01, n11, n10])

    last_pts, _ = rings[-1]
    top_st = sts[-1]
    apex = _add(top_st["p"], top_st["t"], 0.008 if broken else 0.025)
    for s in range(n_p):
        s1 = (s + 1) % n_p
        if broken:
            u0, u1, bv0, bv1 = SAP_PATCH
            uv = [(u0, bv0), (u1, bv0), ((u0 + u1) * 0.5, bv1)]
            tint = (0.76, 0.70, 0.62)
        elif dead:
            u0, u1, bv0, bv1 = (0.60, 0.68, 0.42, 0.50)
            uv = [(u0, bv0), (u1, bv0), ((u0 + u1) * 0.5, bv1)]
            tint = COL_DEAD_LIGHT
        else:
            uv = [(RIB_U_FLANK, v_lo + 0.04), (RIB_U_FLANK, v_hi - 0.04),
                  (RIB_U_VALLEY, 0.5 * (v_lo + v_hi))]
            tint = COL_CROWN_DRY if dry else COL_CROWN_ALIVE
        node.tri_n(last_pts[s], last_pts[s1], apex, uv, tint, NULL_UV2,
                   [top_st["t"]] * 3, top_st["t"])

    first_pts, _ = rings[0]
    bot_st = sts[0]
    bot_pt = _add(bot_st["p"], bot_st["t"], -0.04)
    dn = tuple(-x for x in bot_st["t"])
    u0, u1, bv0, bv1 = (0.60, 0.66, 0.30, 0.36)
    for s in range(n_p):
        s1 = (s + 1) % n_p
        node.tri_n(first_pts[s1], first_pts[s], bot_pt,
                   [(u0, bv0), (u1, bv0), (u1, bv1)],
                   (0.18, 0.14, 0.14), NULL_UV2, [dn] * 3, dn)
    return sts, rings


# ---------------------------------------------------------------- soft crown tuft
# Tight, nestled, rounded 3D fleshy tip-buds (compact succulent rosette crown,
# soft silhouette rather than spiky horns).


def crown_tuft(node, st, phase, n_buds=4, scale=1.0, dry=False, col_id=0):
    uv_quad = BUD_UV_DRY if dry else BUD_UV_ALIVE
    base_col = (0.84, 0.76, 0.50) if dry else (0.78, 0.95, 0.74)
    tip_col = (0.86, 0.56, 0.42) if dry else (0.98, 0.74, 0.62)
    u_r, u_l, u_t, u_ri = uv_quad
    u_m = (0.310, 0.755 - (0.5 if dry else 0.0))

    for k in range(n_buds):
        ang = phase + (k + 0.5) * 2.0 * math.pi / n_buds
        j = 0.93 + 0.12 * mottle(col_id, 71, k)
        rad_dir = _unit(_add(tuple(x * math.cos(ang) for x in st["e1"]),
                             tuple(x * math.sin(ang) for x in st["e2"])))
        side_dir = _unit(_cross(st["t"], rad_dir))
        # Upright, cupped inward slightly around the crown dome.
        tilt = math.radians(52.0 if dry else 72.0)
        fwd = _unit(_add(rad_dir, st["t"], math.tan(tilt)))
        up_b = _unit(_cross(side_dir, fwd))

        length = 0.092 * scale * (0.9 + 0.18 * mottle(col_id, 19, k))
        width = 0.044 * scale
        thick = 0.024 * scale

        root = _add(_add(st["p"], rad_dir, st["r"] * 0.28), st["t"], 0.010 * scale)
        mid = _add(root, fwd, length * 0.56)
        tip = _add(root, fwd, length)

        p_l = _add(mid, side_dir, -width)
        p_r = _add(mid, side_dir, width)
        p_top = _add(mid, up_b, thick)
        p_bot = _add(mid, up_b, -thick * 0.75)

        c_root = _mul(base_col, 0.80 * j)
        c_mid = _mul(base_col, j)
        c_tip = _mul(tip_col, j)
        c_bot = _mul(base_col, 0.70 * j)

        for a, b, c, uvs, cols, out in (
            (root, p_r, p_top, [u_r, u_ri, u_m], [c_root, c_mid, c_mid], up_b),
            (root, p_top, p_l, [u_r, u_m, u_l], [c_root, c_mid, c_mid], up_b),
            (p_top, p_r, tip, [u_m, u_ri, u_t], [c_mid, c_mid, c_tip], up_b),
            (p_top, tip, p_l, [u_m, u_t, u_l], [c_mid, c_tip, c_mid], up_b),
            (root, p_bot, p_r, [u_r, u_m, u_ri], [c_root, c_bot, c_mid], tuple(-x for x in up_b)),
            (root, p_l, p_bot, [u_r, u_l, u_m], [c_root, c_mid, c_bot], tuple(-x for x in up_b)),
            (p_bot, tip, p_r, [u_m, u_t, u_ri], [c_bot, c_tip, c_mid], tuple(-x for x in up_b)),
            (p_bot, p_l, tip, [u_m, u_l, u_t], [c_bot, c_mid, c_tip], tuple(-x for x in up_b)),
        ):
            node.tri(a, b, c, uvs, cols, NULL_UV2, outward=out)


# ---------------------------------------------------------------- 3D oozing sap
# Thick viscous badwater-amber/crimson sap runs that hug the plant's vertical
# ribs and swell at the bottom into plump, glistening teardrops (reading clearly
# as oozing liquid sap, NOT round fruit hanging off elbows).


def add_sap_drip(sap_node, anchors, outwards, *, drop_r=0.056, sides=6, seed=0):
    """Sculpts a viscous sap runnel hugging a sequence of stem surface points
    (from upper seep down to lower pooling drop) and swelling at its lower end
    into a heavy, glossy hanging teardrop."""
    # anchors: 3 points along the stem from top seep to lower pool;
    # outwards: matching unit outward surface normals at those 3 points.
    a0, a1, a2 = anchors
    o0, o1, o2 = (_unit(v) for v in outwards)
    down = (0.0, -1.0, 0.0)

    # Interpolate 5 stations hugging the arm curve, swelling gently outward at bottom.
    def pt_at(t):
        if t <= 0.5:
            f = t * 2.0
            p = _lerp(a0, a1, f)
            o = _unit(_lerp(o0, o1, f))
        else:
            f = (t - 0.5) * 2.0
            p = _lerp(a1, a2, f)
            o = _unit(_lerp(o1, o2, f))
        return p, o

    # (t_along, outward_push, rx_side, rz_out, color)
    spec = [
        (0.00, -0.012, drop_r * 0.26, drop_r * 0.24, SAP_SEEP),
        (0.28,  0.009, drop_r * 0.38, drop_r * 0.34, SAP_RUN),
        (0.60,  0.016, drop_r * 0.62, drop_r * 0.56, SAP_RUN),
        (0.86,  0.032, drop_r * 1.00, drop_r * 0.94, SAP_BELLY),
        (1.00,  0.030, drop_r * 0.68, drop_r * 0.64, SAP_TIP),
    ]
    centers, outs = [], []
    for t, push, _, _, _ in spec:
        p, o = pt_at(t)
        centers.append(_add(p, o, push))
        outs.append(o)
    top_cap = _add(_add(centers[0], _unit(_sub(a0, a1)), 0.014), o0, -0.014)
    slide_end = _unit(_add(_unit(_sub(a2, a1)), down, 0.55))
    bot_tip = _add(centers[-1], slide_end, drop_r * 0.85)

    rings, ring_nrms = [], []
    for idx, (_, _, rx, rz, col) in enumerate(spec):
        c = centers[idx]
        p_prev = top_cap if idx == 0 else centers[idx - 1]
        p_next = bot_tip if idx == len(spec) - 1 else centers[idx + 1]
        slide = _unit(_sub(p_next, p_prev))
        out_n = _unit(_add(outs[idx], slide, -_dot(outs[idx], slide)))
        side_v = _unit(_cross(slide, out_n))
        pts, nrms = [], []
        for k in range(sides):
            ang = k * 2.0 * math.pi / sides + seed * 0.17
            ca, sa = math.cos(ang), math.sin(ang)
            depth = rz if ca >= 0 else rz * 0.48
            p = _add(_add(c, out_n, depth * ca), side_v, rx * sa)
            slope = -0.18 if idx == 1 else (0.16 if idx == 3 else 0.45 if idx == 4 else 0.0)
            dn = _unit(_add(_add(out_n, side_v, sa * 0.95), slide, slope))
            if ca < 0:
                dn = _unit(_add(tuple(-x for x in out_n), side_v, sa))
            pts.append(p)
            nrms.append(dn)
        rings.append((pts, col))
        ring_nrms.append(nrms)

    w_uv1 = _wind_uv(a1[1])
    u0, u1, v0, v1 = SAP_PATCH
    sun_hint = _unit((-0.45, 0.72, -0.45))

    def shade(col, nrm, ring_idx):
        hl = max(0.0, _dot(nrm, sun_hint)) ** 2.6
        if ring_idx in (2, 3, 4):
            return _lerp(col, SAP_SPEC, hl * 0.68)
        return col

    for i in range(len(rings) - 1):
        pA, cA = rings[i]
        pB, cB = rings[i + 1]
        nA, nB = ring_nrms[i], ring_nrms[i + 1]
        for k in range(sides):
            k1 = (k + 1) % sides
            pts = [pA[k], pA[k1], pB[k1], pB[k]]
            ns = [nA[k], nA[k1], nB[k1], nB[k]]
            out_f = _unit(_add(_add(ns[0], ns[1]), _add(ns[2], ns[3])))
            cols = [shade(cA, nA[k], i), shade(cA, nA[k1], i),
                    shade(cB, nB[k1], i + 1), shade(cB, nB[k], i + 1)]
            uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            sap_node.quad(*pts, uv, cols, NULL_UV2, outward=out_f, normals=ns, uv1=w_uv1)

    lp, lc = rings[-1]
    ln = ring_nrms[-1]
    for k in range(sides):
        k1 = (k + 1) % sides
        sap_node.tri_n(lp[k], lp[k1], bot_tip,
                       [(u0, v0), (u1, v0), ((u0 + u1) * 0.5, v1)],
                       [lc, lc, SAP_TIP], NULL_UV2, [ln[k], ln[k1], slide_end], slide_end, uv1=w_uv1)

    fp, _ = rings[0]
    up_n = _unit(_sub(top_cap, centers[0]))
    for k in range(sides):
        k1 = (k + 1) % sides
        sap_node.tri_n(fp[k1], fp[k], top_cap,
                       [(u0, v0), (u1, v0), ((u0 + u1) * 0.5, v1)],
                       SAP_SEEP, NULL_UV2, [up_n] * 3, up_n, uv1=w_uv1)


def _surface_point(sts, rings, frac, rib_k, sub_idx):
    """Interpolated surface point & outward direction along a column's rib/valley."""
    body_n = len(sts) - 3
    f = max(0.05, min(0.98, frac)) * body_n
    i0 = max(0, min(body_n - 1, int(math.floor(f))))
    i1 = min(body_n, i0 + 1)
    t = f - i0
    pts0, pts1 = rings[i0][0], rings[i1][0]
    n_ribs = len(pts0) // len(RIB_PROFILE)
    vi = (rib_k % n_ribs) * len(RIB_PROFILE) + sub_idx
    p = _lerp(pts0[vi], pts1[vi], t)
    c = _lerp(sts[i0]["p"], sts[i1]["p"], t)
    return p, _unit(_sub(p, c))


def _place_sap_runs(sap_node, sts, rings, placements, seed_base=0):
    """Places arm-hugging 3D sap runs at (top_frac, bot_frac, rib_idx, on_valley, drop_r)."""
    for k, (f_top, f_bot, rib_k, on_valley, drop_r) in enumerate(placements):
        sub = 2 if on_valley else 0
        f_mid = 0.5 * (f_top + f_bot)
        p0, o0 = _surface_point(sts, rings, f_top, rib_k, sub)
        p1, o1 = _surface_point(sts, rings, f_mid, rib_k, sub)
        p2, o2 = _surface_point(sts, rings, f_bot, rib_k, sub)
        add_sap_drip(sap_node, (p0, p1, p2), (o0, o1, o2),
                     drop_r=drop_r, seed=seed_base + k)


# ---------------------------------------------------------------- plant layouts
# Sculpted Euphorbia candelabra: flared scaly woody caudex, strongly pinched
# growth segments, wide chalice-like angled arms (distinct from both the squat
# vanilla Succulent and cartoon vertical saguaro pipes).

CAUDEX_MATURE = [
    (0.500, -0.18, 0.500, 0.215),
    (0.502,  0.02, 0.498, 0.194),
    (0.506,  0.24, 0.495, 0.168),
    (0.508,  0.42, 0.494, 0.178),  # flared armored woody collar
    (0.508,  0.49, 0.494, 0.146),
]

LEADER_MATURE = [
    (0.508, 0.36, 0.494, 0.136),
    (0.512, 0.62, 0.492, 0.168),   # lower swollen ribbed lobe
    (0.516, 0.86, 0.490, 0.106),   # dramatic pinched Euphorbia waist
    (0.514, 1.14, 0.492, 0.162),   # proud upper club-lobe
    (0.510, 1.40, 0.495, 0.148),
    (0.508, 1.54, 0.496, 0.118),
]


def _make_arm(y0, ang_deg, reach_mid, reach_tip, elbow_y, tip_y, r_base, r_lobe, r_tip):
    """Flared Euphorbia candelabra arm: sweeps diagonally out from the caudex,
    curves upward with a pinched seasonal waist, and flares slightly outward
    like a sculptural desert chandelier."""
    a = math.radians(ang_deg)
    dx, dz = math.cos(a), -math.sin(a)
    waist_y = elbow_y + (tip_y - elbow_y) * 0.42
    lobe_y = elbow_y + (tip_y - elbow_y) * 0.74
    pts = [
        (0.06, y0 - 0.04, r_base * 0.82),
        (reach_mid * 0.56, y0 + 0.08, r_base * 1.02),
        (reach_mid * 0.94, elbow_y, r_base * 1.08),      # bold lower elbow lobe
        (reach_mid * 1.02, waist_y, r_lobe * 0.72),      # crisp pinched segment joint
        (reach_mid + (reach_tip - reach_mid) * 0.65, lobe_y, r_lobe * 1.12),  # plump upper lobe
        (reach_tip, tip_y, r_tip),
    ]
    return [(0.508 + dx * off, y, 0.494 + dz * off, r) for off, y, r in pts]


def _make_pup(origin_xyz, ang_deg, reach, height, r0, r_tip):
    ox, oy, oz = origin_xyz
    a = math.radians(ang_deg)
    dx, dz = math.cos(a), -math.sin(a)
    return [
        (ox, oy, oz, r0 * 0.80),
        (ox + dx * reach * 0.58, oy + height * 0.30, oz + dz * reach * 0.58, r0 * 1.04),
        (ox + dx * reach * 0.95, oy + height * 0.68, oz + dz * reach * 0.95, r_tip * 1.12),
        (ox + dx * reach * 1.02, oy + height, oz + dz * reach * 1.02, r_tip * 0.88),
    ]


def _wilt_ctrl(ctrl, sag=1.0, thin=0.82):
    y_min = ctrl[0][1]
    y_max = max(c[1] for c in ctrl)
    span = max(0.05, y_max - y_min)
    out = []
    for x, y, z, r in ctrl:
        t = max(0.0, (y - max(0.18, y_min)) / span)
        t = t * t * (3.0 - 2.0 * t)
        dx, dz = x - 0.5, z - 0.5
        d = math.hypot(dx, dz)
        push = (dx / d * 0.095 * sag * t, dz / d * 0.095 * sag * t) if d > 0.02 else (0.045 * sag * t, 0.025 * sag * t)
        y_new = y - 0.18 * sag * t * min(1.0, span)
        r_new = r * (1.0 - (1.0 - thin) * t)
        out.append((x + push[0], y_new, z + push[1], r_new))
    return out


# ---------------------------------------------------------------- stages


def build_mature(dry=False):
    name = "SpurgeMatureDry" if dry else "SpurgeMature"
    n = Node(name, allow_concave=True)
    sap = Node("#Sap", scl=(0.001, 0.001, 0.001), allow_concave=True)

    caudex = _wilt_ctrl(CAUDEX_MATURE, 0.25, 0.94) if dry else CAUDEX_MATURE
    woody_caudex(n, caudex, n_sides=8, buttresses=4, phase=0.25, dry=dry, col_id=0)

    leader_ctrl = _wilt_ctrl(LEADER_MATURE, 0.65, 0.82) if dry else LEADER_MATURE
    l_sts, l_rings = ribbed_arm(
        n, leader_ctrl, n_ribs=5, phase=0.22, col_id=1, blush_y=0.50, dry=dry, seg=0.28,
    )
    crown_tuft(n, l_sts[-3], 0.22, n_buds=5, scale=0.92, dry=dry, col_id=1)

    # Arm-hugging viscous sap runs + paired smaller beads at upper bulges & joints.
    _place_sap_runs(sap, l_sts, l_rings, [
        (0.87, 0.62, 0, False, 0.058),
        (0.85, 0.60, 2, False, 0.056),
        (0.84, 0.59, 4, False, 0.054),
        (0.64, 0.43, 1, True,  0.054),
        (0.62, 0.41, 3, True,  0.052),
        (0.88, 0.76, 1, False, 0.036),
        (0.86, 0.74, 3, False, 0.036),
    ], seed_base=10)

    # Three asymmetric flared candelabra arms (chalice sweep, strong height rhythm).
    arms_spec = [
        # (y0, ang, reach_mid, reach_tip, elbow_y, tip_y, r_base, r_lobe, r_tip, phase, cid)
        (0.38,  22.0, 0.34, 0.43, 0.64, 1.40, 0.112, 0.114, 0.092, 0.35, 2),
        (0.45, 146.0, 0.37, 0.46, 0.70, 1.24, 0.110, 0.108, 0.088, 0.90, 3),
        (0.40, 266.0, 0.31, 0.38, 0.62, 1.08, 0.106, 0.104, 0.086, 1.50, 4),
    ]
    arm_sap = [
        [(0.86, 0.62, 0, False, 0.052), (0.72, 0.48, 2, True, 0.048), (0.85, 0.73, 1, False, 0.034)],
        [(0.86, 0.62, 1, False, 0.052), (0.70, 0.48, 3, True, 0.048), (0.84, 0.72, 2, False, 0.034)],
        [(0.85, 0.60, 0, False, 0.050), (0.68, 0.46, 2, True, 0.046)],
    ]
    for idx, (y0, ang, rm, rt, el_y, tip_y, rb, rl, rtip, ph, cid) in enumerate(arms_spec):
        ctrl = _make_arm(y0, ang, rm, rt, el_y, tip_y, rb, rl, rtip)
        if dry:
            ctrl = _wilt_ctrl(ctrl, 1.08, 0.78)
        a_sts, a_rings = ribbed_arm(
            n, ctrl, n_ribs=4, phase=ph, col_id=cid, blush_y=y0 + 0.08, dry=dry, seg=0.28,
        )
        crown_tuft(n, a_sts[-3], ph, n_buds=4, scale=0.80, dry=dry, col_id=cid)
        _place_sap_runs(sap, a_sts, a_rings, arm_sap[idx], seed_base=30 + idx * 10)

        # Secondary sculptural fork emerging off Arm 2's outer bend.
        if idx == 1:
            elbow_pt = a_sts[max(1, len(a_sts) // 3)]["p"]
            sub_ctrl = _make_pup(elbow_pt, ang + 40.0, 0.17, 0.34, 0.070, 0.060)
            if dry:
                sub_ctrl = _wilt_ctrl(sub_ctrl, 0.95, 0.80)
            s_sts, _ = ribbed_arm(n, sub_ctrl, n_ribs=4, phase=ph + 0.5, col_id=5,
                                  blush_y=elbow_pt[1] - 0.1, dry=dry, seg=0.22)
            crown_tuft(n, s_sts[-3], ph + 0.5, n_buds=4, scale=0.52, dry=dry, col_id=5)

    # Low basal shoot balancing the widest gap of the caudex.
    pup_ctrl = _make_pup((0.508, 0.28, 0.494), 324.0, 0.25, 0.42, 0.080, 0.068)
    if dry:
        pup_ctrl = _wilt_ctrl(pup_ctrl, 0.95, 0.80)
    p_sts, p_rings = ribbed_arm(n, pup_ctrl, n_ribs=4, phase=0.6, col_id=6,
                                blush_y=0.38, dry=dry, seg=0.22)
    crown_tuft(n, p_sts[-3], 0.6, n_buds=4, scale=0.56, dry=dry, col_id=6)
    _place_sap_runs(sap, p_sts, p_rings, [(0.92, 0.62, 0, False, 0.046)], seed_base=80)

    n.children.append(sap)
    return n


def build_mature_dead():
    """Sun-bleached, gnarled skeletal desert husk with curved withered tip and
    broken crooked arms (matching vanilla SucculentMatureDead's tapering drama)."""
    n = Node("SpurgeMatureDead", allow_concave=True)
    caudex = [
        (0.500, -0.18, 0.500, 0.185),
        (0.494,  0.04, 0.506, 0.162),
        (0.480,  0.26, 0.514, 0.136),
        (0.466,  0.42, 0.520, 0.122),
    ]
    woody_caudex(n, caudex, n_sides=8, buttresses=4, phase=0.25, dead=True, col_id=20)

    # Leaning, tapering withered main spire curving into a dried point.
    trunk = [
        (0.468, 0.34, 0.518, 0.114),
        (0.452, 0.62, 0.528, 0.102),
        (0.424, 0.88, 0.538, 0.074),
        (0.382, 1.12, 0.548, 0.036),
    ]
    ribbed_arm(n, trunk, n_ribs=5, phase=0.22, col_id=21, dead=True, broken=False, seg=0.20)

    # One crooked withered arm tapering to a claw tip.
    claw = [
        (0.474, 0.36, 0.514, 0.082),
        (0.625, 0.46, 0.458, 0.072),
        (0.730, 0.68, 0.412, 0.056),
        (0.768, 0.88, 0.394, 0.026),
    ]
    ribbed_arm(n, claw, n_ribs=4, phase=0.4, col_id=22, dead=True, broken=False, seg=0.18)

    # One snapped jagged lower arm stub.
    stub = [
        (0.466, 0.40, 0.520, 0.076),
        (0.340, 0.48, 0.610, 0.062),
        (0.268, 0.60, 0.678, 0.052),
    ]
    ribbed_arm(n, stub, n_ribs=4, phase=1.1, col_id=23, dead=True, broken=True, seg=0.16)
    return n


def build_seedling(dry=False):
    """Plump 4-ribbed miniature spurge spire on a tiny scaly collar with baby buds."""
    n = Node("SpurgeSeedlingDry" if dry else "SpurgeSeedling", allow_concave=True)
    base = [
        (0.500, -0.08, 0.500, 0.108),
        (0.500,  0.04, 0.500, 0.096),
        (0.502,  0.14, 0.499, 0.088),
    ]
    woody_caudex(n, base, n_sides=6, buttresses=3, phase=0.3, dry=dry, col_id=30)

    main = [
        (0.502, 0.10, 0.499, 0.086),
        (0.505, 0.28, 0.497, 0.110),
        (0.506, 0.44, 0.496, 0.098),
        (0.504, 0.55, 0.497, 0.076),
    ]
    if dry:
        main = _wilt_ctrl(main, 0.90, 0.78)
    sts, _ = ribbed_arm(n, main, n_ribs=4, phase=0.25, col_id=31,
                        blush_y=0.20, dry=dry, seg=0.15)
    crown_tuft(n, sts[-3], 0.25, n_buds=4, scale=0.68, dry=dry, col_id=31)

    bud1 = _make_pup((0.502, 0.16, 0.499), 30.0, 0.15, 0.23, 0.056, 0.046)
    bud2 = _make_pup((0.502, 0.20, 0.499), 188.0, 0.13, 0.19, 0.050, 0.042)
    for k, bctrl in enumerate((bud1, bud2)):
        if dry:
            bctrl = _wilt_ctrl(bctrl, 0.95, 0.78)
        bsts, _ = ribbed_arm(n, bctrl, n_ribs=4, phase=0.6 + k, col_id=32 + k,
                             blush_y=0.20, dry=dry, seg=0.16)
        crown_tuft(n, bsts[-3], 0.6 + k, n_buds=4, scale=0.36, dry=dry, col_id=32 + k)
    return n


def build_seedling_dead():
    """Shriveled, crooked, tapering dried seedling husk."""
    n = Node("SpurgeSeedlingDead", allow_concave=True)
    ctrl = [
        (0.500, -0.08, 0.500, 0.092),
        (0.490,  0.07, 0.506, 0.082),
        (0.462,  0.22, 0.516, 0.056),
        (0.428,  0.34, 0.526, 0.022),
    ]
    ribbed_arm(n, ctrl, n_ribs=4, phase=0.3, col_id=40, dead=True, broken=False, seg=0.12)
    return n


def build_mature_stump():
    """Flared scaly woody stump with concentric recessed dried-latex cut bowl."""
    n = Node("SpurgeMatureStump", allow_concave=True)
    stump = [
        (0.500, -0.18, 0.500, 0.215),
        (0.502,  0.02, 0.499, 0.192),
        (0.505,  0.16, 0.497, 0.172),
        (0.506,  0.26, 0.497, 0.168),
    ]
    woody_caudex(n, stump, n_sides=8, buttresses=4, phase=0.25, cut=True, col_id=50)
    return n


# ---------------------------------------------------------------- output


def build_all():
    return [
        ("SpurgeSeedling", build_seedling(False)),
        ("SpurgeSeedlingDry", build_seedling(True)),
        ("SpurgeSeedlingDead", build_seedling_dead()),
        ("SpurgeMature", build_mature(False)),
        ("SpurgeMatureDry", build_mature(True)),
        ("SpurgeMatureDead", build_mature_dead()),
        ("SpurgeMatureStump", build_mature_stump()),
    ]


def main():
    MESH_DIR.mkdir(parents=True, exist_ok=True)
    for name, node in build_all():
        s = write_model(name, node, MESH_DIR, MATERIAL)
        extra = ""
        if node.children:
            cs = node.children[0].stats()
            extra = f" (+{node.children[0].name} {cs['tris']} tris)"
        r = max(s["max"][0] - s["min"][0], s["max"][2] - s["min"][2]) / 2
        h = s["max"][1] - s["min"][1]
        print(f"{name:22s} verts={s['verts']:4d} tris={s['tris']:4d}{extra} "
              f"y {s['min'][1]:.2f}..{s['max'][1]:.2f} | capsule r={r:.3f} "
              f"h={h:.3f} cy={(s['max'][1]+s['min'][1])/2:.3f}")
    print(f"wrote 7 models to {MESH_DIR}")


if __name__ == "__main__":
    main()

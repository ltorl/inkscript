"""Construction guides: where the parts of a head, a figure or a scene go.

A small 3D head is turned and projected, so features foreshorten correctly at any angle. Every guide
can also be emitted as a layer that is ready to paste into a drawing and refine.
"""
from __future__ import annotations

import math

import numpy as np

from .errors import DrawError, choice

# ------------------------------------------------------------------------------- the head
# Units: 1 = crown to chin. x = viewer's right, y = down (0 = eye line), z = toward the viewer.
RINGS = np.array([  # y, half width, front z, back z
    (-.50, .02, -.03, -.08), (-.485, .10, .06, -.17), (-.46, .165, .125, -.245), (-.40, .245, .20, -.34), (-.30, .305, .265, -.41),
    (-.18, .330, .292, -.445), (-.05, .330, .295, -.45), (.05, .322, .295, -.415), (.12, .310, .295, -.35), (.18, .296, .295, -.23),
    (.23, .280, .292, -.11), (.29, .256, .290, -.05), (.35, .218, .287, .0), (.41, .168, .285, .07), (.465, .105, .28, .14), (.50, .045, .255, .20)])
PROFILE = [(-.42, .19), (-.30, .268), (-.18, .298), (-.09, .312), (-.03, .285), (.06, .345), (.165, .435), (.20, .40), (.215, .335), (.262, .345),
           (.285, .352), (.303, .322), (.325, .340), (.35, .335), (.385, .300), (.43, .318), (.475, .305), (.50, .255)]
EXPRESSIONS = {  # brow inner/outer rise, eye opening, lower lid, mouth corner rise, mouth opening, mouth width
    "neutral": (0, 0, 1.0, 0, 0, 0, 1.0), "happy": (.012, .012, .82, .45, .034, 0, 1.18), "laugh": (.022, .018, .45, .6, .036, .085, 1.22),
    "sad": (.034, -.016, .78, .1, -.026, 0, .92), "angry": (-.036, .022, .74, .3, -.018, 0, .95), "shout": (-.034, .024, .85, .35, -.012, .12, 1.0),
    "surprised": (.05, .046, 1.32, 0, 0, .085, .62), "afraid": (.046, .008, 1.3, 0, -.016, .045, 1.05),
    "tired": (.004, -.012, .42, 0, -.010, 0, .95), "smirk": (.0, .012, .8, .25, .018, 0, 1.05)}


def _outline3d(profile):
    ys = np.linspace(-.5, .5, 121)
    a, f, b = (np.interp(ys, RINGS[:, 0], RINGS[:, k]) for k in (1, 2, 3))
    # sqrt-like closing at crown and chin
    t = np.linspace(0, 2 * math.pi, 73)
    c, d = (f + b) / 2, (f - b) / 2
    pts = np.stack([np.outer(a, np.sin(t)), np.repeat(ys[:, None], len(t), 1), c[:, None] + np.outer(d, np.cos(t))], -1).reshape(-1, 3)
    if profile:
        p = np.array(PROFILE)
        yy = np.linspace(p[0, 0], p[-1, 0], 160)
        pts = np.concatenate([pts, np.stack([0 * yy, yy, np.interp(yy, p[:, 0], p[:, 1])], 1)])
    return pts


def face(at=(0, 0), height=400.0, yaw=0.0, pitch=0.0, roll=0.0, expression="neutral", eyes=1.0, jaw=1.0):
    """Landmarks of a head whose centre (between the eyes) is ``at``; ``height`` is crown to chin.

    yaw > 0 turns the face toward the right of the picture, pitch > 0 looks up, roll > 0 tilts clockwise.
    """
    choice(expression, EXPRESSIONS, "expression")
    if abs(yaw) > 100 or abs(pitch) > 60:
        raise DrawError("face", "yaw must be within -100..100 and pitch within -60..60")
    bi, bo, op, low, mc, mo, mw = EXPRESSIONS[expression]
    ty, tp, tr = (math.radians(v) for v in (yaw, pitch, roll))
    cy, sy, cp, sp = math.cos(ty), math.sin(ty), math.cos(tp), math.sin(tp)
    # the head turns about the neck side of its centre, so the features travel and the skull does not
    piv = np.array([0, 0.05, -.08])

    def view(p):
        p = np.array(p, float)
        p[..., 0] = np.where(p[..., 1] > .1, p[..., 0] * (1 + (jaw - 1) * np.clip((p[..., 1] - .1) / .3, 0, 1)), p[..., 0])
        q = p - piv
        x, y, z = q[..., 0], q[..., 1], q[..., 2]
        x, z = x * cy + z * sy, -x * sy + z * cy
        y, z = y * cp - z * sp, y * sp + z * cp
        return np.stack([x, y, z], -1) + piv

    def put(q):
        x, y = q[..., 0], q[..., 1]
        c, s = math.cos(tr), math.sin(tr)
        return np.round(np.stack([at[0] + height * (x * c - y * s), at[1] + height * (x * s + y * c)], -1), 1).tolist()

    def P(*pts):
        return put(view(np.array(pts)))
    side, broad = abs(yaw) >= 40, abs(yaw) >= 58
    near = -1 if yaw > 0 else 1  # the side of the head that faces us
    v = view(_outline3d(side))
    lo, hi = v[:, 1].min(), v[:, 1].max()
    # silhouette: the extreme x on either side of each height, sampled where shape changes matter
    cuts = lo + (hi - lo) * np.array([.05, .16, .30, .44, .54, .64, .74, .83, .91, .97])
    front_cuts = cuts if not side else lo + (hi - lo) * np.array([.05, .16, .28, .41, .465, .55, .655, .70, .725, .77, .80, .825, .85, .88, .925, .97])
    right, left = [], []
    for cs, out, sgn in ((front_cuts if yaw >= 0 else cuts, right, 1), (front_cuts if yaw < 0 else cuts, left, -1)):
        for c in cs:
            b = v[np.abs(v[:, 1] - c) < (hi - lo) * .012]
            out.append((sgn * (sgn * b[:, 0]).max(), c, 0))
    rows = np.linspace(lo, hi, 80)
    edge = [np.array([(sg * v[np.abs(v[:, 1] - c) < (hi - lo) * .012][:, 0]).max() * sg for c in rows]) for sg in (-1, 1)]

    def F(*pts, trim=False):
        """Like P, but features never slide past the contour of the far cheek. ``trim`` ends the curve there."""
        q = view(np.array(pts))
        a, b = (np.interp(q[..., 1], rows, e) for e in edge)
        x = np.clip(q[..., 0], a + .014, b - .014)
        over = np.flatnonzero(np.abs(x - q[..., 0]) > 1e-9)
        q[..., 0] = x
        if trim and len(over):
            if over[0] == 0:  # the inner end is hidden (profile): start where the curve comes into view
                n = next((i for i in range(len(q)) if i not in over), len(q) - 1)
                q = q[min(max(n - 1, 0), len(q) - 2):]
            else:
                q = q[:max(int(over[0]) + 1, 2)]
        return put(q)
    top = v[v[:, 1] < lo + .004]
    bot = v[v[:, 1] > hi - .012]
    crown, chin = (float(top[:, 0].mean()), lo, 0), (float(bot[:, 0].mean()), hi, 0)
    out = {"center": put(np.array([0, 0, 0.0])), "crown": put(np.array(crown)), "chin": put(np.array(chin)),
           "outline": put(np.array([crown, *right, chin, *left[::-1]])),
           "face_line": put(np.array([right[3], *right[4:], chin, *left[::-1][:-4], left[3]])),
           "hairline": P((-.27, -.13, .13), (-.21, -.28, .20), (0, -.335, .262), (.21, -.28, .20), (.27, -.13, .13)),
           "brow_line": P((-.3, -.09, .13), (0, -.09, .31), (.3, -.09, .13)), "eye_line": P((-.3, 0, .12), (0, 0, .295), (.3, 0, .12)),
           "nose_line": P((-.28, .2, .1), (0, .205, .31), (.28, .2, .1)), "center_line": P((0, -.42, .19), (0, -.18, .298), (0, 0, .29), (0, .17, .43), (0, .215, .335), (0, .3, .335), (0, .5, .255))}
    vis = lambda x: view(np.array([x, 0, .24]))[2] > -.02 and (abs(yaw) < 48 or x * near > 0)  # noqa: E731
    for s, tag in ((-1, "left"), (1, "right")):  # as seen in the picture
        e = {"visible": bool(vis(s * .135))}
        E = eyes
        w = lambda x: s * (.135 + (x - .135) * E)  # noqa: E731
        e["upper_lid"] = F((w(.066), .010, .258), (w(.098), .004 - .036 * op * E, .284), (w(.150), .002 - .038 * op * E, .272), (w(.205), -.002, .212), trim=True)
        e["lower_lid"] = F((w(.066), .010, .258), (w(.125), .012 + (.024 - .030 * low) * op * E, .276), (w(.178), .010 + (.018 - .022 * low) * op * E, .25), (w(.205), -.002, .212), trim=True)
        c = view(np.array([s * .135, -.004, .277]))
        c[0] = np.clip(c[0], np.interp(c[1], rows, edge[0]) + .03, np.interp(c[1], rows, edge[1]) - .03)
        fore = max(.25, math.cos(ty + s * .28))
        e["iris"] = {"center": put(c), "radius": [round(height * .036 * E * fore, 1), round(height * .036 * E, 1)]}
        dy = -bi, -(bi + bo) / 2, -bo
        e["brow"] = F((s * .058, -.093 + dy[0], .298), (s * .125, -.112 + dy[1], .29), (s * .178, -.115 + dy[2], .262), (s * .232, -.082 + dy[2], .19), trim=True)
        out[f"{tag}_eye"] = e
        ear = P((s * .318, -.02, .0), (s * .350, -.07, -.05), (s * .378, -.045, -.125), (s * .372, .04, -.135), (s * .345, .12, -.075), (s * .320, .17, -.02), (s * .308, .12, .005))
        t = view(np.array([s * .36, .03, -.07]))
        row = v[np.abs(v[:, 1] - t[1]) < .02]
        hidden = (s * row[:, 0]).max() > s * t[0] - .012 and s != near
        out[f"{tag}_ear"] = {"visible": not hidden, "in_front": abs(yaw) > 14 and s == near, "points": ear}
    n = -near if abs(yaw) >= 12 else 0
    wing = near * .058
    if n:
        out["nose"] = {"bridge": P((n * .012, -.035, .287), (n * .010, .06, .345), (n * .006, .15, .425), (0, .183, .428)),
                       "base": P((0, .183, .428), (near * .012, .208, .375), (near * .034, .212, .325)),
                       "wing": P((wing * .9, .148, .325), (wing * 1.12, .178, .305), (wing * .95, .205, .298))}
    else:
        out["nose"] = {"bridge": P((near * .022, .04, .325), (near * .018, .10, .37)), "base": P((-.030, .205, .335), (0, .216, .375), (.030, .205, .335)),
                       "wing": P((wing, .155, .315), (wing * 1.13, .183, .30), (wing * .9, .206, .305))}
    out["nose"]["tip"] = P((0, .17, .43))[0]
    if broad:  # the contour already draws the bridge
        out["nose"]["bridge"] = None
    W, sm = .098 * mw, (expression == "smirk")
    cl, cr = -.0 - mc * (0 if sm and near > 0 else 1), -mc * (0 if sm and near < 0 else 1)
    line = [(-W, .298 + cl, .262), (-W * .5, .302 + cl * .15, .318), (0, .300, .332), (W * .5, .302 + cr * .15, .318), (W, .298 + cr, .262)]
    upper = [(-W * .8, .290 + cl * .8, .285), (-.022, .274, .345), (0, .280, .350), (.022, .274, .345), (W * .8, .290 + cr * .8, .285)]
    lower = [(-.040, .348 + mo, .312), (0, .355 + mo, .328), (.040, .348 + mo, .312)]
    over = [(-W, .298 + cl, .262), (-W * .45, .288, .325), (0, .287, .337), (W * .45, .288, .325), (W, .298 + cr, .262)]
    under = [(W * .72, .305 + mo * .75, .295), (0, .306 + mo, .325), (-W * .72, .305 + mo * .75, .295)]
    if broad:  # only the near half of the mouth can be seen
        line, over, under = ([q for q in v3 if q[0] * near >= 0] for v3 in (line, over, under))
    elif side:
        over, under = ([q for q in v3 if q[0] * near >= -W * .5] for v3 in (over, under))
    m = {"line": F(*line), "upper_lip": F(*upper), "lower_lip": None if broad else F(*lower)}
    if mo:
        pts = F(*over, *under)
        far = min(q[0] * near for q in over)
        sharp = [abs(abs(q[0]) - W) < 1e-9 or (side and abs(q[0] * near - far) < 1e-9) for q in over + under]
        m["opening"] = [{"at": q, "corner": True} if c else q for q, c in zip(pts, sharp)]
    m["corners"] = [m["line"][0], m["line"][-1]]
    out["mouth"] = m
    nt, nb = view(np.array([0, .30, -.13])), np.array([0, .74, -.16])
    neck = lambda sg: put(np.array([nt + [sg * .185, 0, 0], (nt + nb) / 2 + [sg * .168, .02, 0], nb + [sg * .20, 0, 0]]))  # noqa: E731
    out["neck"] = {"left": neck(-1), "right": neck(1)}
    out["head_height"] = height
    return out


def face_layer(f, name="face"):
    """The landmarks as a layer: a plain but correct face, to be restyled and given hair."""
    h = f["head_height"]
    t = lambda k: round(h * k, 1)  # noqa: E731
    nk = f["neck"]
    parts = [{"name": "neck", "lines": [{"id": "neck_l", "points": nk["left"], "thickness": t(.009)}, {"id": "neck_r", "points": nk["right"], "thickness": t(.009)}],
              "colors": [{"inside": ["neck_l", "neck_r"], "fill": "skin_shade"}]}]
    ears = [(f[f"{s}_ear"], f"ear_{s[0]}") for s in ("left", "right") if f[f"{s}_ear"]["visible"]]

    def ear(front):
        es = [(e["points"], i) for e, i in ears if e["in_front"] == front]
        if es:
            lines = [{"id": i, "points": p, "thickness": t(.009)} for p, i in es]
            inner = [{"points": [(np.array(p[k]) * .62 + np.mean(p, 0) * .38).round(1).tolist() for k in (1, 2, 3, 4)], "thickness": [t(.002), t(.006), t(.002)]} for p, _ in es]
            parts.append({"name": "ear_near" if front else "ears", "lines": lines + inner, "colors": [{"inside": i, "fill": "skin"} for _, i in es]})
    ear(False)
    parts.append({"name": "head", "lines": [{"id": "head", "points": f["outline"], "closed": True, "thickness": t(.011)}],
                  "colors": [{"id": "skin", "inside": "head", "fill": "skin"}]})
    ear(True)
    lines, colors = [], []
    for s in ("left", "right"):
        e = f[f"{s}_eye"]
        if not e["visible"]:
            continue
        i = s[0]
        lines += [{"id": f"lid_{i}", "points": e["upper_lid"], "thickness": [t(.006), t(.017), t(.010)], "ends": {"start": "round", "end": "taper"}},
                  {"id": f"lower_{i}", "points": e["lower_lid"], "thickness": [t(.002), t(.005), t(.004)]},
                  {"id": f"brow_{i}", "points": e["brow"], "thickness": [t(.013), t(.024), t(.006)]}]
        c, r = e["iris"]["center"], e["iris"]["radius"]
        colors += [{"id": f"white_{i}", "inside": [f"lid_{i}", f"lower_{i}"], "fill": "eye_white"},
                   {"ellipse": [*c, *r], "fill": "iris", "clip": f"white_{i}"},
                   {"ellipse": [*c, round(r[0] * .5, 1), round(r[1] * .5, 1)], "fill": "ink", "clip": f"white_{i}"},
                   {"ellipse": [round(c[0] - r[0] * .35, 1), round(c[1] - r[1] * .4, 1), round(r[0] * .26, 1), round(r[1] * .26, 1)], "fill": "#fff", "clip": f"white_{i}"}]
    n = f["nose"]
    lines += [{"id": f"nose_{k}", "points": n[k], "thickness": [t(.003), t(w), t(.003)]} for k, w in (("bridge", .007), ("base", .010), ("wing", .007)) if n[k]]
    m = f["mouth"]
    if "opening" in m:
        lines.append({"id": "mouth", "points": m["opening"], "closed": True, "thickness": t(.008)})
        colors.append({"inside": "mouth", "fill": "mouth"})
    else:
        lines.append({"id": "mouth", "points": m["line"], "thickness": [t(.004), t(.010), t(.012), t(.010), t(.004)]})
    if m["lower_lip"]:
        lines.append({"id": "lower_lip", "points": m["lower_lip"], "thickness": [0, t(.007), 0]})
    parts.append({"name": "features", "lines": lines, "colors": colors})
    return {"name": name, "palette": {"skin": "#f0c5a0", "skin_shade": "#d9a37e", "ink": "#1b1a24", "eye_white": "#fbfaf5", "iris": "#4b6b57", "mouth": "#6e2630"},
            "layers": parts}


# ------------------------------------------------------------------------------- the figure
# Directions of each limb in degrees (0 = right, 90 = down, 180 = left, -90 = up): [upper, lower].
POSES = {
    "stand": dict(view="front", torso=90, neck=-90, arm_l=[104, 98], arm_r=[76, 82], leg_l=[94, 91], leg_r=[86, 89]),
    "relaxed": dict(view="front", torso=87, neck=-86, arm_l=[108, 92], arm_r=[62, 128], leg_l=[98, 93], leg_r=[84, 92]),
    "heroic": dict(view="front", torso=90, neck=-90, arm_l=[128, 42], arm_r=[52, 138], leg_l=[104, 98], leg_r=[76, 82]),
    "walk": dict(view="side", torso=94, neck=-84, arm_l=[116, 78], arm_r=[70, 40], leg_l=[66, 84], leg_r=[106, 128]),
    "run": dict(view="side", torso=106, neck=-70, arm_l=[142, 62], arm_r=[52, -36], leg_l=[34, 98], leg_r=[124, 176]),
    "sit": dict(view="side", torso=88, neck=-88, arm_l=[74, 22], arm_r=[70, 18], leg_l=[4, 90], leg_r=[8, 96]),
    "crouch": dict(view="side", torso=122, neck=-62, arm_l=[84, 40], arm_r=[78, 52], leg_l=[2, 118], leg_r=[22, 126]),
    "point": dict(view="three_quarter", torso=93, neck=-85, arm_l=[112, 70], arm_r=[-6, -8], leg_l=[98, 96], leg_r=[80, 90]),
    "punch": dict(view="three_quarter", torso=112, neck=-66, arm_l=[150, 24], arm_r=[-4, -2], leg_l=[134, 118], leg_r=[48, 100]),
    "fall": dict(view="three_quarter", torso=52, neck=-150, arm_l=[-150, -120], arm_r=[-60, -30], leg_l=[20, 62], leg_r=[-14, 40]),
}
LIMB = {"arm": (1.35, 1.15), "leg": (1.85, 1.75)}


def figure(at=(0, 0), height=800.0, pose="stand", heads=7.5, flip=False, **limbs):
    """Joints of a standing-height ``height`` figure whose pelvis height is worked out so the lowest foot is at ``at``."""
    p = {**POSES[choice(pose, POSES, "pose")], **{k: v for k, v in limbs.items() if v is not None}}
    u = height / heads
    k = 7.5 / 7.5 * (heads - 1.0) / 6.5  # the head keeps its size; the rest scales with the head count
    d = lambda a, n: np.array([math.cos(math.radians(a)), math.sin(math.radians(a))]) * n * u  # noqa: E731
    sh, hp = {"front": (.78, .36), "three_quarter": (.52, .26), "side": (.10, .06)}[p["view"]]
    hip = np.zeros(2)
    chest = hip - d(p["torso"], 2.15 * k)
    across = d(p["torso"] - 90, 1)
    neck = chest + d(p["neck"], .32 * k)
    J = {"pelvis": hip, "chest": chest, "neck": neck, "head": neck + d(p["neck"], .48)}
    for s, tag in ((-1, "l"), (1, "r")):
        J[f"shoulder_{tag}"] = chest + across * s * sh * k ** .5 + d(p["torso"], .16)
        J[f"hip_{tag}"] = hip + across * s * hp
        for limb, root, names in (("arm", f"shoulder_{tag}", ("elbow", "wrist")), ("leg", f"hip_{tag}", ("knee", "ankle"))):
            a, b = p[f"{limb}_{tag}"]
            J[f"{names[0]}_{tag}"] = J[root] + d(a, LIMB[limb][0] * k)
            J[f"{names[1]}_{tag}"] = J[f"{names[0]}_{tag}"] + d(b, LIMB[limb][1] * k)
        a = p[f"arm_{tag}"][1]
        J[f"hand_{tag}"] = J[f"wrist_{tag}"] + d(a, .62)
        b = p[f"leg_{tag}"][1]
        fa = {"front": 90 + s * -28, "three_quarter": 40 if s > 0 else 62, "side": b - 84}[p["view"]]
        J[f"toe_{tag}"] = J[f"ankle_{tag}"] + d(fa, .30 if p["view"] == "front" else .85)
    low = max(J[f"{n}_{s}"][1] for n in ("ankle", "toe") for s in "lr") + .06 * u
    off = np.array([at[0], at[1] - low])
    out = {n: ((v * ([-1, 1] if flip else [1, 1])) + off).round(1).tolist() for n, v in J.items()}
    return {"joints": out, "head_height": round(u, 1), "view": p["view"], "pose": pose, "flip": flip}


def figure_layer(f, name="figure"):
    """A mannequin: limbs are outlined, pressure-varied strokes, so they can be restyled in place."""
    J, u = f["joints"], f["head_height"]
    t = lambda *k: [round(u * x, 1) for x in k]  # noqa: E731
    ol = {"thickness": round(max(2, u * .035), 1), "fill": "ink"}

    def limb(i, pts, w, fill):
        return {"id": i, "points": [J[p] for p in pts], "thickness": w, "fill": fill, "outline": ol, "tension": 1.4}
    far, near = ("l", "r") if f["view"] != "front" else ("l", "r")
    layers = []
    arm = lambda s: {"name": f"arm_{s}", "lines": [limb(f"hand_{s}", (f"wrist_{s}", f"hand_{s}"), t(.22, .30, .16), "skin"),  # noqa: E731
                                                   limb(f"arm_{s}", (f"shoulder_{s}", f"elbow_{s}", f"wrist_{s}"), t(.42, .36, .34, .30, .20), "top")]}
    leg = lambda s: {"name": f"leg_{s}", "lines": [limb(f"foot_{s}", (f"ankle_{s}", f"toe_{s}"), t(.26, .28, .20), "shoe"),  # noqa: E731
                                                   limb(f"leg_{s}", (f"hip_{s}", f"knee_{s}", f"ankle_{s}"), t(.66, .52, .42, .40, .26), "bottom")]}
    side = f["view"] == "side"
    layers += [arm(far)] if f["view"] != "front" else []
    layers += [leg(far), leg(near)]
    a, b = np.array(J["chest"]), np.array(J["pelvis"])
    sh = abs(np.hypot(*(np.array(J["shoulder_r"]) - J["shoulder_l"]))) / u
    w = max(sh * .92, .72)
    layers.append({"name": "neck", "lines": [limb("neck", ("chest", "head"), t(.36, .32), "skin")]})
    if side:
        torso = {"id": "torso", "points": [(a + (b - a) * k).round(1).tolist() for k in (.12, .5, 1.0)], "thickness": t(w, w * .95, w * .9), "fill": "top", "outline": ol}
        layers.append({"name": "torso", "lines": [torso]})
    else:
        down = (b - a) / max(np.hypot(*(b - a)), 1e-6)
        out = np.array([down[1], -down[0]]) * u
        at = lambda k, x: (a + (b - a) * k + out * x).round(1).tolist()  # noqa: E731
        hw = sh / 2
        pts = [at(-.04, .16), at(.02, hw * .75), at(.13, hw + .17), at(.42, hw * .93), at(.72, hw * .80), at(1.08, hw * .82)]
        pts += [at(1.13, 0)] + [at(k, x) for k, x in ((1.08, -hw * .82), (.72, -hw * .80), (.42, -hw * .93), (.13, -hw - .17), (.02, -hw * .75), (-.04, -.16))]
        layers.append({"name": "torso", "lines": [{"id": "torso", "points": pts, "closed": True, "thickness": ol["thickness"]}],
                       "colors": [{"inside": "torso", "fill": "top"}]})
    layers += [arm(near)] if f["view"] != "front" else [arm(far), arm(near)]
    hx, hy = J["head"]
    layers.append({"name": "head", "lines": [{"id": "head", "ellipse": [hx, hy, round(u * .37, 1), round(u * .49, 1)], "thickness": ol["thickness"], "fill": "ink"}],
                   "colors": [{"inside": "head", "fill": "skin"}]})
    return {"name": name, "palette": {"skin": "#f0c5a0", "ink": "#1b1a24", "top": "#5277a3", "bottom": "#3a4056", "shoe": "#2b2a33"}, "layers": layers}


# ------------------------------------------------------------------------------- perspective
def perspective(cam, size, boxes=(), points=(), people=()):
    """Horizon, vanishing points and projected coordinates for a camera."""
    r = lambda p: None if p is None else [round(float(p[0]), 1), round(float(p[1]), 1)]  # noqa: E731
    out = {"size": list(size), "horizon_y": round(cam.center[1] + cam.f * math.tan(math.radians(cam.pitch)), 1),
           "eye_height": round(float(cam.pos[1]), 3), "vanishing_points": {"x_axis": r(cam.vanishing_point([1, 0, 0])), "z_axis (depth)": r(cam.vanishing_point([0, 0, 1])),
                                                                          "y_axis (verticals)": r(cam.vanishing_point([0, 1, 0]))}}
    if boxes:
        out["boxes"] = []
        for x, y, z, w, h, d in boxes:
            c = {f"{'top' if j else 'bottom'}_{'back' if k else 'front'}_{'right' if i else 'left'}": r(cam.project([x + i * w, y + j * h, z + k * d], "box"))
                 for j in (0, 1) for k in (0, 1) for i in (0, 1)}
            out["boxes"].append({"box": [x, y, z, w, h, d], "corners": c})
    if points:
        out["points"] = [{"world": list(p), "page": r(cam.project(p, "point")), "pixels_per_unit": round(cam.scale_at(p), 2)} for p in points]
    if people:
        out["people"] = []
        for x, z, h in people:
            a, b = cam.project([x, h, z], "person"), cam.project([x, 0, z], "person")
            out["people"].append({"world": [x, z, h], "head_top": r(a), "feet": r(b), "height_px": round(float(b[1] - a[1]), 1)})
    return out

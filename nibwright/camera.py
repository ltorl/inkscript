"""A pinhole camera, so any point may be written in 3D ([x, y, z]) and lands in correct perspective.

World units are free (metres are convenient): x = right, y = up, z = away from the viewer.
"""
from __future__ import annotations

import math

import numpy as np

from .errors import DrawError, check_keys, num, nums

KEYS = {"position", "look_at", "yaw", "pitch", "roll", "fov", "horizon", "center"}
NEAR = 0.05


class Camera:
    def __init__(self, spec, size, path="camera"):
        check_keys(spec, KEYS, path)
        self.pos = np.array(nums(spec.get("position", [0, 1.6, 0]), f"{path}.position", 3))
        yaw = num(spec.get("yaw", 0), f"{path}.yaw")
        pitch = num(spec.get("pitch", 0), f"{path}.pitch")
        if "look_at" in spec:
            if "yaw" in spec or "pitch" in spec:
                raise DrawError(path, "use either look_at or yaw/pitch, not both")
            d = np.array(nums(spec["look_at"], f"{path}.look_at", 3)) - self.pos
            if np.linalg.norm(d) < 1e-9:
                raise DrawError(f"{path}.look_at", "is the same point as position")
            yaw = math.degrees(math.atan2(d[0], d[2]))
            pitch = math.degrees(math.atan2(d[1], math.hypot(d[0], d[2])))
        self.yaw, self.pitch = yaw, pitch
        y, p, r = (math.radians(v) for v in (yaw, pitch, num(spec.get("roll", 0), f"{path}.roll")))
        fwd = np.array([math.sin(y) * math.cos(p), math.sin(p), math.cos(y) * math.cos(p)])
        right = np.array([math.cos(y), 0, -math.sin(y)])
        up = np.cross(fwd, right)
        self.R = np.stack([math.cos(r) * right + math.sin(r) * up, -math.sin(r) * right + math.cos(r) * up, fwd])
        fov = num(spec.get("fov", 60), f"{path}.fov", 1, 170)
        self.f = size[0] / 2 / math.tan(math.radians(fov) / 2)
        self.center = nums(spec.get("center", [size[0] / 2, size[1] / 2]), f"{path}.center", 2)
        if "horizon" in spec:  # lens shift: moves the horizon while keeping verticals vertical
            self.center[1] = num(spec["horizon"], f"{path}.horizon") - self.f * math.tan(p)

    def view(self, p):
        return (np.asarray(p, float) - self.pos) @ self.R.T

    def _screen(self, v):
        return np.stack([self.center[0] + self.f * v[..., 0] / v[..., 2], self.center[1] - self.f * v[..., 1] / v[..., 2]], -1)

    def project(self, p, path=""):
        v = self.view(p)
        if np.any(v[..., 2] < NEAR):
            raise DrawError(path, f"3D point {np.asarray(p).tolist()} is behind the camera")
        return self._screen(v)

    def project_poly(self, pts, closed, near=False):
        """Project a straight polyline/polygon, cutting away whatever is behind the camera.
        With ``near`` also returns 1 / distance for every point."""
        v = self.view(pts)
        n = len(v)
        out = []
        for i in range(n if closed else n - 1):
            a, b = v[i], v[(i + 1) % n]
            ina, inb = a[2] >= NEAR, b[2] >= NEAR
            if ina and (closed or not out):
                out.append(a)
            if ina != inb:
                out.append(a + (b - a) * (NEAR - a[2]) / (b[2] - a[2]))
            if inb and not closed:
                out.append(b)
        if len(out) < 2:
            return (None, None) if near else None
        out = np.array(out)
        return (self._screen(out), 1 / out[:, 2]) if near else self._screen(out)

    def near(self, p):
        """1 / distance of a point, as used for line weight."""
        return 1 / max(NEAR, float(self.view(p)[2]))

    def scale_at(self, p):
        """Pixels per world unit at a point."""
        return self.f / max(NEAR, float(self.view(p)[2]))

    def vanishing_point(self, direction):
        """Where parallel lines along a world direction meet on the page (None if they stay parallel)."""
        d = self.R @ np.asarray(direction, float)
        if abs(d[2]) < 1e-6:
            return None
        return [self.center[0] + self.f * d[0] / d[2], self.center[1] - self.f * d[1] / d[2]]

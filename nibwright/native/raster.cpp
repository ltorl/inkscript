// nibwright native raster core.
//
// A small, dependency-free 2D rasteriser: exact-in-x / 16x-in-y anti-aliased polygon filling, a
// variable-width stroker, gradient and screentone paints, blend modes, blurs, and the section
// labelling that lets a colour be poured into "whatever the lines enclose".
//
// All colour buffers are premultiplied float RGBA in display (sRGB) space. Everything is exported
// through a plain C ABI and called from nibwright/native/__init__.py with ctypes.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <thread>
#include <vector>

#define NW_ABI 6

typedef double f64;
typedef float f32;

namespace {

const int SUB = 16;  // vertical sub-scanlines per pixel

template <class F>
void parallel(int64_t n, int64_t cost, F f) {
    unsigned hw = std::max(1u, std::thread::hardware_concurrency());
    unsigned nt = (unsigned)std::min<int64_t>(hw, std::max<int64_t>(1, cost / 400000));
    nt = (unsigned)std::min<int64_t>(nt, std::max<int64_t>(1, n));
    if (nt <= 1) { f((int64_t)0, n); return; }
    std::vector<std::thread> th;
    for (unsigned t = 0; t < nt; ++t)
        th.emplace_back([=] { f(n * t / nt, n * (t + 1) / nt); });
    for (auto& t : th) t.join();
}

struct Edge { f64 x0, y0, x1, y1; };
struct Cross { f32 x; int32_t dir; };

// Fill a set of directed edges. `out` is a w*h float mask (overwritten).
void fill_edges(const std::vector<Edge>& E, int rule, int ox, int oy, int w, int h, f32* out) {
    const int rows = h * SUB;
    std::vector<int32_t> count(rows + 1, 0);
    auto range = [&](const Edge& e, int& a, int& b) {
        f64 lo = std::min(e.y0, e.y1), hi = std::max(e.y0, e.y1);
        f64 fa = std::ceil((lo - oy) * SUB - 0.5), fb = std::ceil((hi - oy) * SUB - 0.5);
        a = (int)std::max(0.0, std::min((f64)rows, fa));
        b = (int)std::max(0.0, std::min((f64)rows, fb));
    };
    for (auto& e : E) {
        if (e.y0 == e.y1) continue;
        int a, b; range(e, a, b);
        for (int r = a; r < b; ++r) count[r + 1]++;
    }
    for (int r = 0; r < rows; ++r) count[r + 1] += count[r];
    std::vector<Cross> cr(count[rows]);
    std::vector<int32_t> pos(count.begin(), count.end() - 1);
    for (auto& e : E) {
        if (e.y0 == e.y1) continue;
        int a, b; range(e, a, b);
        f64 slope = (e.x1 - e.x0) / (e.y1 - e.y0);
        int32_t dir = e.y1 > e.y0 ? 1 : -1;
        for (int r = a; r < b; ++r) {
            f64 y = oy + (r + 0.5) / SUB;
            cr[pos[r]++] = Cross{(f32)(e.x0 + (y - e.y0) * slope - ox), dir};
        }
    }
    parallel(h, (int64_t)cr.size() * 12 + (int64_t)w * h, [&](int64_t y0, int64_t y1) {
        std::vector<f32> part(w + 2), diff(w + 2);
        for (int64_t y = y0; y < y1; ++y) {
            f32* o = out + y * w;
            if (count[y * SUB] == count[(y + 1) * SUB]) { std::memset(o, 0, sizeof(f32) * w); continue; }
            std::fill(part.begin(), part.end(), 0.f);
            std::fill(diff.begin(), diff.end(), 0.f);
            for (int s = 0; s < SUB; ++s) {
                int r = (int)y * SUB + s;
                Cross* b = cr.data() + count[r]; Cross* e = cr.data() + count[r + 1];
                if (e - b < 2) continue;
                std::sort(b, e, [](const Cross& p, const Cross& q) { return p.x < q.x; });
                int wind = 0; f32 start = 0;
                for (Cross* c = b; c < e; ++c) {
                    bool was = rule ? (wind & 1) : (wind != 0);
                    wind += rule ? 1 : c->dir;
                    bool is = rule ? (wind & 1) : (wind != 0);
                    if (!was && is) start = c->x;
                    else if (was && !is) {
                        f32 a = std::max(0.f, start), z = std::min((f32)w, c->x);
                        if (z <= a) continue;
                        int ia = (int)a, iz = (int)z;
                        if (ia == iz) part[ia] += z - a;
                        else {
                            part[ia] += ia + 1 - a;
                            diff[ia + 1] += 1; diff[iz] -= 1;
                            part[iz] += z - iz;
                        }
                    }
                }
            }
            f32 run = 0;
            for (int x = 0; x < w; ++x) {
                run += diff[x];
                f32 v = (run + part[x]) * (1.f / SUB);
                o[x] = v > 0.9999f ? 1.f : (v < 0 ? 0.f : v);
            }
        }
    });
}

// Append a convex polygon with consistent (positive) orientation, so overlapping pieces union
// correctly under the non-zero rule.
void add_convex(std::vector<Edge>& E, const f64* p, int n) {
    f64 a = 0;
    for (int i = 0; i < n; ++i) {
        int j = (i + 1) % n;
        a += p[2 * i] * p[2 * j + 1] - p[2 * j] * p[2 * i + 1];
    }
    if (std::fabs(a) < 1e-12) return;
    for (int i = 0; i < n; ++i) {
        int j = (i + 1) % n;
        if (a > 0) E.push_back({p[2 * i], p[2 * i + 1], p[2 * j], p[2 * j + 1]});
        else E.push_back({p[2 * j], p[2 * j + 1], p[2 * i], p[2 * i + 1]});
    }
}

int arc_steps(f64 r, f64 angle) {
    f64 step = 2 * std::acos(std::max(0.0, 1 - 0.06 / std::max(r, 0.07)));
    return std::max(2, std::min(256, (int)std::ceil(std::fabs(angle) / std::max(step, 0.02))));
}

void add_disc(std::vector<Edge>& E, f64 x, f64 y, f64 r) {
    if (r <= 1e-6) return;
    int n = std::max(8, arc_steps(r, 2 * M_PI));
    std::vector<f64> p(2 * n);
    for (int i = 0; i < n; ++i) {
        f64 a = 2 * M_PI * i / n;
        p[2 * i] = x + r * std::cos(a); p[2 * i + 1] = y + r * std::sin(a);
    }
    add_convex(E, p.data(), n);
}

// join: 0 round, 1 miter, 2 bevel
void add_join(std::vector<Edge>& E, f64 x, f64 y, f64 r, f64 ux, f64 uy, f64 vx, f64 vy, int join, f64 miter) {
    f64 cr = ux * vy - uy * vx, dt = ux * vx + uy * vy;
    f64 ang = std::atan2(cr, dt);
    if (std::fabs(ang) < 1e-4 || r <= 1e-6) return;
    f64 s = ang > 0 ? -1 : 1;  // outer side
    f64 ax = -uy * s * r * -1, ay = ux * s * r * -1;
    f64 bx = -vy * s * r * -1, by = vx * s * r * -1;
    ax = -ax; ay = -ay; bx = -bx; by = -by;
    bool sharp = std::fabs(ang) > 0.35;
    if (join == 1 && sharp) {
        f64 c = std::cos(ang / 2);
        if (c > 1e-3 && 1 / c <= miter) {
            f64 mx = ax + bx, my = ay + by, l = std::hypot(mx, my);
            f64 k = r / c / l;
            f64 p[8] = {x, y, x + ax, y + ay, x + mx * k, y + my * k, x + bx, y + by};
            add_convex(E, p, 4);
            return;
        }
    }
    if ((join == 2 || join == 1) && sharp) {
        f64 p[6] = {x, y, x + ax, y + ay, x + bx, y + by};
        add_convex(E, p, 3);
        return;
    }
    if (std::fabs(ang) > 3.0) { add_disc(E, x, y, r); return; }
    int n = r * (1 - std::cos(ang / 2)) < 0.05 ? 1 : arc_steps(r, ang);
    std::vector<f64> p; p.reserve(2 * (n + 2));
    p.push_back(x); p.push_back(y);
    f64 a0 = std::atan2(ay, ax);
    for (int i = 0; i <= n; ++i) {
        f64 a = a0 + ang * i / n;
        p.push_back(x + r * std::cos(a)); p.push_back(y + r * std::sin(a));
    }
    add_convex(E, p.data(), n + 2);
}

// caps: 0 flat, 1 round, 2 block
void add_cap(std::vector<Edge>& E, f64 x, f64 y, f64 r, f64 dx, f64 dy, int cap) {
    if (cap == 1) add_disc(E, x, y, r);
    else if (cap == 2) {
        f64 nx = -dy * r, ny = dx * r, ex = dx * r, ey = dy * r;
        f64 p[8] = {x + nx, y + ny, x + nx + ex, y + ny + ey, x - nx + ex, y - ny + ey, x - nx, y - ny};
        add_convex(E, p, 4);
    }
}

void box_h(const f32* src, f32* dst, int w, int h, int ch, f32 r, int edge) {
    // Extended (fractional radius) box filter along x. edge: 0 = zero outside, 1 = clamp.
    int ri = (int)r; f32 fr = r - ri; f32 norm = 1.f / (2 * r + 1);
    parallel(h, (int64_t)w * h * ch * 3, [&](int64_t y0, int64_t y1) {
        for (int64_t y = y0; y < y1; ++y)
            for (int c = 0; c < ch; ++c) {
                const f32* s = src + y * w * ch + c; f32* d = dst + y * w * ch + c;
                auto at = [&](int x) -> f32 {
                    if (x < 0) return edge ? s[0] : 0.f;
                    if (x >= w) return edge ? s[(w - 1) * ch] : 0.f;
                    return s[x * ch];
                };
                f64 acc = 0;
                for (int x = -ri; x <= ri; ++x) acc += at(x);
                for (int x = 0; x < w; ++x) {
                    d[x * ch] = (f32)((acc + fr * (at(x - ri - 1) + at(x + ri + 1))) * norm);
                    acc += (f64)at(x + ri + 1) - at(x - ri);
                }
            }
    });
}

void gauss_h(const f32* src, f32* dst, int w, int h, int ch, f32 sigma, int edge) {
    int r = std::max(1, (int)std::ceil(3 * sigma));
    std::vector<f32> k(2 * r + 1); f32 sum = 0;
    for (int i = -r; i <= r; ++i) sum += k[i + r] = std::exp(-0.5f * i * i / (sigma * sigma));
    for (auto& v : k) v /= sum;
    parallel(h, (int64_t)w * h * ch * r, [&](int64_t y0, int64_t y1) {
        for (int64_t y = y0; y < y1; ++y)
            for (int x = 0; x < w; ++x)
                for (int c = 0; c < ch; ++c) {
                    const f32* s = src + y * w * ch + c; f32 a = 0;
                    for (int i = -r; i <= r; ++i) {
                        int q = x + i;
                        if (q < 0 || q >= w) { if (!edge) continue; q = q < 0 ? 0 : w - 1; }
                        a += k[i + r] * s[q * ch];
                    }
                    dst[(y * w + x) * ch + c] = a;
                }
    });
}

void transpose(const f32* s, f32* d, int w, int h, int ch) {
    const int B = 32;
    parallel((h + B - 1) / B, (int64_t)w * h * ch, [&](int64_t b0, int64_t b1) {
        for (int64_t by = b0 * B; by < std::min<int64_t>(h, b1 * B); by += B)
            for (int bx = 0; bx < w; bx += B)
                for (int64_t y = by; y < std::min<int64_t>(h, by + B); ++y)
                    for (int x = bx; x < std::min(w, bx + B); ++x)
                        for (int c = 0; c < ch; ++c) d[((int64_t)x * h + y) * ch + c] = s[(y * w + x) * ch + c];
    });
}

inline uint32_t hash2(int32_t x, int32_t y, uint32_t s) {
    uint32_t h = (uint32_t)x * 374761393u + (uint32_t)y * 668265263u + s * 2246822519u;
    h = (h ^ (h >> 13)) * 1274126177u;
    return h ^ (h >> 16);
}
inline f32 rnd2(int32_t x, int32_t y, uint32_t s) { return (hash2(x, y, s) & 0xffffff) / 16777216.f; }
f32 vnoise(f32 x, f32 y, uint32_t s) {
    f32 fx = std::floor(x), fy = std::floor(y); int ix = (int)fx, iy = (int)fy;
    f32 u = x - fx, v = y - fy;
    u = u * u * u * (u * (u * 6 - 15) + 10); v = v * v * v * (v * (v * 6 - 15) + 10);
    f32 a = rnd2(ix, iy, s), b = rnd2(ix + 1, iy, s), c = rnd2(ix, iy + 1, s), d = rnd2(ix + 1, iy + 1, s);
    return (a + (b - a) * u) * (1 - v) + (c + (d - c) * u) * v;
}
f32 fbm(f32 x, f32 y, uint32_t s, int oct) {
    f32 a = 0.5f, t = 0, n = 0;
    for (int i = 0; i < oct; ++i) { t += a * vnoise(x, y, s + i * 101); n += a; a *= 0.5f; x = x * 2 + 17.3f; y = y * 2 + 9.1f; }
    return t / n;
}

inline f32 clamp01(f32 v) { return v < 0 ? 0 : (v > 1 ? 1 : v); }

// blend modes; cb = backdrop, cs = source, both un-premultiplied
inline f32 blend1(int m, f32 cb, f32 cs) {
    switch (m) {
        case 1: return cb * cs;                                            // multiply
        case 2: return cb + cs - cb * cs;                                  // screen
        case 3: return cb < 0.5f ? 2 * cb * cs : 1 - 2 * (1 - cb) * (1 - cs);  // overlay
        case 4: return std::min(1.f, cb + cs);                             // add
        case 5: return std::min(cb, cs);                                   // darken
        case 6: return std::max(cb, cs);                                   // lighten
        case 7: {                                                          // soft_light
            if (cs <= 0.5f) return cb - (1 - 2 * cs) * cb * (1 - cb);
            f32 d = cb <= 0.25f ? ((16 * cb - 12) * cb + 4) * cb : std::sqrt(cb);
            return cb + (2 * cs - 1) * (d - cb);
        }
        case 8: return cs >= 1 ? 1.f : std::min(1.f, cb / (1 - cs));       // dodge
        case 9: return cs <= 0 ? 0.f : 1 - std::min(1.f, (1 - cb) / cs);   // burn
        default: return cs;
    }
}

inline void over(f32* d, const f32* c, f32 a, int mode) {  // c un-premultiplied rgb, a coverage*alpha
    if (a <= 0) return;
    if (mode == 0) {
        f32 k = 1 - a;
        d[0] = d[0] * k + c[0] * a; d[1] = d[1] * k + c[1] * a; d[2] = d[2] * k + c[2] * a; d[3] = d[3] * k + a;
        return;
    }
    if (mode == 10) {  // erase
        f32 k = 1 - a;
        d[0] *= k; d[1] *= k; d[2] *= k; d[3] *= k;
        return;
    }
    f32 ab = d[3];
    for (int i = 0; i < 3; ++i) {
        f32 cb = ab > 1e-6f ? std::min(1.f, d[i] / ab) : 0;
        d[i] = c[i] * a * (1 - ab) + d[i] * (1 - a) + a * ab * blend1(mode, cb, c[i]);
    }
    d[3] = a + ab * (1 - a);
}

// ---- section labelling
struct Region {
    int64_t area = 0; int x0 = 1 << 30, y0 = 1 << 30, x1 = -1, y1 = -1; bool edge = false;
    void add(int x, int y, int w, int h) {
        area++; x0 = std::min(x0, x); y0 = std::min(y0, y); x1 = std::max(x1, x); y1 = std::max(y1, y);
        if (x == 0 || y == 0 || x == w - 1 || y == h - 1) edge = true;
    }
};
thread_local std::vector<Region> g_regions;

// Grow the set pixels of a 0/1 map by r pixels in a square.
void dilate(const uint8_t* s, uint8_t* d, int w, int h, int r) {
    std::vector<uint8_t> t((size_t)w * h);
    parallel(h, (int64_t)w * h * 2, [&](int64_t a, int64_t b) {
        for (int64_t y = a; y < b; ++y) {
            const uint8_t* p = s + y * w; uint8_t* q = t.data() + y * w;
            std::memcpy(q, p, w);
            for (int k = 1; k <= std::min(r, w - 1); ++k) {
                for (int x = 0; x < w - k; ++x) q[x] |= p[x + k];
                for (int x = k; x < w; ++x) q[x] |= p[x - k];
            }
        }
    });
    parallel(h, (int64_t)w * h * 2, [&](int64_t a, int64_t b) {
        for (int64_t y = a; y < b; ++y) {
            uint8_t* q = d + y * w;
            std::memcpy(q, t.data() + y * w, w);
            for (int64_t v = std::max<int64_t>(0, y - r); v <= std::min<int64_t>(h - 1, y + r); ++v) {
                const uint8_t* p = t.data() + v * w;
                for (int x = 0; x < w; ++x) q[x] |= p[x];
            }
        }
    });
}

struct Run { int x0, x1; int32_t id; };

// 4-connected labels of the zero pixels of M, written into L (other pixels of L are left alone).
void label_runs(const uint8_t* M, int w, int h, int32_t* L, std::vector<Region>& out) {
    std::vector<std::vector<Run>> rows(h);
    parallel(h, (int64_t)w * h, [&](int64_t a, int64_t b) {
        for (int64_t y = a; y < b; ++y) {
            const uint8_t* p = M + y * w; int x = 0;
            while (x < w) {
                const void* z = std::memchr(p + x, 0, w - x);
                if (!z) break;
                int s = (int)((const uint8_t*)z - p), e = s;
                for (uint64_t v; e + 8 <= w && (std::memcpy(&v, p + e, 8), v == 0); e += 8) {}
                while (e < w && !p[e]) ++e;
                rows[y].push_back({s, e, 0});
                x = e;
            }
        }
    });
    std::vector<int32_t> up;
    auto root = [&](int32_t i) { while (up[i] != i) { up[i] = up[up[i]]; i = up[i]; } return i; };
    for (int y = 0; y < h; ++y) {
        size_t j = 0;
        for (Run& r : rows[y]) {
            r.id = (int32_t)up.size(); up.push_back(r.id);
            if (!y) continue;
            auto& q = rows[y - 1];
            while (j < q.size() && q[j].x1 <= r.x0) ++j;
            for (size_t k = j; k < q.size() && q[k].x0 < r.x1; ++k) {
                int32_t a = root(q[k].id), b = root(r.id);
                if (a != b) up[std::max(a, b)] = std::min(a, b);
            }
        }
    }
    std::vector<int32_t> name(up.size(), 0);
    for (int y = 0; y < h; ++y) for (Run& r : rows[y]) {
        int32_t t = root(r.id);
        if (!name[t]) { out.emplace_back(); name[t] = (int32_t)out.size(); }
        r.id = name[t];
        Region& g = out[r.id - 1];
        g.area += r.x1 - r.x0; g.x0 = std::min(g.x0, r.x0); g.x1 = std::max(g.x1, r.x1 - 1); g.y0 = std::min(g.y0, y); g.y1 = y;
        if (r.x0 == 0 || r.x1 == w || y == 0 || y == h - 1) g.edge = true;
    }
    parallel(h, (int64_t)w * h * 2, [&](int64_t a, int64_t b) {
        for (int64_t y = a; y < b; ++y) for (const Run& r : rows[y]) std::fill(L + y * w + r.x0, L + y * w + r.x1, r.id);
    });
}

}  // namespace

extern "C" {

struct NwPaint {
    int32_t type;       // 0 solid, 1 linear, 2 radial, 3 halftone, 4 hatch, 5 crosshatch, 6 noise
    int32_t shade;      // for patterns: how the density varies: 0 constant, 1 linear, 2 radial
    int32_t spread;     // 0 pad, 1 repeat, 2 mirror
    int32_t seed;
    f32 color[4];       // solid colour / pattern ink
    f32 color2[4];      // pattern ground
    f64 inv[6];         // pixel -> local affine
    f64 g[6];           // linear: x0,y0,ux,uy (t = dot(p-p0,u)); radial: cx,cy + inverse 2x2
    f64 size, angle;    // pattern cell size (local units) and angle (radians)
    f64 d0, d1;         // pattern density at t = 0 and 1
    f64 px;             // pixels per local unit
    f64 contrast;       // noise contrast
};

int nw_abi() { return NW_ABI; }
int nw_paint_size() { return (int)sizeof(NwPaint); }

void nw_fill(const f64* e, int64_t n, int rule, int ox, int oy, int w, int h, f32* out) {
    std::vector<Edge> E(n);
    std::memcpy(E.data(), e, sizeof(Edge) * n);
    fill_edges(E, rule, ox, oy, w, h, out);
}

// Stroke polylines with per-vertex widths. `off` holds np+1 vertex offsets. caps: np*2.
// `extra` are additional convex polygons (custom ends): offsets xoff (nx+1), coordinates xp.
void nw_stroke(const f64* p, const f64* wd, const int64_t* off, int np, const int32_t* closed, const int32_t* caps,
               int join, f64 miter, const f64* xp, const int64_t* xoff, int nx,
               int ox, int oy, int w, int h, f32* out) {
    std::vector<Edge> E;
    E.reserve(off[np] * 10 + 64);
    for (int k = 0; k < np; ++k) {
        std::vector<int64_t> id;
        for (int64_t i = off[k]; i < off[k + 1]; ++i)
            if (id.empty() || std::hypot(p[2 * i] - p[2 * id.back()], p[2 * i + 1] - p[2 * id.back() + 1]) > 1e-6) id.push_back(i);
        int n = (int)id.size();
        if (n == 0) continue;
        if (closed[k] && n > 2 && std::hypot(p[2 * id[0]] - p[2 * id[n - 1]], p[2 * id[0] + 1] - p[2 * id[n - 1] + 1]) <= 1e-6) n--;
        if (n == 1) {
            if (caps[2 * k] == 1) add_disc(E, p[2 * id[0]], p[2 * id[0] + 1], wd[id[0]] / 2);
            continue;
        }
        int ns = closed[k] ? n : n - 1;
        std::vector<f64> dx(ns), dy(ns);
        for (int s = 0; s < ns; ++s) {
            int64_t a = id[s], b = id[(s + 1) % n];
            f64 x = p[2 * b] - p[2 * a], y = p[2 * b + 1] - p[2 * a + 1], l = std::hypot(x, y);
            dx[s] = x / l; dy[s] = y / l;
            f64 ra = wd[a] / 2, rb = wd[b] / 2;
            f64 q[8] = {p[2 * a] - dy[s] * ra, p[2 * a + 1] + dx[s] * ra, p[2 * b] - dy[s] * rb, p[2 * b + 1] + dx[s] * rb,
                        p[2 * b] + dy[s] * rb, p[2 * b + 1] - dx[s] * rb, p[2 * a] + dy[s] * ra, p[2 * a + 1] - dx[s] * ra};
            add_convex(E, q, 4);
        }
        for (int s = closed[k] ? 0 : 1; s < ns; ++s) {
            int q = (s - 1 + ns) % ns; int64_t v = id[s];
            add_join(E, p[2 * v], p[2 * v + 1], wd[v] / 2, dx[q], dy[q], dx[s], dy[s], join, miter);
        }
        if (!closed[k]) {
            add_cap(E, p[2 * id[0]], p[2 * id[0] + 1], wd[id[0]] / 2, -dx[0], -dy[0], caps[2 * k]);
            add_cap(E, p[2 * id[n - 1]], p[2 * id[n - 1] + 1], wd[id[n - 1]] / 2, dx[ns - 1], dy[ns - 1], caps[2 * k + 1]);
        }
    }
    for (int i = 0; i < nx; ++i) add_convex(E, xp + 2 * xoff[i], (int)(xoff[i + 1] - xoff[i]));
    fill_edges(E, 0, ox, oy, w, h, out);
}

// Gaussian blur in place. edge: 0 fades to nothing outside the buffer, 1 repeats the border.
void nw_blur(f32* d, int w, int h, int ch, f32 sigma, int edge) {
    if (sigma < 0.05f || w < 1 || h < 1) return;
    std::vector<f32> a((size_t)w * h * ch), b((size_t)w * h * ch);
    auto pass = [&](f32* s, f32* t, int pw, int ph) {  // blurred result ends in s
        if (sigma < 2.5f) { gauss_h(s, t, pw, ph, ch, sigma, edge); std::memcpy(s, t, sizeof(f32) * pw * ph * ch); return; }
        f32 r = (f32)((std::sqrt(4.0 * sigma * sigma + 1) - 1) / 2);  // three boxes of variance sigma^2/3
        box_h(s, t, pw, ph, ch, r, edge); box_h(t, s, pw, ph, ch, r, edge); box_h(s, t, pw, ph, ch, r, edge);
        std::memcpy(s, t, sizeof(f32) * pw * ph * ch);
    };
    pass(d, a.data(), w, h);
    transpose(d, a.data(), w, h, ch);
    pass(a.data(), b.data(), h, w);
    transpose(a.data(), d, h, w, ch);
}

// Paint a mask onto a premultiplied RGBA buffer of size W*H.
void nw_paint(f32* dst, int W, int H, const f32* mask, int ox, int oy, int w, int h,
              const NwPaint* P, const f32* lut, int nlut, f32 opacity, int mode) {
    int x0 = std::max(0, ox), x1 = std::min(W, ox + w), y0 = std::max(0, oy), y1 = std::min(H, oy + h);
    if (x1 <= x0 || y1 <= y0) return;
    const f64 ca = std::cos(P->angle), sa = std::sin(P->angle);
    parallel(y1 - y0, (int64_t)(x1 - x0) * (y1 - y0) * (P->type ? 8 : 2), [&](int64_t a, int64_t b) {
        for (int64_t yy = y0 + a; yy < y0 + b; ++yy) {
            const f32* m = mask + (yy - oy) * w - ox;
            f32* d = dst + yy * W * 4;
            for (int x = x0; x < x1; ++x) {
                f32 cov = m[x];
                if (cov <= 0) continue;
                if (P->type == 0) { over(d + 4 * x, P->color, cov * P->color[3] * opacity, mode); continue; }
                f64 px = x + 0.5, py = yy + 0.5;
                f64 lx = P->inv[0] * px + P->inv[2] * py + P->inv[4], ly = P->inv[1] * px + P->inv[3] * py + P->inv[5];
                auto ramp = [&](int kind, f64 qx, f64 qy) -> f64 {
                    f64 t = 0;
                    if (kind == 1) t = (qx - P->g[0]) * P->g[2] + (qy - P->g[1]) * P->g[3];
                    else if (kind == 2) {
                        f64 ex = qx - P->g[0], ey = qy - P->g[1];
                        t = std::hypot(ex * P->g[2] + ey * P->g[3], ex * P->g[4] + ey * P->g[5]);
                    }
                    if (P->spread == 1) t -= std::floor(t);
                    else if (P->spread == 2) { t = std::fabs(t); t -= 2 * std::floor(t / 2); if (t > 1) t = 2 - t; }
                    return t < 0 ? 0 : (t > 1 ? 1 : t);
                };
                f32 c[4];
                if (P->type <= 2) {
                    f64 t = ramp(P->type, lx, ly) * (nlut - 1);
                    int i = (int)t; if (i > nlut - 2) i = nlut - 2;
                    f32 f = (f32)(t - i); const f32* q = lut + 4 * i;
                    for (int k = 0; k < 4; ++k) c[k] = q[k] + (q[k + 4] - q[k]) * f;
                    if (c[3] > 1e-6f) { c[0] /= c[3]; c[1] /= c[3]; c[2] /= c[3]; }
                } else {
                    f32 ink = 0;
                    if (P->type == 6) {
                        f32 v = fbm((f32)(lx / P->size), (f32)(ly / P->size), (uint32_t)P->seed, 5);
                        ink = clamp01((v - 0.5f) * (f32)P->contrast * 2 + (f32)(P->d0 + (P->d1 - P->d0) * ramp(P->shade, lx, ly)));
                    } else {
                        f64 u = lx * ca + ly * sa, v = -lx * sa + ly * ca, s = P->size;
                        if (P->type == 3) {
                            f64 cu = (std::floor(u / s) + 0.5) * s, cv = (std::floor(v / s) + 0.5) * s;
                            f64 den = P->d0 + (P->d1 - P->d0) * ramp(P->shade, cu * ca - cv * sa, cu * sa + cv * ca);
                            f64 r = den <= 0 ? -1 : (den < 0.7 ? s * std::sqrt(den / M_PI) : s * (0.472 + (den - 0.7) / 0.3 * 0.2352));
                            ink = clamp01((f32)((r - std::hypot(u - cu, v - cv)) * P->px + 0.5));
                        } else {
                            f64 den = P->d0 + (P->d1 - P->d0) * ramp(P->shade, lx, ly);
                            auto bar = [&](f64 q, f64 dd) -> f32 {
                                f64 c0 = (std::floor(q / s) + 0.5) * s;
                                return dd <= 0 ? 0.f : clamp01((f32)((dd * s / 2 - std::fabs(q - c0)) * P->px + 0.5));
                            };
                            ink = bar(v, den);
                            if (P->type == 5) ink = std::max(ink, bar(u, den));
                        }
                    }
                    f32 a1 = P->color[3] * ink, a2 = P->color2[3] * (1 - ink);
                    c[3] = a1 + a2;
                    for (int k = 0; k < 3; ++k) c[k] = c[3] > 1e-6f ? (P->color[k] * a1 + P->color2[k] * a2) / c[3] : 0;
                }
                over(d + 4 * x, c, cov * c[3] * opacity, mode);
            }
        }
    });
}

// Composite a premultiplied RGBA buffer (w*h at ox,oy) onto dst. mask may be null (same size as src).
void nw_composite(f32* dst, int W, int H, const f32* src, int ox, int oy, int w, int h, const f32* mask, f32 opacity, int mode) {
    int x0 = std::max(0, ox), x1 = std::min(W, ox + w), y0 = std::max(0, oy), y1 = std::min(H, oy + h);
    if (x1 <= x0 || y1 <= y0) return;
    parallel(y1 - y0, (int64_t)(x1 - x0) * (y1 - y0) * 3, [&](int64_t a, int64_t b) {
        for (int64_t yy = y0 + a; yy < y0 + b; ++yy) {
            const f32* s = src + ((yy - oy) * w - ox) * 4;
            const f32* m = mask ? mask + (yy - oy) * w - ox : nullptr;
            f32* d = dst + yy * W * 4;
            for (int x = x0; x < x1; ++x) {
                const f32* p = s + 4 * x; f32 k = opacity * (m ? m[x] : 1.f);
                if (p[3] <= 0 || k <= 0) continue;
                f32 c[3] = {p[0] / p[3], p[1] / p[3], p[2] / p[3]};
                over(d + 4 * x, c, p[3] * k, mode);
            }
        }
    });
}

// Affine-sample src (premultiplied RGBA, sw*sh) into dst (w*h). inv maps dst pixel -> src pixel. Bicubic.
void nw_sample(const f32* src, int sw, int sh, const f64* inv, int ox, int oy, int w, int h, f32* dst) {
    auto kern = [](f32 t, f32* k) {  // Catmull-Rom
        k[0] = ((-0.5f * t + 1) * t - 0.5f) * t; k[1] = (1.5f * t - 2.5f) * t * t + 1;
        k[2] = ((-1.5f * t + 2) * t + 0.5f) * t; k[3] = (0.5f * t - 0.5f) * t * t;
    };
    parallel(h, (int64_t)w * h * 20, [&](int64_t a, int64_t b) {
        for (int64_t y = a; y < b; ++y)
            for (int x = 0; x < w; ++x) {
                f64 px = ox + x + 0.5, py = oy + y + 0.5;
                f64 u = inv[0] * px + inv[2] * py + inv[4] - 0.5, v = inv[1] * px + inv[3] * py + inv[5] - 0.5;
                f32* d = dst + (y * w + x) * 4;
                if (u < -1 || v < -1 || u > sw || v > sh) { d[0] = d[1] = d[2] = d[3] = 0; continue; }
                int iu = (int)std::floor(u), iv = (int)std::floor(v);
                f32 kx[4], ky[4], acc[4] = {0, 0, 0, 0}; kern((f32)(u - iu), kx); kern((f32)(v - iv), ky);
                for (int j = 0; j < 4; ++j) for (int i = 0; i < 4; ++i) {
                    int qx = iu + i - 1, qy = iv + j - 1;
                    if (qx < 0 || qy < 0 || qx >= sw || qy >= sh) continue;
                    f32 k = kx[i] * ky[j]; const f32* s = src + ((int64_t)qy * sw + qx) * 4;
                    for (int c = 0; c < 4; ++c) acc[c] += k * s[c];
                }
                acc[3] = clamp01(acc[3]);
                for (int c = 0; c < 3; ++c) d[c] = std::max(0.f, std::min(acc[3], acc[c]));
                d[3] = acc[3];
            }
    });
}

// Draw an 8-connected 1px polyline into a barrier map (4-connected fills cannot cross it).
void nw_barrier(uint8_t* B, int w, int h, const f64* p, int64_t n, int closed) {
    int64_t ns = closed ? n : n - 1;
    auto put = [&](int64_t x, int64_t y) { if (x >= 0 && y >= 0 && x < w && y < h) B[y * w + x] = 1; };
    if (n == 1) put((int64_t)std::floor(p[0]), (int64_t)std::floor(p[1]));
    const f64 M = 64;
    for (int64_t s = 0; s < ns; ++s) {
        int64_t e = (s + 1) % n;
        f64 x0 = p[2 * s], y0 = p[2 * s + 1], x1 = p[2 * e], y1 = p[2 * e + 1];
        if (std::max(x0, x1) < -M || std::max(y0, y1) < -M || std::min(x0, x1) > w + M || std::min(y0, y1) > h + M) continue;
        f64 t0 = 0, t1 = 1, dx = x1 - x0, dy = y1 - y0;  // Liang-Barsky against a padded canvas
        bool ok = true;
        auto clip = [&](f64 q, f64 r) {
            if (q == 0) { if (r < 0) ok = false; return; }
            f64 t = r / q;
            if (q < 0) t0 = std::max(t0, t); else t1 = std::min(t1, t);
        };
        clip(-dx, x0 + M); clip(dx, w + M - x0); clip(-dy, y0 + M); clip(dy, h + M - y0);
        if (!ok || t0 > t1) continue;
        int64_t ax = (int64_t)std::floor(x0 + t0 * dx), ay = (int64_t)std::floor(y0 + t0 * dy);
        int64_t bx = (int64_t)std::floor(x0 + t1 * dx), by = (int64_t)std::floor(y0 + t1 * dy);
        int64_t ddx = std::llabs(bx - ax), ddy = -std::llabs(by - ay), sx = ax < bx ? 1 : -1, sy = ay < by ? 1 : -1, er = ddx + ddy;
        for (;;) {
            put(ax, ay);
            if (ax == bx && ay == by) break;
            int64_t e2 = 2 * er;
            if (e2 >= ddy) { er += ddy; ax += sx; }
            if (e2 <= ddx) { er += ddx; ay += sy; }
        }
    }
}

// Label the sections a barrier map divides the canvas into. Openings narrower than `gap` pixels are
// treated as closed, and slivers no wider than about 2 * `sliver` pixels are given to their neighbours.
// labels: 0 on barriers and slivers, 1..n elsewhere. Statistics are fetched with nw_label_stats.
int nw_label(const uint8_t* B, int w, int h, f32 gap, f32 sliver, int32_t* L) {
    const int64_t N = (int64_t)w * h;
    std::vector<Region>& R = g_regions;
    R.clear();
    parallel(h, N * 2, [&](int64_t a, int64_t b) { std::memset(L + a * w, 0, sizeof(int32_t) * w * (b - a)); });
    int r = (int)std::lround(gap / 2), first = 1 << 30;
    if (r > 0) {
        std::vector<uint8_t> fat(N);
        dilate(B, fat.data(), w, h, r);
        label_runs(fat.data(), w, h, L, R);
        std::vector<int64_t> q, nq;  // grow the seeds back out to the real barriers
        for (int64_t i = 0; i < N; ++i) {
            if (!fat[i] || B[i]) { if (!fat[i]) { const void* e = std::memchr(&fat[i], 1, N - i); if (!e) break; i = (const uint8_t*)e - fat.data() - 1; } continue; }
            int x = (int)(i % w); int32_t l = 0;
            if (x && !fat[i - 1]) l = L[i - 1]; else if (x + 1 < w && !fat[i + 1]) l = L[i + 1];
            else if (i >= w && !fat[i - w]) l = L[i - w]; else if (i + w < N && !fat[i + w]) l = L[i + w];
            if (l) { L[i] = l; R[l - 1].add(x, (int)(i / w), w, h); q.push_back(i); }
        }
        for (int step = 2 * r + 2; !q.empty() && step > 0; --step) {
            nq.clear();
            for (int64_t c : q) {
                int x = (int)(c % w);
                int64_t nb[4] = {x ? c - 1 : -1, x + 1 < w ? c + 1 : -1, c - w, c + w < N ? c + w : -1};
                for (int64_t k : nb) if (k >= 0 && !L[k] && !B[k]) { L[k] = L[c]; R[L[c] - 1].add((int)(k % w), (int)(k / w), w, h); nq.push_back(k); }
            }
            q.swap(nq);
        }
        parallel(N, N, [&](int64_t a, int64_t b) { for (int64_t i = a; i < b; ++i) fat[i] = B[i] || L[i]; });
        first = (int)R.size();
        label_runs(fat.data(), w, h, L, R);  // pockets too narrow to hold a seed
    } else label_runs(B, w, h, L, R);
    int n = (int)R.size(), k = 0;
    std::vector<int32_t> to(n + 1, 0);
    for (int l = 1; l <= n; ++l) {
        Region& g = R[l - 1];
        f64 len = std::max(g.x1 - g.x0, g.y1 - g.y0) + 1;
        bool thin = g.area / len <= 2 * sliver && g.area <= 60 * sliver * sliver;
        bool nook = l > first && g.area <= 2 * gap * gap;  // left over in a corner by gap closing
        if (!thin && !nook) { to[l] = ++k; R[k - 1] = g; }
    }
    R.resize(k);
    if (k < n) parallel(N, N, [&](int64_t a, int64_t b) { for (int64_t i = a; i < b; ++i) L[i] = to[L[i]]; });
    return k;
}

// 8 doubles per label of the last nw_label call on this thread: area, x0, y0, x1, y1, touches-canvas-edge,
// and (only when `points` is set, as it is slower) the most interior point x, y.
void nw_label_stats(const int32_t* L, int w, int h, int n, int points, f64* S) {
    for (int i = 0; i < n; ++i) {
        const Region& g = g_regions[i]; f64* s = S + 8 * i;
        s[0] = (f64)g.area; s[1] = g.x0; s[2] = g.y0; s[3] = g.x1; s[4] = g.y1; s[5] = g.edge; s[6] = g.x0; s[7] = g.y0;
    }
    if (!points) return;
    const f32 A = 1.f, C = 1.4142f;
    std::vector<f32> D((size_t)w * h);
    for (int64_t i = 0; i < (int64_t)w * h; ++i) D[i] = L[i] ? 1e9f : 0;
    for (int y = 0; y < h; ++y) for (int x = 0; x < w; ++x) {
        int64_t i = (int64_t)y * w + x; f32 d = std::min(D[i], (f32)(std::min(std::min(x, w - 1 - x), std::min(y, h - 1 - y)) + 1));
        if (x) d = std::min(d, D[i - 1] + A);
        if (y) { d = std::min(d, D[i - w] + A); if (x) d = std::min(d, D[i - w - 1] + C); if (x + 1 < w) d = std::min(d, D[i - w + 1] + C); }
        D[i] = d;
    }
    std::vector<f32> best(n + 1, -1);
    for (int y = h - 1; y >= 0; --y) for (int x = w - 1; x >= 0; --x) {
        int64_t i = (int64_t)y * w + x; f32 d = D[i];
        if (x + 1 < w) d = std::min(d, D[i + 1] + A);
        if (y + 1 < h) { d = std::min(d, D[i + w] + A); if (x + 1 < w) d = std::min(d, D[i + w + 1] + C); if (x) d = std::min(d, D[i + w - 1] + C); }
        D[i] = d;
        int l = L[i];
        if (l && d > best[l]) { best[l] = d; S[8 * (l - 1) + 6] = x; S[8 * (l - 1) + 7] = y; }
    }
}

// Coverage mask (w/ss * h/ss) of one label, extended under the barrier so neighbours meet.
void nw_label_mask(const int32_t* L, int w, int h, int ss, int label, int x0, int y0, int mw, int mh, f32* out) {
    const f32 k = 1.f / (ss * ss);
    const int R = 2 * ss + 1;
    parallel(mh, (int64_t)mw * mh * ss * ss * 4, [&](int64_t a, int64_t b) {
        for (int64_t my = a; my < b; ++my) for (int mx = 0; mx < mw; ++mx) {
            int c = 0;
            for (int j = 0; j < ss; ++j) for (int i = 0; i < ss; ++i) {
                int64_t x = (int64_t)(x0 + mx) * ss + i, y = (int64_t)(y0 + my) * ss + j;
                if (x < 0 || y < 0 || x >= w || y >= h) continue;
                int l = L[y * w + x];
                if (l == label) { c++; continue; }
                if (l) continue;
                bool hit = false;
                for (int r = 1; r <= R && !hit; ++r)  // rings outward: the usual answer is one step away
                    for (int64_t v = std::max<int64_t>(0, y - r); v <= std::min<int64_t>(h - 1, y + r) && !hit; ++v) {
                        int step = (v == y - r || v == y + r) ? 1 : 2 * r;
                        for (int64_t u = x - r; u <= x + r; u += step)
                            if (u >= 0 && u < w && L[v * w + u] == label) { hit = true; break; }
                    }
                c += hit;
            }
            out[my * mw + mx] = c * k;
        }
    });
}

// Premultiplied float RGBA -> straight 8-bit RGBA, with a sub-LSB dither that leaves flat colour exact.
void nw_to8(const f32* s, int64_t n, int w, uint8_t* d) {
    parallel(n, n * 4, [&](int64_t a, int64_t b) {
        for (int64_t i = a; i < b; ++i) {
            const f32* p = s + 4 * i; f32 al = clamp01(p[3]); uint8_t* o = d + 4 * i;
            if (al <= 0) { o[0] = o[1] = o[2] = o[3] = 0; continue; }
            f32 r = 0.04f + 0.92f * rnd2((int32_t)(i % w), (int32_t)(i / w), 7);
            for (int c = 0; c < 3; ++c) o[c] = (uint8_t)std::min(255.f, clamp01(p[c] / al) * 255.f + r);
            o[3] = (uint8_t)(al * 255.f + 0.5f);
        }
    });
}

}  // extern "C"

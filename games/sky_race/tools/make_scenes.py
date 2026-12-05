"""Writes the first version of Sky Race's scenes (.tscn) so they open and edit normally in the Godot editor.

    python games/sky_race/tools/make_scenes.py            (all scenes)
    python games/sky_race/tools/make_scenes.py sections   (only res://sections/)

Run it once to start from; after that, edit the scenes in Godot. Running it again OVERWRITES them.
The section layouts are random but fixed by a seed, so the same file comes out every time.
"""
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- maths
def f(v):
    v = round(float(v), 4)
    return "0" if v == 0 else (str(int(v)) if v == int(v) else repr(v))


def add(a, b): return tuple(x + y for x, y in zip(a, b))
def sub(a, b): return tuple(x - y for x, y in zip(a, b))
def mul(a, k): return tuple(x * k for x in a)
def dot(a, b): return sum(x * y for x, y in zip(a, b))
def norm(a): return math.sqrt(dot(a, a))
def unit(a): return mul(a, 1 / norm(a))
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def tf(cols=((1, 0, 0), (0, 1, 0), (0, 0, 1)), o=(0, 0, 0)):
    """Godot writes Transform3D as the basis ROWS, then the origin."""
    X, Y, Z = cols
    rows = [X[0], Y[0], Z[0], X[1], Y[1], Z[1], X[2], Y[2], Z[2]]
    return "Transform3D(%s)" % ", ".join(f(v) for v in rows + list(o))


def rotx(a, s=(1, 1, 1)):
    c, n = math.cos(a), math.sin(a)
    return (mul((1, 0, 0), s[0]), mul((0, c, n), s[1]), mul((0, -n, c), s[2]))


def roty(a, s=(1, 1, 1)):
    c, n = math.cos(a), math.sin(a)
    return (mul((c, 0, -n), s[0]), mul((0, 1, 0), s[1]), mul((n, 0, c), s[2]))


def rotz(a, s=(1, 1, 1)):
    c, n = math.cos(a), math.sin(a)
    return (mul((c, n, 0), s[0]), mul((-n, c, 0), s[1]), mul((0, 0, 1), s[2]))


def scale(x, y, z): return ((x, 0, 0), (0, y, 0), (0, 0, z))


def beam(p0, p1, t):
    """A unit box stretched from p0 to p1, t thick."""
    d = sub(p1, p0)
    L = norm(d)
    z = unit(d)
    up = (0, 1, 0) if abs(z[1]) < 0.9 else (1, 0, 0)
    x = unit(cross(up, z))
    y = cross(z, x)
    return tf((mul(x, t), mul(y, t), mul(z, L)), mul(add(p0, p1), 0.5))


def col(r, g, b, a=1): return f"Color({f(r)}, {f(g)}, {f(b)}, {f(a)})"
def v3(x, y, z): return f"Vector3({f(x)}, {f(y)}, {f(z)})"


# ---------------------------------------------------------------- scene writer
class Scene:
    def __init__(self):
        self.ext, self.sub, self.nodes = [], [], []
        self._paths = {}

    def ext_res(self, typ, path):
        if path in self._paths:
            return self._paths[path]
        rid = f"{len(self.ext) + 1}_{Path(path).stem[:10]}"
        self.ext.append(f'[ext_resource type="{typ}" path="{path}" id="{rid}"]')
        self._paths[path] = f'ExtResource("{rid}")'
        return self._paths[path]

    def sub_res(self, typ, rid, **props):
        lines = [f'[sub_resource type="{typ}" id="{rid}"]'] + [f"{k} = {v}" for k, v in props.items()]
        self.sub.append("\n".join(lines))
        return f'SubResource("{rid}")'

    def node(self, name, typ=None, parent=None, instance=None, **props):
        head = f'[node name="{name}"'
        if typ:
            head += f' type="{typ}"'
        if parent is not None:
            head += f' parent="{parent}"'
        if instance:
            head += f" instance={instance}"
        head += "]"
        self.nodes.append("\n".join([head] + [f"{k.replace('__', '/')} = {v}" for k, v in props.items()]))

    def save(self, rel):
        p = ROOT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        text = "[gd_scene format=3]\n\n" + "\n".join(self.ext) + ("\n\n" if self.ext else "")
        text += "\n\n".join(self.sub) + ("\n\n" if self.sub else "") + "\n\n".join(self.nodes) + "\n"
        p.write_text(text, encoding="utf-8", newline="\n")
        print("wrote", rel)


def unshaded(sc, rid, c, **more):
    return sc.sub_res("StandardMaterial3D", rid, shading_mode="0", albedo_color=c, **more)


SAND = (0.78, 0.55, 0.36)          # canyon sandstone


# ---------------------------------------------------------------- objects
def make_objects():
    # floating rock (shoot it, or fly around it)
    s = Scene()
    scr = s.ext_res("Script", "res://scripts/asteroid.gd")
    mesh = s.sub_res("SphereMesh", "Rock", radius="1.0", height="2.0", radial_segments="10", rings="6")
    mat = s.sub_res("StandardMaterial3D", "RockMat", albedo_color=col(0.52, 0.47, 0.42), roughness="1.0")
    shape = s.sub_res("SphereShape3D", "Hit", radius="0.85")
    chipmat = unshaded(s, "ChipMat", col(1, 0.7, 0.35))
    chip = s.sub_res("BoxMesh", "Chip", size=v3(0.35, 0.35, 0.35), material=chipmat)
    s.node("Rock", "Area3D", collision_layer="6", collision_mask="0", monitoring="false", script=scr, spin_speed="0.25")
    s.node("Body", "Node3D", ".")
    s.node("Mesh", "MeshInstance3D", "Body", mesh=mesh, surface_material_override__0=mat)
    s.node("Shape", "CollisionShape3D", "Body", shape=shape)
    s.node("Burst", "CPUParticles3D", ".", emitting="false", amount="28", lifetime="1.0", one_shot="true",
           explosiveness="1.0", local_coords="true", mesh=chip, direction=v3(0, 0, 1), spread="180.0",
           gravity=v3(0, 0, 0), initial_velocity_min="5.0", initial_velocity_max="16.0")
    s.save("objects/rock.tscn")

    # boost ring: fly through it for points and boost
    s = Scene()
    scr = s.ext_res("Script", "res://scripts/ring.gd")
    torus = s.sub_res("TorusMesh", "Torus", inner_radius="2.7", outer_radius="3.2", rings="40", ring_segments="8")
    mat = unshaded(s, "RingMat", col(1.0, 0.82, 0.25))
    gate = s.sub_res("CylinderShape3D", "Gate", radius="2.6", height="3.0")
    s.node("Ring", "Area3D", collision_layer="8", collision_mask="0", monitoring="false", script=scr)
    s.node("Mesh", "MeshInstance3D", ".", transform=tf(rotx(math.pi / 2)), mesh=torus, material_override=mat)
    s.node("Gate", "CollisionShape3D", ".", transform=tf(rotx(math.pi / 2)), shape=gate)
    s.save("objects/ring.tscn")

    # block (arch tops)
    s = Scene()
    scr = s.ext_res("Script", "res://scripts/barrier.gd")
    box = s.sub_res("BoxMesh", "Box")
    mat = s.sub_res("StandardMaterial3D", "StoneMat", albedo_color=col(*SAND), roughness="1.0")
    shape = s.sub_res("BoxShape3D", "Hit")
    s.node("Block", "Area3D", collision_layer="2", collision_mask="0", monitoring="false", script=scr)
    s.node("Mesh", "MeshInstance3D", ".", mesh=box, surface_material_override__0=mat)
    s.node("Shape", "CollisionShape3D", ".", shape=shape)
    s.save("objects/barrier.tscn")

    # pillar (base at the node, rises along +Y)
    s = Scene()
    scr = s.ext_res("Script", "res://scripts/pillar.gd")
    cyl = s.sub_res("CylinderMesh", "Column", top_radius="0.85", bottom_radius="1.0", height="1.0", radial_segments="9",
                    rings="1")
    mat = s.sub_res("StandardMaterial3D", "StoneMat", albedo_color=col(*SAND), roughness="1.0")
    shape = s.sub_res("CylinderShape3D", "Hit")
    s.node("Pillar", "Area3D", collision_layer="2", collision_mask="0", monitoring="false", script=scr)
    s.node("Mesh", "MeshInstance3D", ".", mesh=cyl, surface_material_override__0=mat)
    s.node("Shape", "CollisionShape3D", ".", shape=shape)
    s.save("objects/pillar.tscn")

    # floating island and cloud: the scripts build them (the editor shows them)
    s = Scene()
    scr = s.ext_res("Script", "res://scripts/island.gd")
    s.node("Island", "Area3D", collision_layer="2", collision_mask="0", monitoring="false", script=scr)
    s.save("objects/island.tscn")

    s = Scene()
    scr = s.ext_res("Script", "res://scripts/cloud.gd")
    s.node("Cloud", "Node3D", script=scr)
    s.save("objects/cloud.tscn")

    # rival jet: flies toward -Z, its tail (+Z) toward you when it is ahead
    s = Scene()
    scr = s.ext_res("Script", "res://scripts/rival.gd")
    body = s.sub_res("CapsuleMesh", "Fuselage", radius="0.42", height="4.2", radial_segments="12", rings="4")
    box = s.sub_res("BoxMesh", "Unit")
    grey = s.sub_res("StandardMaterial3D", "Grey", albedo_color=col(0.82, 0.84, 0.88), metallic="0.3", roughness="0.45")
    glass = s.sub_res("StandardMaterial3D", "Glass", albedo_color=col(0.1, 0.16, 0.25), metallic="0.6", roughness="0.15")
    glow_mesh = s.sub_res("SphereMesh", "Glow", radius="0.3", height="0.6", radial_segments="10", rings="5")
    glow = unshaded(s, "GlowMat", col(1.0, 0.6, 0.25))
    canopy = s.sub_res("SphereMesh", "Canopy", radius="0.35", height="0.7", radial_segments="10", rings="5")
    puff = s.sub_res("SphereMesh", "Puff", radius="0.5", height="1.0", radial_segments="6", rings="3",
                     material=s.sub_res("StandardMaterial3D", "SmokeMat", albedo_color=col(0.3, 0.3, 0.32), roughness="1.0"))
    hit = s.sub_res("BoxShape3D", "Hit", size=v3(5.0, 1.4, 4.4))
    s.node("Rival", "Area3D", collision_layer="4", collision_mask="0", monitoring="false", script=scr)
    s.node("Body", "Node3D", ".")
    s.node("Paint", "MeshInstance3D", "Body", transform=tf(rotx(math.pi / 2)), mesh=body)
    s.node("Canopy", "MeshInstance3D", "Body", transform=tf(scale(0.8, 0.7, 1.6), (0, 0.3, -0.8)), mesh=canopy,
           surface_material_override__0=glass)
    for side in (-1, 1):
        n = "L" if side < 0 else "R"
        s.node(f"Wing{n}", "MeshInstance3D", "Body", transform=tf(roty(side * 0.35, (2.4, 0.07, 1.1)), (side * 1.45, -0.1, 0.35)),
               mesh=box, surface_material_override__0=grey)
        s.node(f"Tailplane{n}", "MeshInstance3D", "Body", transform=tf(roty(side * 0.4, (1.0, 0.05, 0.55)), (side * 0.6, 0.05, 1.8)),
               mesh=box, surface_material_override__0=grey)
    s.node("Fin", "MeshInstance3D", "Body", transform=tf(rotx(-0.45, (0.06, 1.0, 0.7)), (0, 0.55, 1.75)), mesh=box,
           surface_material_override__0=grey)
    s.node("Engine", "MeshInstance3D", "Body", transform=tf(scale(1, 1, 0.6), (0, 0, 2.15)), mesh=glow_mesh,
           surface_material_override__0=glow)
    s.node("Shape", "CollisionShape3D", ".", shape=hit)
    s.node("Smoke", "CPUParticles3D", ".", transform=tf(o=(0, 0, 2.2)), emitting="false", amount="24", lifetime="1.2",
           one_shot="true", explosiveness="0.0", mesh=puff, direction=v3(0, 0, 1), spread="25.0", gravity=v3(0, 0, 0),
           initial_velocity_min="6.0", initial_velocity_max="10.0", scale_amount_min="0.6", scale_amount_max="1.6")
    s.save("objects/rival.tscn")


# ---------------------------------------------------------------- sections
def section_scene(name, kind, difficulty, floor_y=-14.0, bound=16.0):
    s = Scene()
    scr = s.ext_res("Script", "res://scripts/section.gd")
    s.node(name, "Node3D", script=scr, kind=f'"{kind}"', length="120.0", bound_radius=f(bound), spin="false",
           floor_y=f(floor_y), difficulty=str(difficulty))
    return s


def cloud(s, name, pos, size, puffs, seed, color=(0.97, 0.98, 1.0), flat=False):
    c = s.ext_res("PackedScene", "res://objects/cloud.tscn")
    more = {"flat": "true"} if flat else {}
    s.node(name, None, ".", c, transform=tf(o=pos), size=v3(*size), puffs=str(puffs), noise_seed=str(seed),
           color=col(*color), **more)


def cloud_sea(s, seed, y=-30.0, color=(0.97, 0.98, 1.0)):
    """A flat sea of clouds below: you fly over it. Wide, so it fills the view down and out to the sides."""
    for k, x in enumerate((-150, -50, 50, 150)):
        cloud(s, f"Sea{k + 1}", (x, y, -60), (100, 3, 124), 26, seed + k, color, flat=True)


def ceiling(s, rng, seed, y=55.0, n=10, color=(0.97, 0.98, 1.0), start=1):
    """A broken layer of clouds high above: the sky over you is not empty."""
    for i in range(n):
        x = -160 + (i + rng.uniform(0.1, 0.9)) * 320 / n
        w = rng.uniform(30, 55)
        cloud(s, f"High{start + i}", (x, y + rng.uniform(-8, 8), rng.uniform(-110, -10)), (w, 6, w * 0.8),
              rng.randint(8, 12), seed + i, color, flat=True)


def side_clouds(s, rng, n, seed, color=(0.97, 0.98, 1.0), xmin=48.0, xmax=110.0, start=1):
    """Big clouds beside you, low to high, on both sides: the edges of the view are full and show your speed."""
    for i in range(n):
        side = -1 if i % 2 == 0 else 1
        p = (side * rng.uniform(xmin, xmax), rng.uniform(-20, 40), rng.uniform(-115, -5))
        w = rng.uniform(16, 34)
        cloud(s, f"Cloud{start + i}", p, (w, w * 0.45, w * 0.7), rng.randint(7, 12), seed + i, color)


W, TOP, LOW = 37.0, 18.0, -11.0     # the flying space: x -W..W, y LOW..TOP (an oval, so the corners are tighter)


def inside(x, y, margin=0.0):
    return (x / (W + 3 - margin)) ** 2 + (y / ((W + 3) * 0.5 - margin)) ** 2 <= 1.0 and y >= LOW + margin


def rocks(s, rng, n, rmin, rmax, avoid=(), z0=-8, z1=-112, start=1):
    rock = s.ext_res("PackedScene", "res://objects/rock.tscn")
    placed = 0
    tries = 0
    avoid = list(avoid)
    while placed < n and tries < 4000:
        tries += 1
        p = (rng.uniform(-W, W), rng.uniform(LOW, TOP), rng.uniform(z1, z0))
        if not inside(p[0], p[1]) or any(norm(sub(p, q)) < d for q, d in avoid):
            continue
        size = rng.uniform(rmin, rmax)
        s.node(f"Rock{start + placed}", None, ".", rock, transform=tf(o=p), radius=f(size))
        avoid.append((p, size + 3.0))
        placed += 1
    return avoid


def ring_lines(s, rng, lines, n, z_start=-10, start=1):
    """Winding lines of boost rings, each in its own part of the sky (pick your line)."""
    ring = s.ext_res("PackedScene", "res://objects/ring.tscn")
    path = []
    k = start
    for li in range(lines):
        cx = -W * 0.6 + (li + 0.5) * (W * 1.2 / lines) + rng.uniform(-4, 4)
        cy = rng.uniform(-4, 10)
        ax, ay = rng.uniform(5, 10), rng.uniform(3, 6)
        fx, fy = rng.uniform(0.03, 0.06), rng.uniform(0.03, 0.06)
        px, py = rng.random() * math.tau, rng.random() * math.tau
        step = 100 / n
        for j in range(n):
            z = z_start - j * step - rng.uniform(0, 6)
            p = (cx + ax * math.sin(z * fx + px), cy + ay * math.sin(z * fy + py), z)
            path.append((p, 6.0))
            s.node(f"Ring{k}", None, ".", ring, transform=tf(o=p))
            k += 1
    return path


def islands(s, rng, isl, items, seed, avoid):
    for k, (x, y, z, r) in enumerate(items, 1):
        s.node(f"Island{k}", None, ".", isl, transform=tf(roty(rng.random() * math.tau), (x, y, z)), radius=f(r),
               depth=f(r * rng.uniform(1.4, 2.0)), trees=str(rng.randint(2, 7)),
               waterfall="true" if rng.random() < 0.5 else "false", noise_seed=str(seed + k))
        avoid.append(((x, y - r * 0.6, z), r * 1.6))


def far_islands(s, rng, isl, n, seed):
    """Islands all around outside the flying space: beside you, and some high above with waterfalls past you."""
    for k in range(n):
        side = -1 if k % 2 == 0 else 1
        high = k % 3 == 2
        x = side * rng.uniform(50, 120) if not high else rng.uniform(-60, 60)
        y = rng.uniform(-10, 30) if not high else rng.uniform(40, 60)
        r = rng.uniform(10, 20)
        s.node(f"FarIsland{k + 1}", None, ".", isl, transform=tf(roty(rng.random() * math.tau), (x, y, rng.uniform(-115, -5))),
               radius=f(r), depth=f(r * 1.8), trees=str(rng.randint(4, 10)), waterfall="true" if k % 2 == 0 else "false",
               noise_seed=str(seed + k))


def make_sections():
    rng = random.Random(2026)

    # start: open sky over the cloud sea (also flies behind the menu)
    s = section_scene("Start", "clouds", 0, bound=W + 3)
    cloud_sea(s, 1)
    ceiling(s, rng, 5)
    side_clouds(s, rng, 8, 10)
    s.save("sections/start.tscn")

    # open sky: floating rocks and lines of boost rings across the whole width
    for i, (d, n_rocks, rmax) in enumerate([(0, 14, 3.5), (0, 20, 4.0), (1, 28, 4.5), (2, 36, 5.5)], 1):
        s = section_scene(f"Clouds{i}", "clouds", d, bound=W + 3)
        cloud_sea(s, 20 + i * 5)
        ceiling(s, rng, 60 + i * 20)
        side_clouds(s, rng, 8, 100 + i * 10)
        path = ring_lines(s, rng, 3, 4)
        rocks(s, rng, n_rocks, 1.5, rmax, avoid=path)
        s.save(f"sections/clouds_{i}.tscn")

    # floating islands: islands at every height across the width (over, under, between), more all around
    for i, n in enumerate([5, 7, 9, 11], 1):
        d = [0, 0, 1, 2][i - 1]
        s = section_scene(f"Islands{i}", "islands", d, bound=W + 3)
        isl = s.ext_res("PackedScene", "res://objects/island.tscn")
        cloud_sea(s, 40 + i * 5)
        ceiling(s, rng, 140 + i * 20, n=6)
        items = []
        for k in range(n):
            for _ in range(300):
                r = rng.uniform(6, 13)
                x, y, z = rng.uniform(-W, W), rng.uniform(LOW + 4, TOP + 4), -8 - (k + rng.uniform(0.1, 0.9)) * 104 / n
                if all(abs(z - q[2]) > 10 or math.hypot(x - q[0], y - q[1]) > r + q[3] + 9 for q in items):
                    items.append((x, y, z, r))
                    break
        avoid = []
        islands(s, rng, isl, items, i * 20, avoid)
        far_islands(s, rng, isl, 7, i * 40)
        rings = s.ext_res("PackedScene", "res://objects/ring.tscn")
        for k in range(6):                                   # rings in the gaps
            for _ in range(300):
                p = (rng.uniform(-W + 4, W - 4), rng.uniform(LOW + 3, TOP - 2), rng.uniform(-112, -10))
                if inside(p[0], p[1], 3) and all(norm(sub(p, q)) > dd + 3 for q, dd in avoid):
                    s.node(f"Ring{k + 1}", None, ".", rings, transform=tf(o=p))
                    avoid.append((p, 4))
                    break
        rocks(s, rng, 4 + 2 * d, 1.5, 3.5, avoid=avoid, start=1)
        side_clouds(s, rng, 4, 200 + i * 10)
        s.save(f"sections/islands_{i}.tscn")

    # storm: a low dark lid of cloud over you, dark clouds you fly through (rocks hide behind), lightning (sky.gd)
    DARK = (0.38, 0.4, 0.45)
    for i, (d, n_rocks, n_murk) in enumerate([(0, 14, 6), (1, 22, 8), (2, 30, 10)], 1):
        s = section_scene(f"Storm{i}", "storm", d, bound=W + 3)
        cloud_sea(s, 60 + i * 5, y=-26, color=(0.3, 0.32, 0.36))
        ceiling(s, rng, 300 + i * 20, y=34, n=12, color=(0.28, 0.3, 0.34))
        side_clouds(s, rng, 10, 330 + i * 10, DARK, xmin=44, xmax=80)
        for k in range(n_murk):
            p = (rng.uniform(-W, W), rng.uniform(LOW + 2, TOP), -10 - (k + rng.uniform(0, 1)) * (100 / n_murk))
            w = rng.uniform(12, 20)
            cloud(s, f"Murk{k + 1}", p, (w, w * 0.5, w * 0.6), 8, 400 + i * 20 + k, DARK)
        path = ring_lines(s, rng, 2, 3, z_start=-20)
        rocks(s, rng, n_rocks, 1.5, 4.5, avoid=path)
        s.save(f"sections/storm_{i}.tscn")


def make_canyon_sections():
    """Canyon run: low in a wide sandstone canyon, walls high on both sides, rock bridges overhead;
    weave through pillars, go under arches and the low bridges, over the mesas."""
    rng = random.Random(77)
    FLOOR = -8.0
    CW = 32.0                                   # flying space half width (the walls start a few metres further out)
    layouts = [
        # difficulty, (flat half width, wall height, bumpiness), what stands in it
        (0, (38, 70, 6), {"tall": 10, "short": 6, "arches": 2, "high": 2}),
        (0, (36, 90, 7), {"tall": 12, "short": 6, "arches": 2, "high": 3, "low": 1}),
        (1, (37, 80, 8), {"tall": 12, "short": 6, "arches": 4, "high": 2}),
        (2, (38, 70, 10), {"tall": 18, "short": 4, "mesas": 6, "high": 2, "low": 1}),
    ]
    for i, (d, (flat, side, bump), stuff) in enumerate(layouts, 1):
        s = section_scene(f"Canyon{i}", "canyon", d, floor_y=FLOOR, bound=CW)
        ground = s.ext_res("Script", "res://scripts/ground.gd")
        pillar = s.ext_res("PackedScene", "res://objects/pillar.tscn")
        bar = s.ext_res("PackedScene", "res://objects/barrier.tscn")
        rings = s.ext_res("PackedScene", "res://objects/ring.tscn")
        s.node("Ground", "MeshInstance3D", ".", script=ground, transform=tf(o=(0, FLOOR, 0)), flat_half_width=f(flat),
               side_height=f(side), bumpiness=f(bump), noise_seed=str(i * 11), color=col(0.74, 0.5, 0.32))
        taken = []
        zs = []

        def spot(min_gap, xr=CW - 2):
            for _ in range(400):
                p = (rng.uniform(-xr, xr), rng.uniform(-112, -8))
                if all(math.hypot(p[0] - q[0], p[1] - q[1]) > min_gap + r for q, r in taken):
                    return p
            return None

        k = 1
        for j in range(stuff.get("high", 0)):                 # high rock bridges right across, far above you
            z = -15 - (j + rng.uniform(0.2, 0.8)) * 100 / stuff["high"]
            s.node(f"Bridge{k}", None, ".", bar, transform=tf(rotz(rng.uniform(-0.08, 0.08)), (0, FLOOR + rng.uniform(34, 46), z)),
                   size=v3(flat * 2 + 30, rng.uniform(4, 7), rng.uniform(6, 12)))
            k += 1
        for j in range(stuff.get("low", 0)):                  # a low bridge right across: duck under it
            z = rng.uniform(-90, -50)
            h = rng.uniform(10, 13)
            s.node(f"LowBridge{k}", None, ".", bar, transform=tf(o=(0, FLOOR + h + 2, z)), size=v3(flat * 2 + 30, 4, 7))
            taken.append(((0, z), 6))
            zs.append(z)
            k += 1
        for j in range(stuff.get("arches", 0)):               # arches: two pillars and a beam; fly under or over
            z = -20 - j * (90 / max(stuff["arches"], 1)) - rng.uniform(0, 8)
            if any(abs(z - q) < 14 for q in zs):
                continue
            gap = rng.uniform(8, 13)
            cx = rng.uniform(-CW + 10, CW - 10)
            top = rng.uniform(9, 13)
            for side_x in (cx - gap / 2 - 1.4, cx + gap / 2 + 1.4):
                s.node(f"ArchLeg{k}", None, ".", pillar, transform=tf(o=(side_x, FLOOR, z)), height=f(top + 2.5),
                       radius="1.4")
                k += 1
            s.node(f"ArchTop{k}", None, ".", bar, transform=tf(o=(cx, FLOOR + top + 1.25, z)), size=v3(gap + 5.6, 2.5, 2.5))
            s.node(f"Ring{k}", None, ".", rings, transform=tf(o=(cx, FLOOR + top / 2, z)))   # a ring under the arch
            taken.append(((cx, z), gap / 2 + 2.5))
            k += 1
        for _ in range(stuff.get("tall", 0)):                 # tall: weave around them
            p = spot(6.0)
            if p:
                r = rng.uniform(1.4, 2.8)
                taken.append((p, r))
                s.node(f"Pillar{k}", None, ".", pillar, transform=tf(o=(p[0], FLOOR, p[1])), height=f(rng.uniform(28, 60)),
                       radius=f(r))
                k += 1
        for _ in range(stuff.get("short", 0)):                # short: fly over them
            p = spot(5.0)
            if p:
                r = rng.uniform(1.6, 3.0)
                taken.append((p, r))
                s.node(f"Stump{k}", None, ".", pillar, transform=tf(o=(p[0], FLOOR, p[1])), height=f(rng.uniform(4, 9)),
                       radius=f(r))
                k += 1
        for _ in range(stuff.get("mesas", 0)):                # mesas: wide, flat-topped; fly over
            p = spot(8.0, CW - 6)
            if p:
                w = rng.uniform(8, 14)
                h = rng.uniform(5, 9)
                taken.append((p, w / 2))
                s.node(f"Mesa{k}", None, ".", pillar, transform=tf(o=(p[0], FLOOR, p[1])), height=f(h), radius=f(w / 2))
                k += 1
        s.save(f"sections/canyon_{i}.tscn")


SECTIONS = {
    "cloud": ["clouds_1", "clouds_2", "clouds_3", "clouds_4"],
    "island": ["islands_1", "islands_2", "islands_3", "islands_4"],
    "canyon": ["canyon_1", "canyon_2", "canyon_3", "canyon_4"],
    "storm": ["storm_1", "storm_2", "storm_3"],
}


# ---------------------------------------------------------------- main scene
def make_main():
    s = Scene()
    game = s.ext_res("Script", "res://scripts/game.gd")
    ship = s.ext_res("Script", "res://scripts/ship.gd")
    track = s.ext_res("Script", "res://scripts/track.gd")
    stars = s.ext_res("Script", "res://scripts/stars.gd")
    skyscr = s.ext_res("Script", "res://scripts/sky.gd")
    rivals = s.ext_res("Script", "res://scripts/rivals.gd")
    rival = s.ext_res("PackedScene", "res://objects/rival.tscn")
    headscr = s.ext_res("Script", "res://scripts/hmd_head.gd")
    stereo = s.ext_res("Script", "res://scripts/hmd_stereo.gd")
    start = s.ext_res("PackedScene", "res://sections/start.tscn")
    sec = {k: [s.ext_res("PackedScene", f"res://sections/{n}.tscn") for n in v] for k, v in SECTIONS.items()}

    skymat = s.sub_res("ProceduralSkyMaterial", "SkyMat", sky_top_color=col(0.22, 0.47, 0.92),
                       sky_horizon_color=col(0.68, 0.82, 0.96), ground_horizon_color=col(0.68, 0.82, 0.96),
                       ground_bottom_color=col(0.88, 0.91, 0.95), sun_angle_max="30.0")
    sky = s.sub_res("Sky", "Sky", sky_material=skymat)
    env = s.sub_res("Environment", "Env", background_mode="2", sky=sky, ambient_light_source="2",
                    ambient_light_color=col(0.62, 0.7, 0.82), ambient_light_energy="0.8", fog_enabled="true",
                    fog_light_color=col(0.74, 0.84, 0.96), fog_density="0.0022", fog_sky_affect="0.0")
    paint = s.sub_res("StandardMaterial3D", "Paint", albedo_color=col(0.2, 0.42, 0.85), metallic="0.35", roughness="0.4")
    white = s.sub_res("StandardMaterial3D", "White", albedo_color=col(0.85, 0.87, 0.9), metallic="0.3", roughness="0.45")
    dark = s.sub_res("StandardMaterial3D", "DarkMetal", albedo_color=col(0.07, 0.075, 0.09), metallic="0.3", roughness="0.6")
    box = s.sub_res("BoxMesh", "Unit")
    dash_mesh = s.sub_res("BoxMesh", "DashMesh", size=v3(1.5, 0.1, 0.42))
    nose_mesh = s.sub_res("CylinderMesh", "NoseMesh", top_radius="0.0", bottom_radius="0.55", height="3.4",
                          radial_segments="14", rings="1")
    led = s.sub_res("BoxMesh", "Led", size=v3(0.07, 0.02, 0.07))
    tip = s.sub_res("BoxMesh", "Tip", size=v3(0.12, 0.08, 0.3))
    bar_mesh = s.sub_res("BoxMesh", "BarMesh", size=v3(0.6, 0.012, 0.045))
    bar_back = unshaded(s, "BarBackMat", col(0.06, 0.1, 0.16))
    flash_mesh = s.sub_res("QuadMesh", "FlashMesh", size="Vector2(2, 2)")
    flash_mat = unshaded(s, "FlashMat", col(1, 0.1, 0.05, 0), transparency="1", cull_mode="2", no_depth_test="true",
                         render_priority="10")
    panel_mesh = s.sub_res("QuadMesh", "PanelMesh", size="Vector2(4.4, 2.9)")
    panel_mat = unshaded(s, "PanelMat", col(0.02, 0.05, 0.12, 0.8), transparency="1")
    hit_shape = s.sub_res("SphereShape3D", "ShipHit", radius="1.2")

    s.node("Main", "Node3D", script=game)
    s.node("WorldEnvironment", "WorldEnvironment", ".", script=skyscr, environment=env)
    sun = rotx(-0.75)
    s.node("Sun", "DirectionalLight3D", ".", transform=tf(sun),
           light_energy="1.3", light_color=col(1, 0.97, 0.9))
    s.node("Streaks", "MultiMeshInstance3D", ".", script=stars, count="220", inner_radius="6.0", outer_radius="90.0",
           star_size="0.04")
    s.node("Track", "Node3D", ".", script=track, start_section=start,
           cloud_sections="Array[PackedScene]([%s])" % ", ".join(sec["cloud"]),
           island_sections="Array[PackedScene]([%s])" % ", ".join(sec["island"]),
           canyon_sections="Array[PackedScene]([%s])" % ", ".join(sec["canyon"]),
           storm_sections="Array[PackedScene]([%s])" % ", ".join(sec["storm"]))
    s.node("Rivals", "Node3D", ".", script=rivals, rival_scene=rival)

    s.node("Ship", "Node3D", ".", script=ship)
    s.node("Head", "Node3D", "Ship", script=headscr)
    s.node("Camera3D", "Camera3D", "Ship/Head", current="true", fov="80.0", near="0.05", far="1500.0")
    s.node("Flash", "MeshInstance3D", "Ship/Head", transform=tf(o=(0, 0, -0.3)), mesh=flash_mesh, material_override=flash_mat)

    # jet cockpit: the canopy frame around you, the console below, a long nose ahead, the wings out to the sides
    s.node("Cockpit", "Node3D", "Ship")
    c = "Ship/Cockpit"
    t = 0.05
    for name, p0, p1 in [
        ("BowL", (-0.72, -0.4, -0.8), (-0.3, 0.42, -1.12)),         # front canopy bow
        ("BowR", (0.72, -0.4, -0.8), (0.3, 0.42, -1.12)),
        ("BowTop", (-0.3, 0.42, -1.12), (0.3, 0.42, -1.12)),
        ("RailL", (-0.3, 0.42, -1.12), (-0.42, 0.7, 0.4)),           # canopy rails back over your head
        ("RailR", (0.3, 0.42, -1.12), (0.42, 0.7, 0.4)),
        ("Spine", (0, 0.42, -1.12), (0, 0.76, 0.4)),
        ("SillL", (-0.72, -0.4, -0.8), (-0.9, -0.3, 0.5)),
        ("SillR", (0.72, -0.4, -0.8), (0.9, -0.3, 0.5)),
    ]:
        s.node(name, "MeshInstance3D", c, transform=beam(p0, p1, t), mesh=box, surface_material_override__0=dark)
    s.node("Hull", "MeshInstance3D", c, transform=tf(scale(1.9, 0.45, 2.6), (0, -0.8, -0.6)), mesh=box,
           surface_material_override__0=paint)
    s.node("Nose", "MeshInstance3D", c, transform=tf(rotx(-math.pi / 2, (1.0, 1.0, 0.75)), (0, -0.8, -3.6)),
           mesh=nose_mesh, surface_material_override__0=paint)
    for side in (-1, 1):
        n = "L" if side < 0 else "R"
        # swept wing from the body (0.9 m out) to the tip (4.5 m out), a little below you
        s.node(f"Wing{n}", "MeshInstance3D", c, transform=tf(roty(side * 0.32, (3.7, 0.07, 1.5)), (side * 2.6, -0.9, -0.75)),
               mesh=box, surface_material_override__0=white)
        s.node(f"WingStripe{n}", "MeshInstance3D", c, transform=tf(roty(side * 0.32, (3.0, 0.075, 0.25)),
               (side * 2.8, -0.89, -1.12)), mesh=box, surface_material_override__0=paint)
        s.node(f"Tip{n}", "MeshInstance3D", c, transform=tf(o=(side * 4.35, -0.9, -0.15)), mesh=tip,
               material_override=unshaded(s, f"Tip{n}Mat", col(1, 0.15, 0.1) if side < 0 else col(0.2, 1, 0.3)))
    s.node("Dash", "MeshInstance3D", c, transform=tf(rotx(math.radians(56)), (0, -0.45, -0.76)), mesh=dash_mesh,
           surface_material_override__0=dark)
    d = c + "/Dash"
    on_top = rotx(-math.pi / 2)        # labels lie on the console's face, facing you
    cyan = col(0.55, 0.9, 1)

    def label(name, text, pos, size, pix=0.0012, **more):
        s.node(name, "Label3D", d, transform=tf(on_top, pos), pixel_size=f(pix), text=f'"{text}"', font_size=str(size),
               outline_size="0", modulate=more.pop("modulate", cyan), **more)

    label("PlaceCap", "PLACE", (0, 0.056, -0.16), 26)
    label("Place", "6th / 6", (0, 0.056, -0.075), 72, modulate=col(1, 0.85, 0.4))
    label("Speed", "0\\nm/s", (-0.52, 0.056, -0.1), 44)
    label("HullCap", "HULL", (0.52, 0.056, -0.16), 26)
    for i in range(3):
        s.node(f"Hull{i + 1}", "MeshInstance3D", d, transform=tf(o=(0.42 + i * 0.1, 0.06, -0.07)), mesh=led)
    label("BoostCap", "BOOST", (-0.6, 0.056, 0.05), 22)
    s.node("BoostBack", "MeshInstance3D", d, transform=tf(o=(-0.13, 0.053, 0.05)), mesh=bar_mesh, material_override=bar_back)
    s.node("BoostPivot", "Node3D", d, transform=tf(o=(-0.43, 0.06, 0.05)))
    s.node("BoostBar", "MeshInstance3D", d + "/BoostPivot", transform=tf(o=(0.3, 0, 0)), mesh=bar_mesh)
    label("ScoreCap", "SCORE", (0.36, 0.056, 0.05), 22)
    label("Score", "0", (0.58, 0.056, 0.05), 40)

    s.node("Crosshair", "Label3D", "Ship", transform=tf(o=(0, 0, -30)), pixel_size="0.012", text='"+"', font_size="64",
           outline_size="0", modulate=col(1, 1, 1, 0.7))
    s.node("PanelBack", "MeshInstance3D", "Ship", transform=tf(o=(0, 0.35, -5.02)), mesh=panel_mesh, material_override=panel_mat)
    s.node("Panel", "Label3D", "Ship", transform=tf(o=(0, 0.35, -5)), pixel_size="0.0042", text='"SKY RACE"',
           font_size="64", outline_size="8", modulate=col(0.9, 0.96, 1), outline_modulate=col(0, 0.03, 0.08))
    s.node("Message", "Label3D", "Ship", transform=tf(o=(0, 1.3, -7)), visible="false", pixel_size="0.006",
           text='""', font_size="80", outline_size="10", modulate=col(1, 0.85, 0.4), outline_modulate=col(0.1, 0.04, 0))
    s.node("Hitbox", "Area3D", "Ship", collision_layer="0", collision_mask="10", monitorable="false")
    s.node("Shape", "CollisionShape3D", "Ship/Hitbox", shape=hit_shape)

    s.node("HMDStereo", "CanvasLayer", ".", script=stereo, source_camera='NodePath("../Ship/Head/Camera3D")')
    s.save("main.tscn")


if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    if only in ("", "objects"):
        make_objects()
    if only in ("", "sections"):
        make_sections()
        make_canyon_sections()
    if only in ("", "main"):
        make_main()

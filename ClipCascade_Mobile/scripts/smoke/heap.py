"""Who still holds an object: heap.py <file.hprof> <class name>... (only for work on a leak)"""
import struct, sys
from collections import deque
data = open(sys.argv[1], "rb").read()
pos = data.index(b"\0") + 1
ids = struct.unpack_from(">I", data, pos)[0]; pos += 12
assert ids == 4
SIZE = {2: 4, 4: 1, 5: 2, 6: 4, 7: 8, 8: 1, 9: 2, 10: 4, 11: 8}
strings, class_names, classes, instances, arrays, roots = {}, {}, {}, {}, {}, {}
def u4(at): return struct.unpack_from(">I", data, at)[0]
def u2(at): return struct.unpack_from(">H", data, at)[0]
def heap(at, end):
    plain = {0x05: 4, 0x07: 4, 0x89: 4, 0x8a: 4, 0x8b: 4, 0x8c: 4, 0x8d: 4, 0x90: 4, 0xff: 4, 0x01: 8, 0x04: 8, 0x06: 8, 0x02: 12, 0x03: 12, 0x08: 12, 0x8e: 12}
    while at < end:
        tag = data[at]; at += 1
        if tag == 0xfe: at += 8
        elif tag in plain:
            if tag not in (0x90, 0x8c, 0x8a): roots.setdefault(u4(at), tag)
            at += plain[tag]
        elif tag == 0x20:
            me, parent = u4(at), u4(at + 8); at += 4 + 4 + 4 * 6 + 4
            for _ in range(1): count = u2(at); at += 2
            for _ in range(count): at += 2; kind = data[at]; at += 1 + SIZE[kind]
            statics = []; count = u2(at); at += 2
            for _ in range(count):
                name, kind = u4(at), data[at + 4]; at += 5
                if kind == 2: statics.append((name, u4(at)))
                at += SIZE[kind]
            fields = []; count = u2(at); at += 2
            for _ in range(count): fields.append((u4(at), data[at + 4])); at += 5
            classes[me] = (parent, statics, fields)
        elif tag == 0x21:
            me, kind, size = u4(at), u4(at + 8), u4(at + 12); instances[me] = (kind, at + 16); at += 16 + size
        elif tag == 0x22:
            me, count = u4(at), u4(at + 8); arrays[me] = (u4(at + 12), at + 16, count); at += 16 + 4 * count
        elif tag == 0x23: at += 13 + u4(at + 8) * SIZE[data[at + 12]]
        elif tag == 0xc3: at += 13
        else: raise SystemExit(f"unknown tag {tag:x} at {at}")
while pos < len(data):
    tag, length = data[pos], u4(pos + 5); pos += 9
    if tag == 1: strings[u4(pos)] = data[pos + 4:pos + length].decode(errors="replace")
    elif tag == 2: class_names[u4(pos + 4)] = u4(pos + 12)
    elif tag in (0x0c, 0x1c): heap(pos, pos + length)
    pos += length
name_of = lambda c: strings.get(class_names.get(c), "?")
def kinds(c):
    while c in classes: yield name_of(c); c = classes[c][0]
def refs(me):
    if me in instances:
        kind, at = instances[me]; c = kind; weak = any(n in ("java.lang.ref.WeakReference", "java.lang.ref.SoftReference", "java.lang.ref.PhantomReference", "java.lang.ref.FinalizerReference") for n in kinds(kind))
        while c in classes:
            for name, type_ in classes[c][2]:
                if type_ == 2:
                    label = strings.get(name, "?")
                    if not (weak and label in ("referent", "next", "prev", "head")): yield label, u4(at)
                at += SIZE[type_]
            c = classes[c][0]
    elif me in arrays:
        kind, at, count = arrays[me]
        for i in range(count): yield f"[{i}]", u4(at + 4 * i)
    elif me in classes:
        for name, to in classes[me][1]: yield "static " + strings.get(name, "?"), to
def show(me): return name_of(instances[me][0]) if me in instances else "array" if me in arrays else "class " + name_of(me)
came = {r: None for r in roots}; queue = deque(roots)
for c in classes:
    if c not in came: came[c] = None; queue.append(c)
while queue:
    me = queue.popleft()
    for label, to in refs(me):
        if to and to not in came: came[to] = (me, label); queue.append(to)
for wanted in sys.argv[2:]:
    found = [i for i, (kind, _) in instances.items() if wanted in name_of(kind)]
    print(f"LEAK {wanted}: {len(found)}, reachable {sum(i in came for i in found)}")
    for me in [i for i in found if i in came][:8]:
        path = []; at = me
        while came[at]: path.append(f"{show(came[at][0])}.{came[at][1]}"); at = came[at][0]
        print("LEAK   root", hex(roots.get(at, 0)), " > ".join(reversed(path))[-1500:])

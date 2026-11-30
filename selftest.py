"""Rychly test logiky (bez Windowsu a bez GUI). Bezi aj v CI pred zostavenim .exe."""
import sys

sys.argv = ["selftest", "--demo"]
import gpu_undervolt as g  # noqa: E402


def changed(a, b):
    return {o: (g.u16(a, o), g.u16(b, o)) for o in range(0, len(a), 2) if a[o:o + 2] != b[o:o + 2]}


def raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


# jazyky: rovnaka sada klucov
assert set(g.STR["sk"]) == set(g.STR["en"]), set(g.STR["sk"]) ^ set(g.STR["en"])

base = g._unpack(g.REPO_B64)
cal = dict(g.CALIB_DEFAULT)
assert g.STOCK == {"mv": 1050, "pl": 50, "clk": 1450}, g.STOCK
assert g.read_fields(base) == {"mv": 810, "pl": 45, "clk": 1400}
assert g.apply_fields(base, 810, 45, 1400, cal) == base                          # bez zmeny = identita
assert changed(base, g.apply_fields(base, 785, 45, 1400, cal)) == {              # -25 mV (overene na realnych exportoch)
    238: (810, 785), 246: (810, 785), 254: (810, 785), 590: (3250, 3150)}
assert changed(base, g.apply_fields(base, 810, 40, 1300, cal)) == {              # power limit + takt
    494: (45, 40), 510: (45, 40), 816: (1400, 1300)}
assert changed(base, g.apply_fields(base, 810, 55, 1500, cal)) == {              # OC hranice povolene
    494: (45, 55), 510: (45, 55), 816: (1400, 1500)}

# nekalibrovane napatie sa odmietne, kalibrovane (zachytene) sa prijme
assert raises(g.apply_fields, base, 835, 45, 1400, cal)
t835 = bytearray(base)
for o in g.V_OFFS:
    g.put16(t835, o, 835)
g.put16(t835, g.LINK_OFF, 3350)                                                   # umela hodnota pre test
mv, v = g.capture_point(bytes(t835), base)
assert (mv, v) == (835, 3350)
cal[mv] = v
assert g.apply_fields(base, 835, 45, 1400, cal)[g.LINK_OFF:g.LINK_OFF + 2] == (3350).to_bytes(2, "little")

# zachytenie odmietne tabulku s cudzimi zmenami / mimo rozsah
bad = bytearray(t835)
bad[1170] ^= 1                                                                    # krivka AVFS
assert raises(g.capture_point, bytes(bad), base)
oor = bytearray(base)
for o in g.V_OFFS:
    g.put16(oor, o, 1000)
assert raises(g.capture_point, bytes(oor), base)

# hranice
for args in ((810, 56, 1400), (810, 29, 1400), (810, 45, 1550), (810, 45, 1425), (1050, 45, 1400), (700, 45, 1400)):
    assert raises(g.apply_fields, base, *args, cal), args
assert raises(g.read_fields, base[:-1])
g.LANG = "en"
assert "calibrated" in g.tr("e_mv", mv=835)
print("selftest OK")

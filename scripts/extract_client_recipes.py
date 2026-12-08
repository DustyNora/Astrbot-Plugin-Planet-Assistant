"""Extract recipe names and material rules from the supplied Windows client.

Offline and read-only; does not collect accounts, telemetry, or raw assets.
"""

import argparse
import json
import mmap
import re
import struct
from pathlib import Path

REVISION = 1774107
DATA_FILE = "Persistent/GenerateAssets/ed.obb"
# These are root fields in this build's binary, not the catalog export's table IDs.
MATERIAL_TABLE = 125
NAME_TABLE = 127
# Verified UTF-8 masks for the string lengths used in these two tables.
KEYS = {
    9: "5e0235015e0135025e",
    10: "5d0235015d5d0135025d",
    12: "5b0235015b02025b0135025b",
    13: "5a0235015a025a025a0135025a",
    15: "580235015802355835025801350258",
    16: "47023501470235010135024701350247",
    18: "450235014502350145450135024501350245",
    19: "44023501440235014444440135024401350244",
    21: "420235014202350142024202420135024201350242",
    24: "4f0235014f0235014f0235010135024f0135024f0135024f",
    27: "4c0235014c0235014c0235014c4c4c0135024c0135024c0135024c",
    30: "490235014902350149023501490235350249013502490135024901350249",
    55: "60023501600235016002350160023501600235016002350160023560350260013502600135026001350260013502600135026001350260",
}
FIXED_NAMES = {
    2000050: "肉",
    2000051: "蛋",
    2000052: "奶",
    30161: "苹果",
    30169: "李子",
    30265: "牛油果",
    30266: "芒果",
    30267: "仙人掌果",
    30268: "竹笋",
}
COOKERS = {2: "煮锅", 4: "烤箱", 5: "榨汁机"}
GRADES = {1: "B", 2: "A", 3: "S"}


def extract(data):
    def u32(pos):
        return struct.unpack_from(">I", data, pos)[0] ^ 0x53020253

    def u16(pos):
        return struct.unpack_from(">H", data, pos)[0] ^ 0x5555

    def vtable(row):
        delta = u32(row)
        return row - (delta if delta < 2**31 else delta - 2**32)

    def fields(row):
        t = vtable(row)
        return {
            i: row + off
            for i in range((u16(t) - 4) // 2)
            if (off := u16(t + 4 + 2 * i))
        }

    def pointer(pos):
        return pos + u32(pos)

    def table(index, size):
        root = fields(u32(0))
        vec = pointer(fields(pointer(root[index]))[0])
        if u32(vec) != size:
            raise ValueError(f"Unexpected size in client table {index}")
        return [pointer(pos) for pos in range(vec + 4, vec + 4 * (size + 1), 4)]

    def text(field):
        pos = pointer(field)
        size = u32(pos)
        key = bytes.fromhex(KEYS[size])
        raw = data[pos + 4 : pos + 4 + (size + 3) // 4 * 4][::-1][-size:]
        return bytes(a ^ b for a, b in zip(raw, key, strict=True)).decode().strip()

    names = {}
    for row in table(NAME_TABLE, 164):
        field = fields(row)
        rid = u32(field[0])
        name = text(field[1])
        if rid in names or not re.fullmatch(r"[\u4e00-\u9fff]{2,12}", name):
            raise ValueError(f"Unexpected recipe name for {rid}")
        names[rid] = name

    records = {}
    for row in table(MATERIAL_TABLE, 235):
        field = fields(row)
        rid = u32(field[0])
        if not 2100000 <= rid < 2150000:
            continue
        # 108-byte layouts have no explicit ingredients (e.g. feasts).
        if u16(vtable(row)) not in {112, 122}:
            continue
        output = u32(field[4])
        if not 2000000 <= output < 2050000 or rid in records:
            raise ValueError(f"Unexpected dish row {rid}")
        materials = []
        for start in (23, 28, 33, 38):
            qty = u32(field[start + 3]) if start + 3 in field else 1
            if start in field:
                rule = text(field[start])
                if not re.fullmatch(
                    r"食材_[\u4e00-\u9fff]+(?:[&|]食材_[\u4e00-\u9fff]+)*", rule
                ):
                    raise ValueError(f"Unexpected recipe rule in {rid}")
                materials.append({"kind": "tag", "rule": rule, "quantity": qty})
            elif start + 1 in field and (fixed := u32(field[start + 1])):
                materials.append(
                    {
                        "kind": "fixed",
                        "id": fixed,
                        "name": FIXED_NAMES[fixed],
                        "quantity": qty,
                    }
                )
        if not materials:
            raise ValueError(f"No material rules for {rid}")
        records[rid] = {
            "type": "dish",
            "recipeId": rid,
            "outputId": output,
            **({"name": names[rid]} if rid in names else {}),
            "cooker": COOKERS[u32(field[19])],
            "quality": GRADES[u32(field[16])],
            **({"cookingLevel": u32(field[54])} if 54 in field else {}),
            "materials": materials,
        }
    unresolved = [rid for rid, row in records.items() if not row.get("name")]
    if len(records) != 154 or unresolved != [2140101]:
        raise ValueError(
            f"Unexpected recipe coverage: {len(records)} rules, unmapped {unresolved}"
        )
    return [records[rid] for rid in sorted(records)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="PetitPlanet_Data directory")
    parser.add_argument("output", type=Path, help="Output JSON file")
    args = parser.parse_args()
    metadata = json.loads(
        (args.root / "Persistent/Temp/data_revision.json").read_text()
    )
    if (
        metadata.get("revision") != REVISION
        or metadata.get("platform") != "StandaloneWindows64"
    ):
        parser.error("Unsupported client build; verify table layout first")
    with (
        (args.root / DATA_FILE).open("rb") as file,
        mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data,
    ):
        snapshot = {
            "branch": metadata["branch"],
            "revision": REVISION,
            "platform": metadata["platform"],
            "tables": {"materials": MATERIAL_TABLE, "names": NAME_TABLE},
            "recipes": extract(data),
        }
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(snapshot, file, ensure_ascii=False, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()

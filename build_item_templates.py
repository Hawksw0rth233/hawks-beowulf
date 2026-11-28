import hashlib
import json
from copy import deepcopy
from pathlib import Path

SPT = Path("E:/SPT 4.1.6/SPT_Runtime")
OUT = Path(__file__).parent / "Staging/db/CustomItems"
GUID = "team.aminus.beowulf"

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def item_id(name):
    return hashlib.sha256(f"{GUID}/{name}".encode()).hexdigest()[:24]

db = SPT / "SPT_Data/database/templates"
templates = read(db / "items.json")
handbook = {row["Id"]: row for row in read(db / "handbook.json")["Items"]}
ammo = read(SPT / "user/mods/LotsOfAmmo/db/CustomItems/ammo_127x42_beowulf.json")
calibers = {row["overrideProperties"]["Caliber"] for row in ammo.values()}
assert calibers == {"Caliber127x42"}
default_round = "6643eb33e6a42c5684471906"
assert default_round in ammo

def restrict(slot, allowed):
    for row in slot["_props"]["filters"]:
        row["Filter"] = list(allowed)
        row.pop("ExcludedFilter", None)

def retarget(slots, owner):
    slots = deepcopy(slots)
    for slot in slots:
        slot["_id"] = item_id(owner + "/" + slot["_name"])
        slot["_parent"] = item_id(owner)
    return slots

def slot(slots, name):
    return next(entry for entry in slots if entry["_name"] == name)

items = {}
price_percent = {"lower": 150, "upper": 180, "barrel": 200}
def add(key, donor, title, short, description, overrides):
    price = (handbook[donor]["Price"] * price_percent.get(key, 100) + 50) // 100
    items[item_id(key)] = {
        "itemTplToClone": donor, "parentId": templates[donor]["_parent"],
        "handbookParentId": handbook[donor]["ParentId"],
        "handbookPriceRoubles": price,
        "fleaPriceRoubles": price, "addtoTraders": False,
        "locales": {"en": {"name": title, "shortName": short, "description": description}},
        "overrideProperties": {"ExaminedByDefault": True, **overrides},
    }

def prefab(key):
    return {"path": f"hawks_beowulf_{key}.bundle", "rcid": ""}

lower, upper, barrel, gas, mag = (
    "5447a9cd4bdc2dbd208b4567", "55d355e64bdc2d962f8b4569", "55d3632e4bdc2d972f8b4569",
    "56eabcd4d2720b66698b4574", "5448c1d04bdc2dff2f8b4569",
)
lower_slots = retarget(templates[lower]["_props"]["Slots"], "lower")
restrict(slot(lower_slots, "mod_reciever"), [item_id("upper")])
restrict(slot(lower_slots, "mod_magazine"), [item_id("magazine")])
chambers = retarget(templates[lower]["_props"]["Chambers"], "lower")
restrict(chambers[0], ammo)
add("lower", lower, "Alexander Arms .50 Beowulf", "Beowulf",
    "The lower receiver of the Alexander Arms .50 Beowulf. It houses the fire-control assembly and magazine well. The rifle follows the familiar AR layout.",
    {"Prefab": prefab("lower"), "Slots": lower_slots, "Chambers": chambers, "ammoCaliber": "Caliber127x42",
     "defAmmo": default_round, "defMagType": item_id("magazine"),
     "weapFireType": ["single", "fullauto"], "bFirerate": 628, "SingleFireRate": 628,
     "Ergonomics": templates[lower]["_props"]["Ergonomics"] - 10, "RecoilForceUp": 143.55, "RecoilForceBack": 418.5, "RecoilCamera": 0.08})
upper_slots = retarget(templates[upper]["_props"]["Slots"], "upper")
restrict(slot(upper_slots, "mod_barrel"), [item_id("barrel")])
add("upper", upper, "Alexander Arms .50 Beowulf upper receiver", "Beowulf Upper",
    "The Alexander Arms .50 Beowulf upper receiver carries the barrel assembly and guides the bolt carrier. It features a Picatinny optics rail and a right-side forward assist.",
    {"Slots": upper_slots, "Prefab": prefab("upper")})
barrel_slots = retarget([slot(templates[barrel]["_props"]["Slots"], "mod_gas_block")], "barrel")
restrict(barrel_slots[0], [item_id("gas_block")])
add("barrel", barrel, "Alexander Arms .50 Beowulf barrel", "Beowulf Barrel",
    "A dedicated .50 Beowulf barrel assembly with a gas tube and an integral Tank muzzle brake. The squared brake gives the assembly its distinctive profile.",
    {"Slots": barrel_slots, "Prefab": prefab("barrel"), "ExtraSizeLeft": 3, "CenterOfImpact": 0.04857863})
add("gas_block", gas, "Alexander Arms .50 Beowulf gas block", "Beowulf Gas Block",
    "A compact gas block for the .50 Beowulf barrel assembly. It sits beneath the handguard and connects the barrel's gas port to the gas tube.", {"Prefab": prefab("gas_block")})
cartridges = retarget(templates[mag]["_props"]["Cartridges"], "magazine")
restrict(cartridges[0], ammo)
assert cartridges[0]["_max_count"] == 20
add("magazine", mag, "Alexander Arms .50 Beowulf 20-round magazine", "Beowulf 20",
    "A polymer magazine for the .50 Beowulf rifle. This 20-round model has a textured body and a .50 BEOWULF marking on the floorplate.",
    {"Cartridges": cartridges, "Prefab": prefab("magazine"), "Width": 1, "Height": 2})

OUT.mkdir(parents=True, exist_ok=True)
(OUT / "beowulf.json").write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")
print(f"Staged {len(items)} templates and checked {len(ammo)} ammunition references.")

globals_data = read(SPT / "SPT_Data/database/globals.json")
original = globals_data["ItemPresets"]["5af08cf886f774223c269184"]["_items"]
replacements = {"mod_reciever": "upper", "mod_magazine": "magazine",
                "mod_barrel": "barrel", "mod_gas_block": "gas_block"}
preset = []
for node in original:
    name = node.get("slotId")
    if name == "mod_muzzle":
        continue
    row = {"id": item_id("preset/" + node["_id"]), "tpl": node["_tpl"]}
    if name is None:
        row["tpl"] = item_id("lower")
    else:
        row.update(parent=item_id("preset/" + node["parentId"]), slot=name)
        if name in replacements:
            row["tpl"] = item_id(replacements[name])
    preset.append(row)
(OUT.parents[1] / "beowulf-preset.json").write_text(
    json.dumps({"id": item_id("preset"), "weapon": item_id("lower"), "name": "Incredible", "items": preset}, indent=2) + "\n",
    encoding="utf-8",
)

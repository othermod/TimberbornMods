#!/usr/bin/env python3
"""Writes the Small Well's six blueprints, their template collections and its recipe.

Run from the mod root after tools/build_small_model.py:

    python3 tools/make_small_blueprints.py

Each blueprint starts as a copy of the faction's Deep Well blueprint: the same
specs and construction setup, with the footprint, cost, recipe, name and model
replaced. The single block is the faction's Lumberjack Flag's base block,
ground-only and with its top left unoccupied so a platform can be built on
top; the construction stage is the flag's, the vanilla 1x1 workshop.
"""

import copy
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import build_small_model as small  # noqa: E402

VANILLA = ROOT.parent / "decomp" / "vanilla-bp"
FLAG = str(VANILLA / "Buildings/Wood/LumberjackFlag/LumberjackFlag.{}.blueprint.json")
WELL = str(ROOT / "Buildings/Water/DeepWell/DeepWell.{}.blueprint.json")
COST = [{"Id": "Log", "Amount": 10}, {"Id": "Plank", "Amount": 10}]
SCIENCE = 250
LOOKS = {"Folktails": "Folktails", "LeafCoats": "Folktails", "Stardrifters": "Folktails",
         "IronTeeth": "IronTeeth", "Emberpelts": "IronTeeth", "Charcoal": "IronTeeth"}


def box(x, y, z, sx, sy, sz):
    return {"Center": {"X": x, "Y": y, "Z": z}, "Size": {"X": sx, "Y": sy, "Z": sz}}


def blueprint(faction, look):
    path = Path(WELL.format(faction))
    order = list(json.load(open(path)))
    b = json.load(open(path))
    flag = json.load(open(FLAG.format(look)))
    b["BuildingSpec"]["BuildingCost"] = COST
    b["BuildingSpec"]["ScienceCost"] = SCIENCE
    b["TemplateSpec"]["TemplateName"] = f"SmallWell.{faction}"
    b["ManufactorySpec"]["ProductionRecipeIds"] = ["Water.SmallWell"]
    b["TransformSlotInitializerSpec"]["Slots"][0]["Animation"] = "Sitting"
    blocks = b["BlockObjectSpec"]
    blocks["Size"] = {"X": 1, "Y": 1, "Z": 1}
    # top and corners unoccupied, as the Teleporter Station's block is, so a platform can be built on top
    blocks["Blocks"] = [dict(flag["BlockObjectSpec"]["Blocks"][0], MatterBelow="Ground", Occupations="Bottom, Path, Middle")]
    blocks["Entrance"] = {"HasEntrance": True, "Coordinates": {"X": 0, "Y": -1, "Z": 0}}
    b["PlaceableBlockObjectSpec"]["ToolOrder"] = 52
    b["PlaceableBlockObjectSpec"]["CustomPivot"] = {"HasCustomPivot": False, "Coordinates": {"X": 0.0, "Y": 0.0, "Z": 0.0}}
    b["BuildingAccessibleSpec"]["LocalAccess"] = {k: v / 3.0 for k, v in b["BuildingAccessibleSpec"]["LocalAccess"].items()}
    labeled = b["LabeledEntitySpec"]
    labeled["DisplayNameLocKey"] = "Building.SmallWell.DisplayName"
    labeled["DescriptionLocKey"] = "Building.SmallWell.Description"
    labeled["FlavorDescriptionLocKey"] = "Building.SmallWell.FlavorDescription"
    labeled["Icon"] = "Buildings/Water/SmallWell/SmallWellIcon"
    b["SmallWellSpec"] = {}
    finished = b["Children"]["#Finished"]
    finished["TimbermeshSpec"]["Model"] = f"Buildings/Water/SmallWell/SmallWell.{look}.Model"
    finished["CollidersSpec"]["BoxColliders"] = [box(*c) for c in small.colliders()]
    stage = flag["Children"]["#Unfinished"]["Children"]
    b["Children"]["#Unfinished"]["Children"] = {
        "ConstructionBase1x1#nested": stage["ConstructionBase1x1#nested"],
        "ConstructionStage0": {"TimbermeshSpec": {"Model": f"Buildings/Wood/LumberjackFlag/LumberjackFlag.{look}.ConstructionStage0.Model"},
                               "CollidersSpec": copy.deepcopy(stage["ConstructionStage0"]["CollidersSpec"])},
    }
    return {"SmallWellSpec" if k == "DeepWellSpec" else k: b["SmallWellSpec" if k == "DeepWellSpec" else k]
            for k in order}


def main():
    out = ROOT / "Buildings/Water/SmallWell"
    templates = ROOT / "TemplateCollections"
    for faction, look in LOOKS.items():
        name = f"SmallWell.{faction}"
        json.dump(blueprint(faction, look), open(out / f"{name}.blueprint.json", "w"), indent=2)
        collection = {"TemplateCollectionSpec": {"CollectionId": f"Buildings.{faction}",
                                                 "Blueprints": [f"Buildings/Water/SmallWell/{name}.blueprint"]}}
        json.dump(collection, open(templates / f"TemplateCollection.Buildings.{faction}.SmallWell.blueprint.json", "w"), indent=2)
    recipe = json.load(open(ROOT / "Recipes/Recipe.Water.DeepWell.blueprint.json"))
    recipe["RecipeSpec"].update(Id="Water.SmallWell", CycleDurationInHours=0.66, CyclesCapacity=10)
    json.dump(recipe, open(ROOT / "Recipes/Recipe.Water.SmallWell.blueprint.json", "w"), indent=2)
    print("wrote 6 blueprints, 6 template collections, 1 recipe")


if __name__ == "__main__":
    main()

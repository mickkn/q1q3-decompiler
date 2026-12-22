"""
:File:      q1q3/entities.py

:Details:   Maps Quake III gameplay entities and utility brush contents to
            Quake equivalents, reporting unsupported behavior for review.

:Date:      2026-12-22
:Author:    Mick K
"""

from .assets import Assets, material
from .mapfile import Entity
from .model import Report
from .textures import NONPLAYER_CLIP, VOLUME_ONLY

CLASS_MAP = {
    "weapon_machinegun": "weapon_nailgun",
    "weapon_shotgun": "weapon_supershotgun",
    "weapon_plasmagun": "weapon_nailgun",
    "weapon_railgun": "weapon_supernailgun",
    "weapon_bfg": "weapon_lightning",
    "ammo_bullets": "item_spikes",
    "ammo_shells": "item_shells",
    "ammo_rockets": "item_rockets",
    "ammo_grenades": "item_rockets",
    "ammo_cells": "item_cells",
    "ammo_lightning": "item_cells",
    "ammo_slugs": "item_spikes",
    "ammo_bfg": "item_cells",
    "item_armor_shard": "item_armor1",
    "item_armor_combat": "item_armor2",
    "item_armor_body": "item_armorInv",
    "item_quad": "item_artifact_super_damage",
    "item_enviro": "item_artifact_envirosuit",
    "item_invis": "item_artifact_invisibility",
    "item_health_small": "item_health",
    "item_health_large": "item_health",
    "item_health_mega": "item_health",
    "info_player_intermission": "info_intermission",
    "misc_teleporter_dest": "info_teleport_destination",
    "target_position": "info_notnull",
}
PRESERVE = {
    "worldspawn", "info_player_start", "info_player_deathmatch",
    "info_teleport_destination", "info_notnull", "info_intermission",
    "weapon_rocketlauncher", "weapon_grenadelauncher", "weapon_lightning",
    "weapon_nailgun", "weapon_supernailgun", "weapon_supershotgun",
    "item_health", "item_shells", "item_spikes", "item_rockets", "item_cells",
    "item_armor1", "item_armor2", "item_armorInv",
    "item_artifact_super_damage", "item_artifact_envirosuit",
    "item_artifact_invisibility", "item_artifact_invulnerability",
    "light", "light_spot", "func_door", "func_button", "func_plat",
    "func_wall", "trigger_multiple", "trigger_once", "trigger_teleport",
    "trigger_hurt", "trigger_push", "trigger_relay", "trigger_counter",
}
KEYS = {
    "classname", "origin", "angle", "target", "targetname", "message",
    "speed", "wait", "delay", "dmg", "health", "sounds", "lip", "height",
    "style", "light", "_color", "mangle", "count", "killtarget",
}
MOVER_KEYS = {"speed", "wait", "delay", "dmg", "health", "sounds", "lip", "height"}


def convert_entities(entities: list[Entity], report: Report, assets: Assets) -> list[Entity]:
    result = []
    world = entities[0]
    for index, entity in enumerate(entities):
        source = entity.properties.get("classname", "")
        label = f"{index}: {source} at {entity.properties.get('origin', '(brush)')}"
        kept_brushes = []
        for brush in entity.brushes:
            names = {material(face.texture) for face in brush.faces}
            neutral = {"common/nodraw", "common/caulk"}
            if names & NONPLAYER_CLIP and names <= NONPLAYER_CLIP | neutral:
                report.warn("nonplayer_clip", "Bot/weapon-only clip brushes were removed; QuakeWorld collision differs.", label)
                continue
            clip_names = {
                name for name in names
                if name in {"common/clip", "common/playerclip", "common/full_clip"}
                or (name in assets.shaders and "playerclip" in assets.shaders[name].surfaceparms)
            }
            volume_names = {
                name for name in names
                if name in VOLUME_ONLY or (
                    name in assets.shaders and assets.shaders[name].surfaceparms & {"nonsolid", "fog", "areaportal", "nodrop"}
                    and not assets.shaders[name].surfaceparms & {"water", "lava", "slime", "playerclip", "trigger"}
                    and name not in clip_names
                )
            }
            if volume_names and names <= volume_names | neutral and not source.startswith("trigger_"):
                report.warn("nonsolid_volume", "Non-solid/fog/area-portal volumes were omitted, not converted into blocking solids.", label)
                continue
            liquid_names = {
                name for name in names
                if name in assets.shaders and assets.shaders[name].surfaceparms & {"water", "lava", "slime"}
            }
            if liquid_names and names <= liquid_names | neutral and names & neutral:
                liquid = sorted(liquid_names)[0]
                for face in brush.faces:
                    if material(face.texture) in neutral:
                        face.texture = liquid
                report.warn("liquid_volume", "Hidden sides were assigned the liquid material to preserve uniform Quake brush contents.", label)
            if clip_names and names <= clip_names | neutral:
                for face in brush.faces:
                    face.texture = "common/clip"
            if names and names <= {"common/origin", "origin"}:
                report.warn("origin_brush", "Editor origin brushes were removed; moving brush pivots need review.", label)
                continue
            kept_brushes.append(brush)
        entity.brushes = kept_brushes
        if source in ("func_group", "func_detail"):
            world.brushes.extend(entity.brushes)
            world.patches.extend(entity.patches)
            report.entities.append({"index": index, "source": source, "action": "merged_into_world"})
            continue
        if source not in PRESERVE and source not in CLASS_MAP:
            if entity.brushes or entity.patches:
                if source.startswith("trigger_"):
                    report.warn("unsupported_trigger", "Unsupported trigger geometry was omitted, not turned into a solid.", label)
                else:
                    world.brushes.extend(entity.brushes)
                    world.patches.extend(entity.patches)
                    report.warn("static_entity", "Unsupported brush entity was flattened to static world geometry.", label)
            else:
                report.warn("unsupported_entity", "Unsupported point entity was omitted; recreate its gameplay if needed.", label)
            report.entities.append({"index": index, "source": source, "action": "omitted_or_static"})
            continue
        properties = {}
        for key, value in entity.properties.items():
            if key in KEYS or (source == "worldspawn" and key in ("_sunlight", "_sun_mangle", "_sunlight_color")):
                properties[key] = value
            elif key not in ("wad", "spawnflags", "model"):
                report.warn("entity_key", "Source-specific entity keys were removed.", f"{label}: {key}={value}")
        if entity.properties.get("model", "").startswith("*"):
            report.warn("inline_model", "Inline model reference was removed; verify its exported brush geometry.", label)
        elif "model" in entity.properties:
            report.warn("external_model", "External model rendering is not supported by stock QuakeWorld.", label)
        if "angles" in entity.properties:
            angles = entity.properties["angles"].split()
            if len(angles) == 3:
                properties["angle"] = angles[1]
                report.warn("entity_angles", "Only entity yaw is retained; pitch and roll need review.", label)
        target = CLASS_MAP.get(source, source)
        properties["classname"] = target
        flags = {"item_health_small": "1", "item_health_mega": "2"}.get(source)
        if flags:
            properties["spawnflags"] = flags
        if entity.properties.get("spawnflags", "0") != "0":
            report.warn("spawnflags", "Q3 spawnflags were cleared; Quake uses different meanings.", label)
        if source in CLASS_MAP:
            report.warn("entity_mapping", "Entity was mapped to a Quake equivalent; placement, balance and quantities need review.",
                        f"{source} -> {target}")
        if source.startswith(("func_", "trigger_")):
            report.warn("brush_gameplay", "Moving brushes and triggers need in-engine verification; Q3 behavior is not equivalent.", label)
        if source == "trigger_push":
            report.warn("jump_pad", "Q3 jump-pad targets do not define Quake push velocity. Set angle and speed manually.", label)
            properties.pop("target", None)
        if source == "light_spot":
            properties["classname"] = "light"
            report.warn("spotlight", "Spotlight orientation/falloff needs review with ericw light.", label)
        if source.startswith(("weapon_", "ammo_", "item_")):
            for key in MOVER_KEYS | {"target", "targetname"}:
                properties.pop(key, None)
        entity.properties = properties
        result.append(entity)
        report.entities.append({"index": index, "source": source, "target": properties["classname"], "action": "converted"})
    targets = {entity.properties["targetname"] for entity in result if "targetname" in entity.properties}
    for entity in result:
        target = entity.properties.get("target")
        if target and target not in targets:
            report.warn("broken_target", "Entity target has no surviving targetname; repair this gameplay chain.",
                        f"{entity.properties['classname']}: {target}")
        if entity.properties["classname"] == "trigger_teleport" and not target:
            report.warn("broken_target", "Teleport trigger has no destination target.")
    return result

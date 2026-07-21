from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.adapter import AdapterService
from app.roadnet_asset import build_uploaded_roadnet_asset
from app.scene_map import build_scene_map_config, validate_spatial_binding


class SceneMapContractTest(unittest.TestCase):
    def test_adapter_injects_runtime_web_map_without_mutating_asset(self) -> None:
        outer = self

        class Store:
            @staticmethod
            def get_sumo_runtime_map_config(scene_id: int) -> dict:
                outer.assertEqual(scene_id, 9)
                return {
                    "webMap": {"lanesUrl": "/runtime/lanes.geojson", "bounds": [-1, -1, 1, 1]},
                    "junctions": [{"junctionId": "J9", "position": {"lng": 0, "lat": 0}}],
                    "stations": [{"stationId": "stop-1", "position": {"lng": 0.5, "lat": 0}}],
                }

        asset = {"key": "legacy-sumo", "laneLines": []}
        service = AdapterService.__new__(AdapterService)
        service.store = Store()
        merged = service._scene_map_roadnet_asset(9, asset)

        self.assertEqual(merged["webMap"]["lanesUrl"], "/runtime/lanes.geojson")
        self.assertEqual(merged["runtimeJunctions"][0]["junctionId"], "J9")
        self.assertEqual(merged["runtimeStations"][0]["stationId"], "stop-1")
        self.assertNotIn("webMap", asset)

    def test_wgs84_geojson_keeps_source_coordinates(self) -> None:
        payload = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"id": "road-1", "name": "测试道路"},
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[121.421, 31.201], [121.422, 31.202]],
                    },
                }
            ],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "road.geojson"
            path.write_text(json.dumps(payload), encoding="utf-8")
            asset = build_uploaded_roadnet_asset(path, "road", "测试路网", "geojson", "auto", "")
        self.assertEqual(asset["schemaVersion"], 2)
        self.assertEqual(asset["coordinateReference"]["kind"], "wgs84")
        coordinates = asset["mapSources"]["roads"]["features"][0]["geometry"]["coordinates"]
        self.assertEqual(coordinates[0], [121.421, 31.201])

    def test_local_opennet_uses_explicit_display_transform(self) -> None:
        payload = {
            "lanes": [
                {
                    "id": "lane-A",
                    "centerLine": [[1000, 2000], [1100, 2050]],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "road.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            asset = build_uploaded_roadnet_asset(path, "local", "局部路网", "opennet", "auto", "")
        config = build_scene_map_config(
            _scene(asset["key"]),
            asset,
            [],
            [],
            [],
            {},
        )
        self.assertEqual(config["coordinateReference"]["kind"], "local")
        self.assertEqual(config["displayTransform"]["type"], "affine")
        self.assertTrue(config["sources"]["roads"]["features"])
        self.assertEqual(config["capabilities"]["nodeDisplayMode"], "always")

    def test_legacy_asset_is_wrapped_without_fake_devices(self) -> None:
        asset = {
            "key": "legacy",
            "name": "旧路网",
            "viewport": {"width": 1100, "height": 620, "padding": 54},
            "laneLines": [{"id": "line-1", "lane_id": "lane-1", "kind": "center", "points": [[0, 0], [1100, 620]]}],
            "laneAreas": [],
            "triggerAreas": [],
            "focusPoints": [{"id": "J1", "name": "J1", "pin": 1, "x": 550, "y": 310}],
            "primaryPath": [[0, 0], [1100, 620]],
        }
        config = build_scene_map_config(
            _scene("legacy", devices=[{"id": "camera-1", "name": "相机", "type": "摄像头"}]),
            asset,
            [{"id": "camera-1", "name": "相机", "type": "摄像头"}],
            [],
            [],
            {},
        )
        self.assertEqual(config["status"]["unboundDeviceCount"], 1)
        self.assertEqual(config["features"]["devices"]["features"], [])
        self.assertEqual(config["sources"]["nodes"]["features"][0]["properties"]["sourceId"], "J1")

    def test_sumo_web_map_uses_authoritative_bounds(self) -> None:
        asset = {
            "key": "sumo",
            "name": "SUMO",
            "viewport": {"width": 1100, "height": 620, "padding": 54},
            "laneLines": [],
            "laneAreas": [],
            "triggerAreas": [],
            "focusPoints": [],
            "primaryPath": [],
            "webMap": {
                "engine": "maplibre",
                "coordinateSystem": "wgs84",
                "lanesUrl": "/roadnets/lanes.geojson",
                "nodesUrl": "/roadnets/nodes.geojson",
                "devicesUrl": "/roadnets/devices.json",
                "bounds": [121.0, 31.0, 121.2, 31.2],
            },
        }
        config = build_scene_map_config(_scene("sumo"), asset, [], [], [], {})
        self.assertEqual(config["bounds"], [121.0, 31.0, 121.2, 31.2])

    def test_local_sumo_scene_uses_web_map_transform_and_world_station_position(self) -> None:
        asset = {
            "key": "sumo-local",
            "name": "SUMO local",
            "coordinateReference": {"kind": "local", "units": "m"},
            "viewport": {"width": 1100, "height": 620},
            "mapSources": {
                "roads": {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {"type": "LineString", "coordinates": [[0, 0], [1100, 620]]},
                            "properties": {},
                        }
                    ],
                }
            },
            "webMap": {
                "engine": "maplibre",
                "coordinateSystem": "local",
                "lanesUrl": "/roadnets/lanes.geojson",
                "nodesUrl": "/roadnets/nodes.geojson",
                "bounds": [-0.04, -0.02, 0.04, 0.02],
                "projection": {"convBoundary": [0, 0, 100, 50]},
            },
            "virtualStations": [
                {
                    "id": "upstream",
                    "sourceId": "upstream",
                    "name": "上游虚拟站",
                    "laneId": "41_0",
                    "worldPosition": {"x": 75, "y": 25},
                }
            ],
            "runtimeJunctions": [
                {
                    "junctionId": "J9",
                    "tlLogicId": "J9",
                    "movementLabel": "J9→J12 走廊方向",
                    "position": {"lng": 0.0, "lat": 0.0},
                }
            ],
        }
        config = build_scene_map_config(_scene("sumo-local"), asset, [], [], [], {})
        self.assertEqual(config["displayTransform"]["sourceBounds"], [0.0, 0.0, 100.0, 50.0])
        self.assertEqual(config["displayTransform"]["displayBounds"], [-0.04, -0.02, 0.04, 0.02])
        self.assertEqual(config["sources"]["roads"]["url"], "/roadnets/lanes.geojson")
        self.assertEqual(config["capabilities"]["nodeDisplayMode"], "selection-only")
        semantic_features = config["features"]["semanticObjects"]["features"]
        junction = next(item for item in semantic_features if item["properties"]["sourceId"] == "J9")
        station = next(item for item in semantic_features if item["properties"]["sourceId"] == "upstream")
        self.assertEqual(junction["properties"]["semanticRole"], "signal-junction")
        self.assertEqual(station["properties"]["elementType"], "stop")
        self.assertEqual(station["properties"]["semanticRole"], "virtual-bus-stop")
        self.assertEqual(station["properties"]["sourceId"], "upstream")
        self.assertAlmostEqual(station["geometry"]["coordinates"][0], 0.02)
        self.assertAlmostEqual(station["geometry"]["coordinates"][1], 0.0)

    def test_binding_validation_normalizes_geometry(self) -> None:
        asset = {
            "key": "local",
            "laneLines": [{"id": "line-1", "lane_id": "lane-1", "points": [[0, 0], [10, 0]]}],
            "laneAreas": [],
            "triggerAreas": [],
            "focusPoints": [],
            "coordinateReference": {"kind": "local", "units": "m"},
        }
        scene = _scene("local", devices=[{"id": "radar-1", "name": "雷达"}])
        binding = validate_spatial_binding(
            scene,
            asset,
            {
                "targetType": "device",
                "targetId": "radar-1",
                "roadnetElementType": "lane",
                "roadnetElementId": "lane-1",
                "position": {"coordinateSystem": "local", "x": 5, "y": 2},
                "coverageArea": {
                    "type": "Sector",
                    "coordinateSystem": "local",
                    "center": {"coordinateSystem": "local", "x": 5, "y": 2},
                    "radiusM": 80,
                    "bearingDeg": 370,
                    "angleDeg": 60,
                },
            },
        )
        self.assertEqual(binding["coverageArea"]["bearingDeg"], 10)
        with self.assertRaisesRegex(ValueError, "坐标系"):
            validate_spatial_binding(
                scene,
                asset,
                {
                    "targetType": "device",
                    "targetId": "radar-1",
                    "roadnetElementType": "coordinate",
                    "position": {"coordinateSystem": "wgs84", "lng": 121, "lat": 31},
                },
            )


def _scene(roadnet_id: str, devices=None):
    return {
        "id": 1,
        "name": "测试场景",
        "roadnetId": roadnet_id,
        "devices": devices or [],
        "dataSources": [],
        "semanticObjects": {},
    }


if __name__ == "__main__":
    unittest.main()

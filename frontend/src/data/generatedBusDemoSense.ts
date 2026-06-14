import type { SenseScenarioProfile } from './senseProfiles'

export const busDemoSenseProfile: SenseScenarioProfile = {
  "id": "bus-demo-vissim1",
  "roadnetFileName": "vissim1.net.xml",
  "roadnetFormat": "sumo",
  "title": "公交示范线早高峰",
  "subtitle": "基于早高峰流量、公交班次、站点与信控配时的走廊级感知联动。",
  "summaryCards": [
    {
      "label": "重点路口",
      "value": "9"
    },
    {
      "label": "信控路口",
      "value": "26"
    },
    {
      "label": "公交方向",
      "value": "10"
    },
    {
      "label": "入口流量",
      "value": "14204 veh/h"
    }
  ],
  "overview": {
    "signalCount": 26,
    "hotspotCount": 9,
    "busLineCount": 10,
    "busStopCount": 22,
    "routeCount": 12,
    "entryFlowTotalVph": 14204,
    "busDeparturesPerHour": 25.75
  },
  "hotspots": [
    {
      "id": "bus-demo-1",
      "sceneKey": "bus-demo-vissim1",
      "x": 936.049,
      "y": 136.438,
      "name": "胜竹路城北路",
      "pin": 1,
      "camera": "胜竹路城北路 主视角",
      "bev": "胜竹路城北路 BEV 融合",
      "summary": "总进口 1360 veh/h · 周期 240s · 8 相位",
      "demandVph": 1360,
      "signalCycle": 240,
      "signalOffset": 0,
      "phaseCount": 8,
      "phaseNames": [
        "EWS",
        "EWL",
        "SNS",
        "SNL"
      ],
      "busLines": [
        "12 上行",
        "12 下行",
        "22 上行",
        "22 下行",
        "61 上行",
        "61 下行",
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 0,
      "dominantApproach": "东进口",
      "dominantMovement": "东进口直行",
      "turnRatios": {
        "left": 0,
        "through": 100,
        "right": 0
      }
    },
    {
      "id": "bus-demo-3",
      "sceneKey": "bus-demo-vissim1",
      "x": 870.295,
      "y": 178.345,
      "name": "胜竹路盘安路",
      "pin": 2,
      "camera": "胜竹路盘安路 主视角",
      "bev": "胜竹路盘安路 BEV 融合",
      "summary": "总进口 358 veh/h · 周期 180s · 8 相位",
      "demandVph": 358,
      "signalCycle": 180,
      "signalOffset": 0,
      "phaseCount": 8,
      "phaseNames": [
        "EWS",
        "EWL",
        "SNS",
        "SNL"
      ],
      "busLines": [
        "12 上行",
        "12 下行",
        "22 上行",
        "22 下行",
        "61 上行",
        "61 下行",
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 2,
      "dominantApproach": "南进口",
      "dominantMovement": "南进口直行",
      "turnRatios": {
        "left": 29,
        "through": 61,
        "right": 10
      }
    },
    {
      "id": "bus-demo-5",
      "sceneKey": "bus-demo-vissim1",
      "x": 798.846,
      "y": 223.429,
      "name": "胜竹路胜辛路",
      "pin": 3,
      "camera": "胜竹路胜辛路 主视角",
      "bev": "胜竹路胜辛路 BEV 融合",
      "summary": "总进口 1429 veh/h · 周期 180s · 8 相位",
      "demandVph": 1429,
      "signalCycle": 180,
      "signalOffset": 0,
      "phaseCount": 8,
      "phaseNames": [
        "相位1",
        "相位2",
        "相位3",
        "相位4"
      ],
      "busLines": [
        "22 上行",
        "22 下行",
        "61 上行",
        "61 下行",
        "72 上行",
        "72 下行",
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 2,
      "dominantApproach": "南进口",
      "dominantMovement": "南进口直行",
      "turnRatios": {
        "left": 10,
        "through": 85,
        "right": 5
      }
    },
    {
      "id": "bus-demo-7",
      "sceneKey": "bus-demo-vissim1",
      "x": 744.634,
      "y": 253.374,
      "name": "胜竹路霍城路",
      "pin": 4,
      "camera": "胜竹路霍城路 主视角",
      "bev": "胜竹路霍城路 BEV 融合",
      "summary": "总进口 810 veh/h · 周期 150s · 8 相位",
      "demandVph": 810,
      "signalCycle": 150,
      "signalOffset": 0,
      "phaseCount": 8,
      "phaseNames": [
        "相位1",
        "相位2",
        "相位3",
        "相位4"
      ],
      "busLines": [
        "22 上行",
        "22 下行",
        "61 上行",
        "61 下行",
        "72 上行",
        "72 下行",
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 2,
      "dominantApproach": "北进口",
      "dominantMovement": "北进口直行",
      "turnRatios": {
        "left": 35,
        "through": 50,
        "right": 15
      }
    },
    {
      "id": "bus-demo-9",
      "sceneKey": "bus-demo-vissim1",
      "x": 618.978,
      "y": 326.905,
      "name": "胜竹西路世盛路",
      "pin": 5,
      "camera": "胜竹西路世盛路 主视角",
      "bev": "胜竹西路世盛路 BEV 融合",
      "summary": "总进口 900 veh/h · 周期 160s · 6 相位",
      "demandVph": 900,
      "signalCycle": 160,
      "signalOffset": 0,
      "phaseCount": 6,
      "phaseNames": [
        "相位1",
        "相位2",
        "相位3",
        "相位4"
      ],
      "busLines": [
        "22 上行",
        "22 下行",
        "72 上行",
        "72 下行",
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 2,
      "dominantApproach": "南进口",
      "dominantMovement": "南进口直行",
      "turnRatios": {
        "left": 0,
        "through": 55,
        "right": 45
      }
    },
    {
      "id": "bus-demo-16",
      "sceneKey": "bus-demo-vissim1",
      "x": 373.811,
      "y": 234.912,
      "name": "汇旺路和陈公路",
      "pin": 6,
      "camera": "汇旺路和陈公路 主视角",
      "bev": "汇旺路和陈公路 BEV 融合",
      "summary": "总进口 697 veh/h · 周期 150s · 8 相位",
      "demandVph": 697,
      "signalCycle": 150,
      "signalOffset": -16,
      "phaseCount": 8,
      "phaseNames": [
        "相位1",
        "相位2",
        "相位3",
        "相位4"
      ],
      "busLines": [
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 2,
      "dominantApproach": "南进口",
      "dominantMovement": "南进口直行",
      "turnRatios": {
        "left": 19,
        "through": 59,
        "right": 22
      }
    },
    {
      "id": "bus-demo-20",
      "sceneKey": "bus-demo-vissim1",
      "x": 223.482,
      "y": 335.667,
      "name": "汇旺路沪宜公路",
      "pin": 7,
      "camera": "汇旺路沪宜公路 主视角",
      "bev": "汇旺路沪宜公路 BEV 融合",
      "summary": "总进口 2186 veh/h · 周期 220s · 8 相位",
      "demandVph": 2186,
      "signalCycle": 220,
      "signalOffset": -69,
      "phaseCount": 8,
      "phaseNames": [
        "相位1",
        "相位2",
        "相位3",
        "相位4"
      ],
      "busLines": [
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 2,
      "dominantApproach": "北进口",
      "dominantMovement": "北进口直行",
      "turnRatios": {
        "left": 17,
        "through": 75,
        "right": 8
      }
    },
    {
      "id": "bus-demo-24",
      "sceneKey": "bus-demo-vissim1",
      "x": 221.945,
      "y": 450.322,
      "name": "百安公路恒飞路",
      "pin": 8,
      "camera": "百安公路恒飞路 主视角",
      "bev": "百安公路恒飞路 BEV 融合",
      "summary": "总进口 814 veh/h · 周期 150s · 6 相位",
      "demandVph": 814,
      "signalCycle": 150,
      "signalOffset": 7,
      "phaseCount": 6,
      "phaseNames": [
        "相位1",
        "相位2",
        "相位3",
        "相位4"
      ],
      "busLines": [
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 3,
      "dominantApproach": "西进口",
      "dominantMovement": "西进口左转",
      "turnRatios": {
        "left": 44,
        "through": 20,
        "right": 36
      }
    },
    {
      "id": "bus-demo-22",
      "sceneKey": "bus-demo-vissim1",
      "x": 166.847,
      "y": 373.357,
      "name": "汇旺路百安公路",
      "pin": 9,
      "camera": "汇旺路百安公路 主视角",
      "bev": "汇旺路百安公路 BEV 融合",
      "summary": "总进口 677 veh/h · 周期 150s · 8 相位",
      "demandVph": 677,
      "signalCycle": 150,
      "signalOffset": 0,
      "phaseCount": 8,
      "phaseNames": [
        "相位1",
        "相位2",
        "相位3",
        "相位4"
      ],
      "busLines": [
        "NEW 上行",
        "NEW 下行"
      ],
      "busStopCount": 2,
      "dominantApproach": "南进口",
      "dominantMovement": "南进口直行",
      "turnRatios": {
        "left": 0,
        "through": 77,
        "right": 23
      }
    }
  ]
}

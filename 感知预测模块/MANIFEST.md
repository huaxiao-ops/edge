# 感知预测模块整理包 MANIFEST

本清单记录整理包内所有文件、用途、来源和 SHA256。

## 本轮总启动入口

- Python 总入口：`run_full_prediction_module.py`
- Windows 一键脚本：`一键运行感知预测模块.bat`
- 最新完整运行结果：`示例与验证/总启动运行结果/20260625_181739`
- 一键运行场景：`示例与验证/一键运行场景`

## 文件清单

| 序号 | 相对路径 | 文件作用 | 来源路径 | 是否原样复制 | 文件大小(byte) | SHA256 | 推荐阅读优先级 |
|---:|---|---|---|---|---:|---|---:|
| 1 | `01_感知预测模块完整设计说明.md` | 模块说明文档 | 整理包新增/生成 | 否 | 914 | `e0b51c0e73c3e74d751fc4fb93ce6b79ea86390944965c370770dc1803fa9277` | 3 |
| 2 | `02_数学模型公式与参数逐项讲解.md` | 模块说明文档 | 整理包新增/生成 | 否 | 2190 | `3b5300f56554aaf692706e67c7dc70fc047234ee092604f1d6e5bf26adb49204` | 3 |
| 3 | `03_设备原始数据需求与算法派生结果边界.md` | 模块说明文档 | 整理包新增/生成 | 否 | 1419 | `2aa82ac9a1b0ea6b9a1085e6e6a91bc126f6be3d01c67135f3f72cde3236d07d` | 3 |
| 4 | `04_源代码文件指引与运行说明.md` | 模块说明文档 | 整理包新增/生成 | 否 | 4760 | `31b898a6115908129820ddfb85129d7d18a245416e15badb22ddfdb24baf179e` | 2 |
| 5 | `05_验证结果与当前能力边界.md` | 模块说明文档 | 整理包新增/生成 | 否 | 3361 | `43125ea98f78fc5f8e341c8a4f94f31867b3e468d1c870e7aae5c0d293be6a71` | 2 |
| 6 | `06_代码文件公式对应与发车至下游站完整运行详解.md` | 模块说明文档 | 整理包新增/生成 | 否 | 50329 | `abff7ee35f7175733e22d1e1f823deed9559da0844bf82fbad7bdd5acc71a9af` | 3 |
| 7 | `07_总启动代码与一键运行说明.md` | 总启动代码使用说明 | 整理包新增/生成 | 否 | 8288 | `c75f6637a550ed4074ed018f6a4a030fade6824b34df1db4890a0d4cd8b4009f` | 1 |
| 8 | `README_先看这里.md` | 整理包入口说明 | 整理包新增/生成 | 否 | 2785 | `329fdaa4f8342c13fe3360dc72e7eba122a4e0ff813ebe67878d1e9f73d88832` | 1 |
| 9 | `run_full_prediction_module.py` | 总启动 Python 入口 | 整理包新增/生成 | 否 | 60637 | `3bc9818b0b30cb0bfbb11960e995d7336aaee4163381895a72e28cc283aea811` | 1 |
| 10 | `一键运行感知预测模块.bat` | Windows 一键运行脚本 | 整理包新增/生成 | 否 | 665 | `e2caf0b3bf5df41aaf47b24cdba0f6a33dbfc9e2771e7c6faa435935ad8d5584` | 1 |
| 11 | `源代码/adapters/__init__.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 39 | `7630466157cb37d0978545383c95379d948fbdef4ab6f04074b969be81753ec7` | 3 |
| 12 | `源代码/adapters/csv_replay_input_adapter.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 1519 | `5009111e3290006ea8e7026f57639f2fa3c96ecb31def9a11dc6a3f9d0e19b27` | 3 |
| 13 | `源代码/adapters/field_device_input_adapter_stub.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 474 | `6e7d611099cdbddd2595dce7874a48494d9f883509eefd7d4319ba9e931eb8e8` | 3 |
| 14 | `源代码/adapters/sumo_dispatch_plan_adapter.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 1617 | `2311b03021266c57325e7fd53bef4b8c00924479e70544d6e0ef026733aa8273` | 3 |
| 15 | `源代码/adapters/sumo_input_adapter.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 20165 | `db1ebf4b6ee3570e5b876590bc3edcae13470f35b95d1a7f6e519b2c0b9eb2a3` | 3 |
| 16 | `源代码/adapters/topic4_dispatch_plan_adapter_stub.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 268 | `acc8cab665b5fb69faefe8b7d5bd254ba104bd52c5b0cb4aca210bb8d2bb6f64` | 3 |
| 17 | `源代码/build_v3_stage_c1_decoupled_prediction.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 76433 | `854bcbb0155a50d3904884bd4db5a8ca5449280a017de4fd98f86a6dc4a71fd7` | 3 |
| 18 | `源代码/core/__init__.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 164 | `2f6f574c5073bb946d41e7e2861a0390a593158fee50ce5c66f0bd0089aad14f` | 3 |
| 19 | `源代码/core/config.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 2366 | `3e115e8fb7a302cd40f1a0c934dbcd260d7b925096005fd21e481b14c2971fb9` | 3 |
| 20 | `源代码/core/headway_classifier.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 3176 | `32a4e305f03993143c312e3d8e42a5f0afbd6c019e6d7c3dc241b6e7763b1a22` | 3 |
| 21 | `源代码/core/models.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 9046 | `bfd5158ceb795ca57f3c8905e8188e73166f4e0a0e335f0a450d91dc850bb32d` | 3 |
| 22 | `源代码/core/prediction_core.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 14445 | `2e48a3e2781c83457dcddf187d23e486ee669e28612abc3f21cf13d47883c621` | 3 |
| 23 | `源代码/core/signal_scenario_predictor.py` | 整理包内源代码 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 6095 | `181edaddc91f8ce2cd109144dc339f3b822d8e647a854f8efe8c3d173eacd678` | 3 |
| 24 | `示例与验证/accuracy_report.md` | 模块说明文档 | 整理包新增/生成 | 否 | 1156 | `10eb14041bf729f1811332498609858fe28214bbcab0c4e52222142debc09e25` | 3 |
| 25 | `示例与验证/adapter_equivalence_report.md` | 模块说明文档 | 整理包新增/生成 | 否 | 361 | `7a7dcdc02305e7c6920c043150bbd7cdf898016877653f1eae302b93e235f299` | 3 |
| 26 | `示例与验证/canonical_input_stream.jsonl` | 整理包文件 | 整理包新增/生成 | 否 | 109022 | `0d31581dc779c91c47955e38e2f44893f7498b674dfdecb55a3b0074ee7ae91a` | 3 |
| 27 | `示例与验证/green_window_boundary_evaluation.csv` | 整理包文件 | 整理包新增/生成 | 否 | 8143 | `438784242b45febb0f5c593b5e7d1abf39af9fa489937f786702a40feabfd097` | 3 |
| 28 | `示例与验证/headway_output_sample.csv` | 整理包文件 | 整理包新增/生成 | 否 | 5277 | `01aa3d763eb18c86d069d2ea8ccc83bd2a25b4dd93862bb709999d84bb2ae052` | 3 |
| 29 | `示例与验证/prediction_accuracy_by_horizon.csv` | 整理包文件 | 整理包新增/生成 | 否 | 3207 | `97699e9d7ba106f7ebe8fdddde2a297d12226162e9a1ca189326d12e2d6a28ad` | 3 |
| 30 | `示例与验证/prediction_output_sample.csv` | 整理包文件 | 整理包新增/生成 | 否 | 20432 | `ed9d5d8adc8493ee48c1000941675aa459e9e41d5cb14b7f660f37836b03f674` | 3 |
| 31 | `示例与验证/signal_request_branch_tests.csv` | 整理包文件 | 整理包新增/生成 | 否 | 1550 | `6a9e0950c0ee9bb1a37594b33f3a35bcca3060f589c27dd4e61bd0e4badbbb09` | 3 |
| 32 | `示例与验证/signal_scenario_output_sample.csv` | 整理包文件 | 整理包新增/生成 | 否 | 8059 | `dacdcba85ea5a9dca780c48be4f7ba3110579e11f0e617d1a5bae038dbcc4acc` | 3 |
| 33 | `示例与验证/synthetic_field_input.jsonl` | 整理包文件 | 整理包新增/生成 | 否 | 17723 | `23d938de9fd76caa52aaa1830b041b8312c8363ba12ea32a32cb80d3b8443fc4` | 3 |
| 34 | `示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_background_enterflow_medium.rou.xml` | 一键运行 SUMO 最小场景文件 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 5998 | `e4c7d28113c99be2c988d90140b387eefed6edb5c7c1ca473ad456e2082462dc` | 3 |
| 35 | `示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_background_morning_hour_flow.add.xml` | 一键运行 SUMO 最小场景文件 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 31859 | `8d6556923586583934e038b5a4bbff60fa10d20f11025f1592390d4b44ab4fd8` | 3 |
| 36 | `示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_base_8_5_to_12.add.xml` | 一键运行 SUMO 最小场景文件 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 2349 | `be617373f9da9e8afd6bbb7577e962c672578859eff137bb9145f744fe5c0a26` | 3 |
| 37 | `示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_base_8_5_to_12.net.xml` | 一键运行 SUMO 最小场景文件 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 685906 | `3302cd93a8ba9bdd1d9cc3b96bc36671458b0c553b15a1a5ae717f65519d1f35` | 3 |
| 38 | `示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_base_8_5_to_12.rou.xml` | 一键运行 SUMO 最小场景文件 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 4174 | `d15b0f742883dd44fb28b8369ce90d7672f3f33455de9fe1d502bd4f8029da32` | 3 |
| 39 | `示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_base_8_5_to_12.sumocfg` | 一键运行 SUMO 最小场景文件 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 1158 | `fd0dfa825159e4ee94d3a86ab1de538d435a60f4808c0e10da9bd1ff1edc0a5f` | 3 |
| 40 | `示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_original_busline.rou.xml` | 一键运行 SUMO 最小场景文件 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 5602 | `5693363d9d68fe09cc21e82c2272fd1c4ea1c60faf81f09f2b821e58c21fc7df` | 3 |
| 41 | `示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_original_busstop.add.xml` | 一键运行 SUMO 最小场景文件 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 2590 | `3cf8073755d551cd6ad4905a9bb271c5f54ba9871b1f2c6ee1b3ef362205adcb` | 3 |
| 42 | `示例与验证/大文件未复制说明.md` | 模块说明文档 | 整理包新增/生成 | 否 | 1023 | `e6819c4546693c0d6087e098b35ec2e2ad8ba4424279048b8802bc039887f2a1` | 3 |
| 43 | `示例与验证/总启动运行结果/20260625_181739/canonical_input_stream.jsonl` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 130640021 | `8d1eeb2ca41404df7600bbc67b82c252405d045bc0e7cb44c76f7212e843a37e` | 3 |
| 44 | `示例与验证/总启动运行结果/20260625_181739/eta_accuracy_summary.csv` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 165 | `c2f4536587c956f4864b8e6d0b1b5c2649228a7ba99d371f0ca9739fba9dc389` | 3 |
| 45 | `示例与验证/总启动运行结果/20260625_181739/eta_error_detail.csv` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 6009 | `19f4dee3cb410e905b09f50a83e3a47ae29219f9915a5657d73fa622d59f7c7d` | 3 |
| 46 | `示例与验证/总启动运行结果/20260625_181739/feedback_and_accuracy.csv` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 9693 | `289fcca649501c515cab37c011ab95db917403ca91654be6d765e4eda2a02bbb` | 3 |
| 47 | `示例与验证/总启动运行结果/20260625_181739/headway_classification_log.csv` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 18377999 | `b0b1d66481d9230fba0bcf27e0c4a9f03919aacc214f0777ce9f857c4e4bd581` | 3 |
| 48 | `示例与验证/总启动运行结果/20260625_181739/horizon_accuracy_summary.csv` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 449 | `b08d7dfdcdd49670b0033f1a2dce254d0a21f3636b03f0103434f15797025b4c` | 3 |
| 49 | `示例与验证/总启动运行结果/20260625_181739/pair_headway_classification_summary.csv` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 2247 | `56837d3a43796f0f0a73720217bb4093c5d2a3d47f5789396efd73726e2cfa4b` | 3 |
| 50 | `示例与验证/总启动运行结果/20260625_181739/run_console.log` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 6052 | `316c57e8dd0e331f37a6ba542d9b12666263964180e646cdc1b8c4f2b88633c1` | 3 |
| 51 | `示例与验证/总启动运行结果/20260625_181739/run_summary.json` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 2475 | `9ff6386be199e090c2bcb95ae96ac3fc34f3b07b90910af08551078ec38765ae` | 3 |
| 52 | `示例与验证/总启动运行结果/20260625_181739/run_summary.md` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 3816 | `a8e3c4a4400ecdbc79b7fa4a7189948dcdc244d3a649f5cc5cce8cb9c78072b4` | 1 |
| 53 | `示例与验证/总启动运行结果/20260625_181739/runtime_events.jsonl` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 179533040 | `0759faacd66b1f2bdd7de3b6399c526ed61527d6aeeb670aee5e41bddc92b7c0` | 3 |
| 54 | `示例与验证/总启动运行结果/20260625_181739/signal_scenario_log.csv` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 25966445 | `cb7fe4a4ebcf8369ddf6d332134b060b1012162987e51596d6c7c3bd366ba07c` | 3 |
| 55 | `示例与验证/总启动运行结果/20260625_181739/sumo_readonly_run.log` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 12006 | `b6d8bd942a53d08f1ca79cd8517858cd3cb1d1647e281ef93367e086242a22ef` | 3 |
| 56 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/03_8_5_12统一基础场景/v3_background_enterflow_medium.rou.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 5998 | `e4c7d28113c99be2c988d90140b387eefed6edb5c7c1ca473ad456e2082462dc` | 3 |
| 57 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/03_8_5_12统一基础场景/v3_background_morning_hour_flow.add.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 31859 | `8d6556923586583934e038b5a4bbff60fa10d20f11025f1592390d4b44ab4fd8` | 3 |
| 58 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/03_8_5_12统一基础场景/v3_base_8_5_to_12.add.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 2349 | `be617373f9da9e8afd6bbb7577e962c672578859eff137bb9145f744fe5c0a26` | 3 |
| 59 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/03_8_5_12统一基础场景/v3_base_8_5_to_12.net.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 685906 | `3302cd93a8ba9bdd1d9cc3b96bc36671458b0c553b15a1a5ae717f65519d1f35` | 3 |
| 60 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/03_8_5_12统一基础场景/v3_base_8_5_to_12.rou.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 4174 | `d15b0f742883dd44fb28b8369ce90d7672f3f33455de9fe1d502bd4f8029da32` | 3 |
| 61 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/03_8_5_12统一基础场景/v3_base_8_5_to_12.sumocfg` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 1158 | `fd0dfa825159e4ee94d3a86ab1de538d435a60f4808c0e10da9bd1ff1edc0a5f` | 3 |
| 62 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/03_8_5_12统一基础场景/v3_original_busline.rou.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 5602 | `5693363d9d68fe09cc21e82c2272fd1c4ea1c60faf81f09f2b821e58c21fc7df` | 3 |
| 63 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/03_8_5_12统一基础场景/v3_original_busstop.add.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 2590 | `3cf8073755d551cd6ad4905a9bb271c5f54ba9871b1f2c6ee1b3ef362205adcb` | 3 |
| 64 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/07_无控制验证运行/v3_base_detector_output.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 132852 | `c113ea2a700a94ffd4149401c66e1e7276b8de32bfaf22a6db4fc75f8823b6fa` | 3 |
| 65 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/07_无控制验证运行/v3_base_summary.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 966395 | `df586af09246ba615bc12aa3a6686db76e1906b392b6f2df98d4a3628dfc5818` | 3 |
| 66 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/07_无控制验证运行/v3_base_tripinfo.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 5498773 | `f9c96a8b2458ac623a7fb941b3100e3c51b1634f19857b8c5f8e4f6f938e3d3c` | 3 |
| 67 | `示例与验证/总启动运行结果/20260625_181739/sumo_scene_copy/07_无控制验证运行/v3_base_vehroutes.xml` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 7716380 | `d0ac7b61ca2979c5f1271ff65d729b33f6f4ca57267f211c25f5f7a673324651` | 3 |
| 68 | `示例与验证/总启动运行结果/20260625_181739/vehicle_prediction_log.csv` | 总启动入口实跑结果 | 整理包新增/生成 | 否 | 74717874 | `b3a43a01c4930fede23ab2b8ea31e43709f72f77f943362cd20d6b9e9a8cbfd9` | 3 |
| 69 | `配置与接口/02_model_config.yaml` | 配置、schema 或接口样例 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 970 | `c8203a5c8b07e1a733e38598409a4df9af9d9c22aad3ea1e094a0a5fa10037d9` | 3 |
| 70 | `配置与接口/canonical_data_dictionary.csv` | 配置、schema 或接口样例 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 19622 | `2733ffabe51cafe0e6cef9c52c28ad645ce18c4e45b4dd5adfec35f53858b17d` | 3 |
| 71 | `配置与接口/canonical_schema.json` | 配置、schema 或接口样例 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 2676 | `ea0030c47fb5dd6e749a5f313910ccf9b76b598edb2b3d35e7c87abfc02aeb61` | 3 |
| 72 | `配置与接口/current_sumo_dispatch_plan.json` | 配置、schema 或接口样例 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 12555 | `97177b769b73afd6d74608a649bd3c6e57cb34a89497120ecd931589ba0e0e38` | 3 |
| 73 | `配置与接口/dispatch_plan_interface.md` | 配置、schema 或接口样例 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 338 | `08beb15b33e170fe02e7deec8ea129a9639768423b27c6e52ffd23207a6ae8b8` | 3 |
| 74 | `配置与接口/dispatch_plan_schema.json` | 配置、schema 或接口样例 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 247 | `8609815ab82a37c83499be69d774ee1dfc6754025c5a7d021fefe3ebeeeca9a0` | 3 |
| 75 | `配置与接口/topic4_dispatch_plan_sample.json` | 配置、schema 或接口样例 | 当前正式模块对应源文件或正式 v3 基线最小文件 | 是 | 577 | `7a664fadc566ae35813e0e6afeff2ffa257c75907b4b4e23efaf0e96140e20ad` | 3 |

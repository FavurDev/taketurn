# Sub-suite 6 report

- schema: taketurn-demo/subsuite6/1
- platform: windows
- started_utc: 2026-12-19T03:51:31.240671Z
- verdict: pass
- shipped_tree_clean.before: true
- shipped_tree_clean.after_each: patch-1=true, patch-2=true, patch-3=true

## shipped
- patch_sha256: none
- pytest exit_code: 0
- design_target_failed: false

| nodeid | outcome | run_id | package_path | package_exists |
| --- | --- | --- | --- | --- |
| tests.generated.test_regress_achievement::test_regression_run_0f00a85ff9839118 | passed | run_8ffac9bb8ad30dab | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\shipped\test_regression_run_0f00a85ff90\.taketurn\runs\run_8ffac9bb8ad30dab | true |
| tests.generated.test_regress_double_merge::test_regression_run_3ffdc236b20c9ea4 | passed | run_4982ef8ca0742520 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\shipped\test_regression_run_3ffdc236b20\.taketurn\runs\run_4982ef8ca0742520 | true |
| tests.generated.test_regress_undo_score::test_regression_run_70769f9f8d982830 | passed | run_0b99f1a83da3e176 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\shipped\test_regression_run_70769f9f8d0\.taketurn\runs\run_0b99f1a83da3e176 | true |

## patch-1
- patch_sha256: 80e5d2b482c4ddc4a0e1d0817f2b32736f9bdf8a709f25c993c9e22472c8cb70
- pytest exit_code: 1
- design_target_failed: true

| nodeid | outcome | run_id | package_path | package_exists |
| --- | --- | --- | --- | --- |
| tests.generated.test_regress_achievement::test_regression_run_0f00a85ff9839118 | passed | run_53f8b79b02be8b03 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-1\test_regression_run_0f00a85ff90\.taketurn\runs\run_53f8b79b02be8b03 | true |
| tests.generated.test_regress_double_merge::test_regression_run_3ffdc236b20c9ea4 | failed | run_66a005ab2f76d35e | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-1\test_regression_run_3ffdc236b20\.taketurn\runs\run_66a005ab2f76d35e | true |
| tests.generated.test_regress_undo_score::test_regression_run_70769f9f8d982830 | passed | run_014b90abf0db9149 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-1\test_regression_run_70769f9f8d0\.taketurn\runs\run_014b90abf0db9149 | true |
- failing assertion (tests.generated.test_regress_double_merge::test_regression_run_3ffdc236b20c9ea4): AssertionError: Expectation failed at step 4: step 4 field '/structured/board/0/0' == 4
- retained package listing (tests.generated.test_regress_double_merge::test_regression_run_3ffdc236b20c9ea4): diagnostics.json, instrumentation.json, manifest.json, observations/op_0005.png, operations.json, steps.json, timeline.json

## patch-2
- patch_sha256: b037947c30a726148b4c97b892942d96a0a6e1e1af852f9f6994268fceb0c187
- pytest exit_code: 1
- design_target_failed: true

| nodeid | outcome | run_id | package_path | package_exists |
| --- | --- | --- | --- | --- |
| tests.generated.test_regress_achievement::test_regression_run_0f00a85ff9839118 | passed | run_1aa3b7f30b5467f7 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-2\test_regression_run_0f00a85ff90\.taketurn\runs\run_1aa3b7f30b5467f7 | true |
| tests.generated.test_regress_double_merge::test_regression_run_3ffdc236b20c9ea4 | passed | run_9279aab2289b244d | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-2\test_regression_run_3ffdc236b20\.taketurn\runs\run_9279aab2289b244d | true |
| tests.generated.test_regress_undo_score::test_regression_run_70769f9f8d982830 | failed | run_667bfeb96eed0b47 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-2\test_regression_run_70769f9f8d0\.taketurn\runs\run_667bfeb96eed0b47 | true |
- failing assertion (tests.generated.test_regress_undo_score::test_regression_run_70769f9f8d982830): AssertionError: Expectation failed at step 5: step 5 field '/structured/score' == 0
- retained package listing (tests.generated.test_regress_undo_score::test_regression_run_70769f9f8d982830): diagnostics.json, instrumentation.json, manifest.json, observations/op_0006.png, operations.json, steps.json, timeline.json

## patch-3
- patch_sha256: 4ec6bb9f04071227a0529681b3ea16f8afc17a3ccdb7c2162d8054aeb374d7be
- pytest exit_code: 1
- design_target_failed: true

| nodeid | outcome | run_id | package_path | package_exists |
| --- | --- | --- | --- | --- |
| tests.generated.test_regress_achievement::test_regression_run_0f00a85ff9839118 | failed | run_a56d3c3b085b502b | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-3\test_regression_run_0f00a85ff90\.taketurn\runs\run_a56d3c3b085b502b | true |
| tests.generated.test_regress_double_merge::test_regression_run_3ffdc236b20c9ea4 | passed | run_5a25869371180958 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-3\test_regression_run_3ffdc236b20\.taketurn\runs\run_5a25869371180958 | true |
| tests.generated.test_regress_undo_score::test_regression_run_70769f9f8d982830 | passed | run_6b594da27e5ed9db | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-3\test_regression_run_70769f9f8d0\.taketurn\runs\run_6b594da27e5ed9db | true |
- failing assertion (tests.generated.test_regress_achievement::test_regression_run_0f00a85ff9839118): AssertionError: Expectation failed at step 4: step 4 field '/structured/achievements_unlocked' contains 'Tile 128'
- retained package listing (tests.generated.test_regress_achievement::test_regression_run_0f00a85ff9839118): diagnostics.json, instrumentation.json, manifest.json, observations/op_0005.png, operations.json, steps.json, timeline.json

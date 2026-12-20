# Sub-suite 6 report

- schema: taketurn-demo/subsuite6/1
- platform: windows
- started_utc: 2026-12-20T07:15:44.765762Z
- verdict: pass
- shipped_tree_clean.before: true
- shipped_tree_clean.after_each: patch-1=true, patch-2=true, patch-3=true

## shipped
- patch_sha256: none
- pytest exit_code: 0
- design_target_failed: false

| nodeid | outcome | run_id | package_path | package_exists |
| --- | --- | --- | --- | --- |
| tests.generated.test_regress_achievement::test_regression_run_21a411a79c40d89b | passed | run_9cc7c75ee6d874ba | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\shipped\test_regression_run_21a411a79c0\.taketurn\runs\run_9cc7c75ee6d874ba | true |
| tests.generated.test_regress_double_merge::test_regression_run_718eda1ab46b6b7a | passed | run_1e3da4d9fbb2bf82 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\shipped\test_regression_run_718eda1ab40\.taketurn\runs\run_1e3da4d9fbb2bf82 | true |
| tests.generated.test_regress_undo_score::test_regression_run_f057a87e7b392f67 | passed | run_7bc87f085938fbfe | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\shipped\test_regression_run_f057a87e7b0\.taketurn\runs\run_7bc87f085938fbfe | true |

## patch-1
- patch_sha256: 80e5d2b482c4ddc4a0e1d0817f2b32736f9bdf8a709f25c993c9e22472c8cb70
- pytest exit_code: 1
- design_target_failed: true

| nodeid | outcome | run_id | package_path | package_exists |
| --- | --- | --- | --- | --- |
| tests.generated.test_regress_achievement::test_regression_run_21a411a79c40d89b | passed | run_ae07b6bfb83ca26d | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-1\test_regression_run_21a411a79c0\.taketurn\runs\run_ae07b6bfb83ca26d | true |
| tests.generated.test_regress_double_merge::test_regression_run_718eda1ab46b6b7a | failed | run_7c43ab1910d88ca6 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-1\test_regression_run_718eda1ab40\.taketurn\runs\run_7c43ab1910d88ca6 | true |
| tests.generated.test_regress_undo_score::test_regression_run_f057a87e7b392f67 | passed | run_9808bd7a8cff611f | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-1\test_regression_run_f057a87e7b0\.taketurn\runs\run_9808bd7a8cff611f | true |
- failing assertion (tests.generated.test_regress_double_merge::test_regression_run_718eda1ab46b6b7a): AssertionError: Expectation failed at step 4: step 4 field '/structured/board/0/0' == 4
- retained package listing (tests.generated.test_regress_double_merge::test_regression_run_718eda1ab46b6b7a): diagnostics.json, instrumentation.json, manifest.json, observations/op_0005.png, operations.json, steps.json, timeline.json

## patch-2
- patch_sha256: b037947c30a726148b4c97b892942d96a0a6e1e1af852f9f6994268fceb0c187
- pytest exit_code: 1
- design_target_failed: true

| nodeid | outcome | run_id | package_path | package_exists |
| --- | --- | --- | --- | --- |
| tests.generated.test_regress_achievement::test_regression_run_21a411a79c40d89b | passed | run_b57215d72e300215 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-2\test_regression_run_21a411a79c0\.taketurn\runs\run_b57215d72e300215 | true |
| tests.generated.test_regress_double_merge::test_regression_run_718eda1ab46b6b7a | passed | run_64c279829cf1ff95 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-2\test_regression_run_718eda1ab40\.taketurn\runs\run_64c279829cf1ff95 | true |
| tests.generated.test_regress_undo_score::test_regression_run_f057a87e7b392f67 | failed | run_1818c168da315f9c | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-2\test_regression_run_f057a87e7b0\.taketurn\runs\run_1818c168da315f9c | true |
- failing assertion (tests.generated.test_regress_undo_score::test_regression_run_f057a87e7b392f67): AssertionError: Expectation failed at step 5: step 5 field '/structured/score' == 0
- retained package listing (tests.generated.test_regress_undo_score::test_regression_run_f057a87e7b392f67): diagnostics.json, instrumentation.json, manifest.json, observations/op_0006.png, operations.json, steps.json, timeline.json

## patch-3
- patch_sha256: 4ec6bb9f04071227a0529681b3ea16f8afc17a3ccdb7c2162d8054aeb374d7be
- pytest exit_code: 1
- design_target_failed: true

| nodeid | outcome | run_id | package_path | package_exists |
| --- | --- | --- | --- | --- |
| tests.generated.test_regress_achievement::test_regression_run_21a411a79c40d89b | failed | run_1ecd581e6176366f | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-3\test_regression_run_21a411a79c0\.taketurn\runs\run_1ecd581e6176366f | true |
| tests.generated.test_regress_double_merge::test_regression_run_718eda1ab46b6b7a | passed | run_138ba3ba994a62f5 | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-3\test_regression_run_718eda1ab40\.taketurn\runs\run_138ba3ba994a62f5 | true |
| tests.generated.test_regress_undo_score::test_regression_run_f057a87e7b392f67 | passed | run_d32079a05f003f9b | C:\Projects\taketurn\demos\2048game\taketurn-demo\.taketurn\subsuite6\patch-3\test_regression_run_f057a87e7b0\.taketurn\runs\run_d32079a05f003f9b | true |
- failing assertion (tests.generated.test_regress_achievement::test_regression_run_21a411a79c40d89b): AssertionError: Expectation failed at step 4: step 4 field '/structured/achievements_unlocked' contains 'Tile 128'
- retained package listing (tests.generated.test_regress_achievement::test_regression_run_21a411a79c40d89b): diagnostics.json, instrumentation.json, manifest.json, observations/op_0005.png, operations.json, steps.json, timeline.json

## Generated Module Blob IDs

Verified against `git rev-parse HEAD:<module>` (working tree clean for `demos/2048game/taketurn-demo/tests/generated/`):

| module | git blob id (`HEAD:<module>`) |
| --- | --- |
| `demos/2048game/taketurn-demo/tests/generated/test_regress_achievement.py` | `8e5e6ee59b49961b69380aa21a0644d0262e3ca2` |
| `demos/2048game/taketurn-demo/tests/generated/test_regress_double_merge.py` | `95776f7d9a0dedbb4686bad3abbd287d48d944b8` |
| `demos/2048game/taketurn-demo/tests/generated/test_regress_undo_score.py` | `a6327800ce2abc33ff19cee6b1cdc1d84b248bd3` |

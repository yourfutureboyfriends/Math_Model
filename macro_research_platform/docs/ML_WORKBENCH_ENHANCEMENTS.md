# ML workbench architecture and additions

Architecture inspected: 12 November 2026.

The ML mode is mounted by `frontend/src/pages/MlPage.tsx`. Navigation and task state are shared through `components/ml/mlShared.ts` and `MlSidebar.tsx`; cached REST reads use TanStack Query in `components/ml/api.ts`. `useNeuralStream` and `mlStreamStore` deliver active push topics, with existing polling fallbacks. Shared ECharts renders the measured network and statistical views.

Backend boundaries inspected:

- `api/ml/features.py`, `panel.py`, `tasks.py`: core and expanded inputs, transformations and task definitions.
- `api/ml/engine.py`: champions/challengers, cached recalibrated walk-forward histories, task-input history, registry and forecast log. Opening the task-detail endpoint can start training.
- `api/ml/deep.py`, `sections.py`, `modular.py`: deep and specialist research models.
- `api/ml/live.py`, `visualizer.py`, `stream.py`, `socketio_bridge.py`: checkpoint inspection, shallow exported networks and streamed delivery.
- `api/ml/institutional/README.md` and its application/validation/registry modules: separately governed institutional research and autonomous integration; not every experimental module is wired into serving.

## New pages

| Page | Uses | Purpose / limits |
| --- | --- | --- |
| Input audit | Existing task `/inputs` endpoint | Finite/missing cells, core-feature ranges and latest valid dates. Up to 480 common months; removed months and original publication vintages cannot be verified here. Export includes scope. |
| Decision thresholds | Existing task `/history` endpoint | Binary confusion matrix, precision, recall and user-defined false-positive/false-negative cost units. Same-cohort always-yes/no baselines; ambiguous duplicate months and unknown outcomes excluded. No production threshold change, tuning certification or prospective scoring claim. |
| Architecture & operations | Existing registry and online-status endpoints | Repository pipeline, operational counts and inspection/deployment boundaries. Latest 200 forecast rows are a bounded return, not a lifetime count. |

The workbench disables the potentially training-triggering task-detail query on these three pages. Existing Model lab and explicit training controls retain their behaviour. Opening the new pages does not train or promote a model.

## Measured visualizer interactions

- Previous/next month, direct month picker, 0.5×/1×/2×/4× sequence replay.
- Keyboard navigation on the focused network canvas: left/right and Home/End.
- Specialist focus dims other specialist nodes and their routing lines; it does not modify inference, routing weights or task probabilities.
- Click nodes/connections to pin their measured values and measurement month. Inspection clears if the seed or checkpoint identity changes.
- Pin a comparison month to show task-output deltas in percentage points. Deltas are withheld across changed checkpoint, input digest or seed.
- Export the measured snapshot with checkpoint/input identity, inference time, routing and raw task outputs.
- Replay pauses when the tab is hidden. Existing reduced-motion controls remain respected for signal animation.

The dynamic graph remains a measured checkpoint inspection. Animated flow illustrates the measurement; it is not a live training claim or an out-of-sample forecast. Raw task outputs and routing weights are not causal effects or portfolio allocations.

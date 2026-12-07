# 🛸 SwarmOS — Deterministic Drone Swarm Simulation Lab

Benchmark cooperative swarm navigation, RF ranging, and collision avoidance under degraded GNSS and jamming — with hardware-calibrated physics, not guesses.

## 🎯 Why this exists

Designing and tuning distributed autonomy for multi-drone swarms (up to 64 quadrotors) operating in GPS-denied, windy, and RF-contested environments is expensive and risky to test blindly on physical hardware. Before locking in a bill of materials (2 ppm TCXO vs. 10 ppm crystal, 6S1P vs. 6S2P batteries), TDMA slot timings, EKF tuning, or ORCA safety margins, we want to know quantitatively what breaks first, why it breaks, and how much cooperative ranging actually helps.

This simulator and CLI answers that question. It:
1. simulates bit-exact, hardware-calibrated flight dynamics, sensors, clocks, and 2.4 GHz SX1280 radio links at `2 kHz` (`500,000 ns` ticks),
2. fuses asynchronous measurements in a 17-state Error-State EKF with Covariance Intersection (CI) and runs 2.5D uncertainty-aware ORCA collision avoidance over real 16-byte TDMA packets,
3. records black-box telemetry (`Parquet` + `JSONL`), walks a 6-layer physical dependency graph to pinpoint the root cause of any failure (`root_cause_attribution.py`), and renders 6 automated engineering plots,
4. streams live telemetry and interactive replay into a local Mission Control web UI (`swarmos ui`).

## 🧭 How it works

| Step | Command | Reads | Writes |
| :--- | :--- | :--- | :--- |
| 1. Simulate & Analyze | `swarmos run --scenario <name>` | `configs/hardware/**`, scenario preset, `RunRequest` | `runs/<run-id>/` (`Parquet`, `JSONL`, diagnosis, 6 PNG plots) |
| 2. Re-Diagnose Run | `swarmos diagnose <run-id>` | `runs/<run-id>/` evidence bundle | Updated `root_cause_diagnosis.md` & terminal summary |
| 3. Hardware Audit | `swarmos audit-datasheets` | `configs/hardware/**`, `docs/datasheets/raw/` | `datasheet_audit_report.md` |
| 4. Mission Control UI | `swarmos ui` | `runs/` & live `POST /api/runs` jobs | Local FastAPI + WebSocket server (`127.0.0.1:8765`) & browser UI |

> **Note**
> `swarmos run` executes the entire pipeline in one command: primary simulation arm, paired counterfactual arm (`TWR disabled`), black-box recording, 6-layer causal root-cause diagnosis, and all 6 engineering plots.

## ⚙️ Inside the simulation & attribution engine

The repository enforces a strict one-way dependency boundary (`server → infrastructure → application → engine → domain`). Everything below `frame_execution.py` operates on pre-allocated Structure-of-Arrays (SoA) NumPy buffers compiled with Numba (`@njit`), with zero dynamic memory allocation or file I/O inside the loop.

| Module | Responsibility |
| :--- | :--- |
| `domain/` | Frozen dataclasses, `IntEnum` definitions, `SemanticErrorCode`, datasheet lookup tables, and the `SF5`–`SF12` link ladder |
| `engine/time/` & `random/` | Integer-nanosecond master clock (`500,000 ns` base tick, `12.5 ms` TDMA slot) and stateless counter-based Numba RNG keyed by `(seed, stream, tick, entity)` |
| `engine/kernels/` (`frame_execution.py`) | `@kernel(cache=True)` physical models: divergence-free curl wind, tilt-to-thrust & antenna null rotation, Thevenin battery + board thermal throttling, sensor models + OOSM queue, SX1280 TWR, 17-state ESKF + CI, 16-byte packet codec, waypoint attraction, and 2.5D ORCA |
| `application/` | `RunRequest` (single schema shared by CLI and API), `scenario_presets.py`, `hardware_profile_loader.py`, and Zero-Trust `assembly_checks.py` |
| `infrastructure/run_recorder.py` | Read-only black-box observer writing `Parquet` and `JSONL` artifacts without mutating state (bit-identical to unrecorded runs) |
| `infrastructure/root_cause_attribution.py` | Single source of truth for `health_status` (`PASS` / `SCENARIO_STRESS` / `FAULT`), top-down 6-layer dependency walk, and fix-prompt generation |
| `infrastructure/engineering_plots.py` | Automated Matplotlib generator producing 6 diagnostic figures (`01` through `06`) |
| `server/` & `frontend/` | Loopback-only FastAPI + Uvicorn server, background job runner with WebSocket live streaming (`/ws/jobs/{id}`), and React 18 + TypeScript Mission Control client |

## 🏷️ Scenarios & hardware profiles

Three built-in scenario presets scale cleanly from `1` to `64` drones and accept wind, GNSS-denial, RF-jammer, and TWR overrides:

| Preset | Tactical Setup | Default Duration | Primary Stressors Tested |
| :--- | :--- | :---: | :--- |
| `hover` | Station-keeping baseline at nominal altitude | `30 s` | Sensor noise floor, NEES consistency, wind disturbance rejection |
| `gps_denied_patrol` | Anchored patrol across a central GPS-denied zone and textureless water strip (`drones 0` & `N-1` hold west as RF relays) | `40 s` | GNSS loss, optical-flow dropout over water, cooperative TWR + CI drift containment |
| `coordinated_swarm` | Multi-waypoint grid navigation with greedy nearest-free hysteresis locks | `60 s` (`75 s` full 32-drone convergence) | 16-byte TDMA state sharing, dynamic ORCA safety-radius inflation under uncertainty |

### Calibrated hardware profiles (`configs/hardware/`)

| Subsystem | Hardware Modelled | Key Datasheet-Cited Parameters |
| :--- | :--- | :--- |
| Radio & PA | Semtech `SX1280` (`2.4 GHz`) + Nordic `nRF21540` | `4.5 / 9.0 / 18.0 cm` ranging quantization, `SF12` TWR hardware cutoff, `+20 dBm` TX, `2.7 dB` NF, `-15 dBm` near-field LNA saturation |
| Inertial & Altitude | TDK `ICM-42688-P` IMU + Bosch `BMP388` barometer | Gyro/accel white noise (ARW/VRW), bias random walk, vibration rectification (VRE), `±8 Pa` baro accuracy + ground-effect prop-wash |
| Velocity & Heading | PixArt `PMW3901` optical flow + `IST8310` magnetometer | `42°` FOV, lock loss below `80 mm` / over water / high angular slew (`7.15 rad/s` cap), battery-current & hysteresis magnetic distortion |
| Clocks & Power | `2 ppm` TCXO vs. `10 ppm` crystal + `21700` Li-ion (`6S1P`/`6S2P`) | Sub-nanosecond clock drift, `RX_ONLY_PROTECTED` TDMA guard, 11-point OCV curve, `16.8 V` brownout reset, `85 °C` thermal throttle (`3.8` vs. `10.0 K/W`) |

### Zero-Trust hardware & anti-leakage gates

A simulation assembly is accepted only if it passes all of these:
- ✅ **Cited provenance:** Every parameter in `configs/hardware/**` must carry `source_kind` (`datasheet`, `derived`, or `design_choice`) and `source_reference` tracing to `docs/datasheets/raw/`; unverified defaults fail immediately with `ERR_PARAMETER_SOURCE_UNVERIFIED`.
- ✅ **TDMA airtime compliance:** Frame configurations exceeding the `12.5 ms` slot budget (e.g., `SF9+` at narrow bandwidth) fail assembly with `ERR_PACKET_EXCEEDS_SLOT_AIRTIME`.
- ✅ **Zero ground-truth leakage:** Navigation (ESKF), ranging (TWR), and coordination (ORCA / waypoint claiming) read *only* delayed sensor queues or decoded 16-byte RF packets (`10 ms` age resolution, clamp-never-wrap)—never truth state arrays.
- ✅ **Bit-exact determinism:** Integer-nanosecond timestamps and counter-based RNG streams guarantee identical outputs across repeated runs and between Numba JIT and pure Python (`NUMBA_DISABLE_JIT=1`).

## 🚀 Quick start

### Prerequisites
- **Python `3.11+`** (tested on `3.11`–`3.14`)
- **Node.js `20+`** (only required if rebuilding `frontend/dist` or running frontend tests)

### Install

From the repository root (PowerShell):
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[server,analysis,dev]"
```

On Git Bash / Linux / macOS:
```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -e ".[server,analysis,dev]"
```

To install and build the Mission Control web client:
```bash
npm --prefix frontend install
npm --prefix frontend run build
```

> **Tip**
> The first simulation run compiles Numba `@njit` kernels (`~10 s` cold start) and caches them under `backend/src/.numba_cache/` fingerprinted by engine source hash. Subsequent runs reuse the warm cache automatically (`32 drones × 60 s` completes in `~10–14 s` standalone; `64 drones × 60 s` completes in `~44.6 s`, `1.35×` faster than real-time).

### Configure

SwarmOS is a self-contained local simulation lab: there is **no `.env` file**, no database, and no external API keys. All hardware profiles live in `configs/hardware/`, and optional runtime overrides use standard environment variables:

| Variable | Required | Used by | Description |
| :--- | :---: | :--- | :--- |
| `NUMBA_CACHE_DIR` | ❌ optional | `engine/compiled.py` | Override the default Numba cache directory (`backend/src/.numba_cache/`). |
| `NUMBA_DISABLE_JIT` | ❌ optional | `engine/compiled.py` | Set to `1` to run pure Python `.py_func` kernels (used to verify bit-exact JIT parity). |
| `PYTHONPATH` | ❌ optional | CLI / `pytest` | Set to `backend/src;backend` if running without `pip install -e .`. |

## 🖥️ CLI commands

### Core `swarmos` commands

| Command | What it does |
| :--- | :--- |
| `swarmos run` | Run a scenario simulation, counterfactual comparison, causal attribution, and 6-plot generation |
| `swarmos diagnose <run-id>` | Re-run 6-layer root-cause attribution on an existing bundle under `runs/` |
| `swarmos audit-datasheets` | Audit all hardware YAML profiles against datasheet provenance rules |
| `swarmos ui` | Start the local Mission Control server on `127.0.0.1:8765` and open the browser UI |

### Flags for `swarmos run`

| Flag | Default | Effect |
| :--- | :---: | :--- |
| `--scenario <name>` | `gps_denied_patrol` | Preset name: `hover`, `gps_denied_patrol`, or `coordinated_swarm` |
| `--seed <int>` | `20261203` | Deterministic master seed for all counter-based RNG streams |
| `--duration <seconds>` | preset default | Simulation duration (`1` to `300` seconds) |
| `--drone-count <int>` | preset default | Number of quadrotors (`1` to `64`) |
| `--wind-north <m/s>`, `--wind-east <m/s>` | preset default | Steady wind vector components (`-30` to `+30 m/s`) |
| `--no-gps-denied` | off | Disable the scenario's GPS-denied zone |
| `--jammer` | off | Enable a broadband RF interference emitter |
| `--jammer-position <N> <E>` | `0.0 0.0` | Jammer coordinates in meters (North, East) |
| `--jammer-power-dbm <dBm>` | `10.0` | Jammer transmit power (`+10 dBm` triggers visible `SF7 → SF12` link degradation) |
| `--jammer-bandwidth-hz <Hz>` | `1625000` | Jammer noise bandwidth |
| `--no-twr` | off | Disable SX1280 two-way ranging on the primary arm |
| `--no-counterfactual` | off | Skip the paired `TWR-off` counterfactual arm (roughly halves runtime) |
| `--extra-seeds <int...>` | none | Run additional paired seeds for multi-seed ECDF comparison |
| `--runs-dir <path>` | `runs` | Output directory for evidence bundles |

> **Tip**
> By default, `swarmos run` executes both `TWR enabled` and `TWR disabled` arms on the same seed so Plot 05 (`Monte Carlo paired ECDF`) and the Mission Control error-over-time chart show exact drift savings inside GPS-denied zones.

### Examples

```bash
# 1. Default GPS-denied patrol with crosswind and water strip
swarmos run --scenario gps_denied_patrol

# 2. Stress test with an active +10 dBm broadband RF jammer
swarmos run --scenario gps_denied_patrol --jammer --jammer-position 0 30 --jammer-power-dbm 10

# 3. 32-drone coordinated swarm over 75 s (full waypoint lock convergence)
swarmos run --scenario coordinated_swarm --drone-count 32 --duration 75

# 4. Fast single-arm hover check without counterfactual replay
swarmos run --scenario hover --drone-count 16 --wind-north 4 --no-counterfactual

# 5. Re-diagnose a saved bundle and audit hardware YAML provenance
swarmos diagnose 20261206T224910Z_gps_denied_patrol_7594417_seed20261203
swarmos audit-datasheets

# 6. Launch Mission Control UI in the browser
swarmos ui
```

### Running the test suites

```bash
# Backend unit, integration, physics-validation, server, and V&V suites (RuntimeWarning = error)
cd backend && pytest

# Frontend unit tests, TypeScript check, and production bundle
cd frontend && npm test && npm run typecheck && npm run build
```

## 📁 Output directory structure

Every `swarmos run` writes a self-contained, immutable evidence bundle under `runs/`:

```text
runs/
└── 20261206T224910Z_gps_denied_patrol_7594417_seed20261203/
    ├── run_manifest.json              # Git SHA, scenario config, seed, digest, overall health status
    ├── telemetry_checkpoints.parquet  # 1 Hz summary checkpoints (truth vs. EKF, NEES, SF, voltage, temp)
    ├── frame_trace.parquet            # High-rate per-drone replay trace (positions, safety radius, WP locks)
    ├── imu_clock_trace.parquet        # High-rate IMU & sub-nanosecond clock drift samples for Allan deviation
    ├── link_pairs.parquet             # 2 Hz pairwise RF link SNR and Spreading Factor matrix
    ├── counterfactual_twr.parquet     # Paired TWR-disabled error trace for direct A/B comparison
    ├── causal_events.jsonl            # Timestamped hardware/navigation/ORCA state-transition events
    ├── root_cause_diagnosis.md        # Human-readable health report, 6-layer walk & ready-to-paste fix prompt
    └── plots/
        ├── 01_ekf_nees_and_3sigma_envelope.png
        ├── 02_imu_clock_allan_deviation.png
        ├── 03_swarm_rf_clock_waterfall.png
        ├── 04_electro_thermal_magnetic_coupling.png
        ├── 05_monte_carlo_paired_ecdf.png
        └── 06_trajectory_with_causal_pins.png
```

**6-Layer Causal Attribution & Automated Fix Prompts:** After every run, `root_cause_attribution.py` walks the physical dependency stack from Layer 1 (`Wind / Kinematics`) down to Layer 6 (`Coordination / ORCA`), separates expected scenario stressors (declared GPS denial, water strips, RF jammers) from true anomalies, classifies the earliest deviating layer into `CODE_LOGIC_BUG`, `FILTER_ESTIMATION_MISMATCH`, `HARDWARE_OR_DATA_LIMIT`, or `TACTICAL_SCENARIO_OVERLOAD`, and synthesizes a reproducible CLI command + root-cause fix prompt in `root_cause_diagnosis.md`.

## 🔬 What gets simulated, measured & diagnosed

- **🌬️ Aerodynamics, Power & Thermal**
  - Steady wind plus divergence-free curl turbulence, kinematic pitch/roll thrust coupling, and body-attitude rotation of the antenna radiation null.
  - 11-point Li-ion OCV discharge curve, `1.8×` DCIR/ACIR internal resistance ratio, `16.8 V` `BEC_BROWNOUT_RESET`, and mission-computer thermal buildup (`85 °C` throttling halves EKF update rate from `62.5 Hz` to `31.25 Hz`).
- **📡 RF Link Budget, Clocks & TDMA**
  - Friis + two-ray ground-reflection path loss, SX1280 sensitivity + nRF21540 LNA/PA gains, dynamic Spreading Factor adaptation (`SF5`–`SF12`), and broadband jammer noise-floor elevation.
  - Oscillator clock skew (`2 ppm` TCXO vs. `10 ppm` crystal) with `RX_ONLY_PROTECTED` transmission lockout when guard margins are breached.
- **🛰️ Multi-Rate Sensors & Field Pathologies**
  - Asynchronous capture/arrival queues (`10–25 ms` transport latency), IMU vibration rectification (VRE), barometer ground-effect prop-wash (`15–30 Pa` below `1.5 m`), optical-flow dropout over water / `< 80 mm` / high slew rates, and magnetometer hysteresis under high battery current.
- **🧭 17-State ESKF, OOSM & Covariance Intersection**
  - Joseph-form covariance updates over 17 error states (position, velocity, attitude, gyro/accel biases, clock bias & drift), Out-Of-Sequence Measurement (OOSM) latency compensation, high-current magnetometer `R`-inflation, NIS outlier gating, and Split Covariance Intersection for loop-closure-safe neighbor fusion.
- **🐝 16-Byte TDMA Packets, Waypoints & 2.5D ORCA**
  - Strict 16-byte state packets (`10 ms` age units, clamp-never-wrap, conservative upward `σ` quantization).
  - Greedy nearest-free waypoint claiming with hysteresis locks and 2.5D ORCA collision avoidance whose safety radius expands dynamically with EKF position uncertainty (`1σ`, capped at `6.0 m`).
- **📊 Six Automated Engineering Plots (`plots/01–06`)**
  - `01` EKF horizontal/vertical error vs. `3σ` envelope and 9-DoF NEES consistency against the 95% $\chi^2$ bound.
  - `02` Overlapping Allan Deviation verifying IMU ARW/VRW and clock stability against datasheet slopes.
  - `03` Swarm RF Spreading Factor, TWR ranging rate, and TDMA clock-sync waterfall over time.
  - `04` Electro-thermal-magnetic coupling (pack current, terminal voltage, board temperature, and yaw error).
  - `05` Paired ECDF comparing `TWR enabled` vs. `TWR disabled` across all samples and inside the GPS-denied zone (`P50`, `P90`, `P95`, `P99`).
  - `06` Top-down tactical trajectory map showing waypoints, GPS-denied/water zones, jammer effect radius, and causal event pins.

## 🛠️ Troubleshooting & tips

- **First run pauses ~10 s before flying:** Numba is compiling the `@njit` physics and EKF kernels. Once cached in `backend/src/.numba_cache/`, runs start immediately. If you suspect a stale cache after switching branches, delete `backend/src/.numba_cache/` safely—it will rebuild on the next run.
- **`ERR_PARAMETER_SOURCE_UNVERIFIED` on startup:** A parameter in a `default` hardware YAML profile lacks a `source_kind` or `source_reference`. Add the datasheet citation or run `swarmos audit-datasheets` to locate the unverified key.
- **`ERR_PACKET_EXCEEDS_SLOT_AIRTIME` on startup:** LoRa `SF9`–`SF12` packet airtime exceeds the `12.5 ms` TDMA slot. Keep default flight slots at `SF5`–`SF8` (or let dynamic link adaptation drop to `SF12` in `RX_ONLY_PROTECTED` mode).
- **`swarmos ui` says `frontend/dist` is missing:** Build the static web bundle once with `npm --prefix frontend run build` (or run `uvicorn swarmos.server.app:create_app --factory --host 127.0.0.1 --port 8765` alongside `npm --prefix frontend run dev` on port `5173` during frontend development).
- **`SCENARIO_STRESS` vs. `FAULT` in `root_cause_diagnosis.md`:** `SCENARIO_STRESS` means the swarm encountered expected environmental stress (such as entering a declared GPS-denied zone or ORCA corridor crowding) while maintaining safe navigation and zero collisions. `FAULT` means an actual invariant, filter-consistency, or hardware/data limit was breached; copy the **Fix prompt** block at the bottom of `root_cause_diagnosis.md` to reproduce and isolate that exact layer.
- **`RuntimeWarning` fails `pytest`:** `pyproject.toml` intentionally configures `filterwarnings = ["error"]` so numerical `0 * inf` or `NaN` warnings in NumPy/Numba kernels are caught immediately as test failures.

## 📜 License

Private project. Not published under an open-source license.
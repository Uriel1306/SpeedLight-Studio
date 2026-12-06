# frontend/ — Tauri v2 desktop app (React + TypeScript + Tailwind, Hebrew RTL)

Not scaffolded yet: the Rust shell is built in **M6** and the UI in **M7**. The target layout, its responsibilities and its contracts are in [`../docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md), sections 2–6.

TypeScript IPC types are **generated** into `src/types/generated/` from `../backend/schemas/`. Never edit them by hand.
